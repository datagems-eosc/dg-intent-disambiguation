import time
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request, Response

from intent_disambiguation import APP_VERSION, __version__
from intent_disambiguation.auth import TokenVerifier
from intent_disambiguation.classifier import ChatModel, IntentClassifier, PromptTemplate
from intent_disambiguation.config import Settings, get_settings
from intent_disambiguation.errors import (
    CORRELATION_HEADER,
    incoming_or_new_correlation_id,
    install_error_handlers,
)
from intent_disambiguation.llm import ScayleClient
from intent_disambiguation.logging_setup import logger, setup_logging
from intent_disambiguation.routes import health, intent

# Probe endpoints are hit every minute; keep them out of the access log
_QUIET_PATHS = {"/", "/monitoring/ready"}

DESCRIPTION = """
Decides whether text typed into the DataGEMS search box asks for **datasets**
(cross-dataset discovery) or for an **answer** (in-dataset discovery), and returns a
keyword query for the discovery step.
"""


async def correlation_and_access_log(request: Request, call_next) -> Response:
    correlation_id = incoming_or_new_correlation_id(request.headers.get(CORRELATION_HEADER))
    # Read by the error handlers, which may run outside this middleware (unhandled errors)
    request.state.correlation_id = correlation_id
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(DGCorrelationId=correlation_id)

    started = time.perf_counter()
    response = await call_next(request)
    response.headers[CORRELATION_HEADER] = correlation_id
    if request.url.path not in _QUIET_PATHS:
        logger.info(
            "Request handled",
            method=request.method,
            path=request.url.path,
            status=response.status_code,
            latency_ms=round((time.perf_counter() - started) * 1000),
        )
    return response


def create_app(
    settings: Settings | None = None,
    llm: ChatModel | None = None,
    token_verifier: TokenVerifier | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    setup_logging(json_logs=settings.log_json, log_level=settings.log_level)

    if llm is None:
        llm = ScayleClient(
            base_url=settings.scayle_base_url,
            username=settings.scayle_username,
            password=settings.scayle_password,
            verify_ssl=settings.scayle_verify_ssl,
            timeout=settings.scayle_timeout,
        )
    classifier = IntentClassifier(
        llm,
        settings.intent_model,
        PromptTemplate.load(settings.prompt_version),
        min_confidence=settings.intent_min_confidence,
        enable_thinking=settings.intent_enable_thinking,
        max_tokens=settings.intent_max_tokens,
    )
    if settings.enable_auth and token_verifier is None and settings.oidc_issuer:
        token_verifier = TokenVerifier.from_settings(settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if settings.enable_auth and token_verifier is None:
            # Fails the startup: a deployment without its realm must not serve requests
            raise RuntimeError(
                "OIDC_ISSUER must be set when ENABLE_AUTH is on "
                "(set ENABLE_AUTH=false for local runs only)"
            )
        logger.info(
            "Starting Intent Disambiguation Service",
            version=APP_VERSION,
            root_path=settings.base_url,
            model=settings.intent_model,
            thinking=settings.intent_enable_thinking,
            prompt_version=classifier.prompt.version,
            auth=settings.enable_auth,
        )
        if not settings.enable_auth:
            logger.warning(
                "ENABLE_AUTH is off: the intent endpoint accepts requests without a token. "
                "Use this for local runs only."
            )
        yield
        close = getattr(llm, "aclose", None)
        if close is not None:
            await close()

    app = FastAPI(
        title="DataGEMS Intent Disambiguation",
        description=DESCRIPTION,
        version=__version__,
        root_path=settings.base_url,
        openapi_url="/openapi.json",
        docs_url="/swagger",
        redoc_url="/redoc",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.llm = llm
    app.state.classifier = classifier
    app.state.token_verifier = token_verifier

    app.middleware("http")(correlation_and_access_log)
    install_error_handlers(app)
    app.include_router(intent.router)
    app.include_router(health.router)

    @app.get("/", tags=["Health"])
    async def read_root() -> dict:
        """Liveness probe."""
        return {"service": "dg-intent-disambiguation", "version": APP_VERSION}

    return app


app = create_app()
