import ssl
from typing import Any

import jwt
import structlog
from fastapi import Request, Security
from fastapi.concurrency import run_in_threadpool
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from intent_disambiguation.config import Settings
from intent_disambiguation.errors import ServiceError
from intent_disambiguation.logging_setup import logger

bearer = HTTPBearer(auto_error=False)

# Asymmetric algorithms only: a token signed with a shared secret is never accepted.
_ALGORITHMS = ["RS256", "RS384", "RS512", "PS256", "ES256"]

# DataGEMS AAI static roles (datagems-eosc/dg-feature-tracking#8): user callers need
# dg_user; administrators, system clients and curators are accepted without it. The
# endpoint reads no dataset, so dataset context grants do not apply.
USER_ROLES = frozenset({"dg_user"})
PRIVILEGED_ROLES = frozenset({"dg_admin", "dg_system", "dg_dataset-curator"})
ACCEPTED_ROLES = USER_ROLES | PRIVILEGED_ROLES


class TokenRejected(Exception):
    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code
        self.detail = detail


class TokenVerifier:
    """Validate DataGEMS AAI (Keycloak) access tokens.

    Checks the signature against the realm's published keys, the issuer, the
    expiry and the audience, then that the caller holds ``dg_user`` or a privileged
    realm role. Keys are cached for an hour.
    """

    def __init__(
        self,
        issuer: str,
        audience: str | None = None,
        verify_ssl: bool = True,
        jwks_client: jwt.PyJWKClient | None = None,
    ):
        self._issuer = issuer.rstrip("/")
        self._audience = audience
        if jwks_client is None:
            ssl_context = ssl.create_default_context()
            if not verify_ssl:
                ssl_context.check_hostname = False
                ssl_context.verify_mode = ssl.CERT_NONE
            jwks_client = jwt.PyJWKClient(
                f"{self._issuer}/protocol/openid-connect/certs",
                cache_keys=True,
                lifespan=3600,
                timeout=10,
                ssl_context=ssl_context,
            )
        self._jwks = jwks_client

    @classmethod
    def from_settings(cls, settings: Settings) -> "TokenVerifier":
        return cls(
            issuer=settings.oidc_issuer,
            audience=settings.oidc_audience,
            verify_ssl=settings.oidc_verify_ssl,
        )

    def verify(self, token: str) -> dict[str, Any]:
        try:
            key = self._jwks.get_signing_key_from_jwt(token).key
        except jwt.PyJWKClientConnectionError as exc:
            logger.error("Cannot fetch the identity provider keys", error=str(exc))
            raise TokenRejected("AUTH_UNAVAILABLE", "Cannot verify the token right now") from exc
        except (jwt.PyJWKClientError, jwt.DecodeError) as exc:
            raise TokenRejected("AUTH_TOKEN_INVALID", "Invalid authentication token") from exc

        try:
            claims = jwt.decode(
                token,
                key,
                algorithms=_ALGORITHMS,
                issuer=self._issuer,
                audience=self._audience,
                leeway=30,
                options={"require": ["exp", "iss"], "verify_aud": self._audience is not None},
            )
        except jwt.PyJWTError as exc:
            raise TokenRejected("AUTH_TOKEN_INVALID", "Invalid authentication token") from exc

        roles = set((claims.get("realm_access") or {}).get("roles") or [])
        if not roles & ACCEPTED_ROLES:
            logger.warning(
                "Caller missing a required role",
                required_roles=sorted(ACCEPTED_ROLES),
                user_roles=sorted(roles),
                UserId=claims.get("sub"),
                ClientId=claims.get("azp") or claims.get("client_id"),
            )
            raise TokenRejected(
                "AUTH_ROLE_REQUIRED",
                "Your account is not allowed to use this service. "
                "Ask a DataGEMS administrator for access.",
            )
        return claims


async def require_caller(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Security(bearer),
) -> dict[str, Any] | None:
    """Return the token claims, or None when ENABLE_AUTH is off."""
    settings: Settings = request.app.state.settings
    if not settings.enable_auth:
        return None
    if credentials is None or not credentials.credentials:
        raise ServiceError(
            "AUTH_TOKEN_MISSING", "Missing bearer token", headers={"WWW-Authenticate": "Bearer"}
        )

    verifier: TokenVerifier = request.app.state.token_verifier
    try:
        # Fetching keys does blocking I/O on a cache miss
        claims = await run_in_threadpool(verifier.verify, credentials.credentials)
    except TokenRejected as exc:
        logger.warning("Token rejected", reason=exc.detail, code=exc.code)
        if exc.code == "AUTH_ROLE_REQUIRED":
            raise ServiceError(
                exc.code, exc.detail, context={"roles": sorted(ACCEPTED_ROLES)}
            ) from exc
        raise ServiceError(exc.code, exc.detail, headers={"WWW-Authenticate": "Bearer"}) from exc

    # Same field names as the Gateway's log tracking, so the two can be joined.
    structlog.contextvars.bind_contextvars(
        ClientId=claims.get("azp") or claims.get("client_id"), UserId=claims.get("sub")
    )
    return claims
