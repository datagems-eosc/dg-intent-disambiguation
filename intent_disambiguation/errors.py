"""DataGEMS common error format (datagems-eosc/dg-feature-tracking#9).

Every 4XX and 5XX response carries one JSON error object::

    {"source": "dg-intent-disambiguation", "code": "AUTH_TOKEN_INVALID",
     "visibility": "system", "message": "...", "context": {...},
     "correlationId": "...", "causes": [], "detail": "..."}

``detail`` is FastAPI's field from before the format, kept so that existing callers do
not break. ``code`` is stable: callers may build logic on it, so codes are never renamed
or reused. Every code is declared in ``CODES`` and listed in docs/docs/error-codes.md
(tests/test_errors.py keeps the two in step).

The service calls no other DataGEMS service, and an LLM failure degrades the answer
instead of failing the request, so ``causes`` is always empty.

No error body carries internal details (raw exception text, hosts, paths, tokens):
those are logged under the request's ``correlationId`` instead.
"""

import re
import uuid
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from intent_disambiguation.logging_setup import logger

SOURCE = "dg-intent-disambiguation"
# Header the Gateway API uses to correlate a request across DataGEMS services
CORRELATION_HEADER = "x-tracking-correlation"
_VALID_CORRELATION_ID = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


@dataclass(frozen=True)
class ErrorSpec:
    """One error code: its HTTP status, who the message is for, and what it means."""

    code: str
    status: int
    visibility: str  # "user": the UI may show the message as is; "system": a generic one
    meaning: str
    action: str


CODES: dict[str, ErrorSpec] = {
    spec.code: spec
    for spec in [
        ErrorSpec(
            "VALIDATION_ERROR",
            422,
            "user",
            "The request body is not valid. `context.errors` lists the fields.",
            "Fix the listed fields and send the request again.",
        ),
        ErrorSpec(
            "ROUTE_NOT_FOUND",
            404,
            "system",
            "No endpoint has this path.",
            "Check the path and the service's base URL.",
        ),
        ErrorSpec(
            "METHOD_NOT_ALLOWED",
            405,
            "system",
            "The endpoint exists but not for this HTTP method.",
            "Use the method the API reference gives.",
        ),
        ErrorSpec(
            "AUTH_TOKEN_MISSING",
            401,
            "system",
            "No bearer token was sent.",
            "Send an access token in the `Authorization: Bearer` header.",
        ),
        ErrorSpec(
            "AUTH_TOKEN_INVALID",
            401,
            "system",
            "The token is malformed or expired, or its signature, issuer or audience is not valid.",
            "Get a new token for this environment's realm, with the "
            "`dg-intent-disambiguation` audience.",
        ),
        ErrorSpec(
            "AUTH_ROLE_REQUIRED",
            403,
            "user",
            "The token is valid but has none of the accepted realm roles. `context.roles` "
            "lists them.",
            "Ask a DataGEMS administrator for the `dg_user` role.",
        ),
        ErrorSpec(
            "AUTH_UNAVAILABLE",
            503,
            "system",
            "The identity provider's signing keys cannot be fetched, so the token cannot "
            "be checked.",
            "Retry shortly.",
        ),
        ErrorSpec(
            "INTERNAL_ERROR",
            500,
            "system",
            "An unexpected error. Its details are in the logs.",
            "Retry; if it persists, report it with the correlationId.",
        ),
        ErrorSpec(
            "HTTP_ERROR",
            400,
            "system",
            "Any other error status not covered by a code above (the response's own "
            "status applies).",
            "Read the message.",
        ),
    ]
}

# Codes for errors raised as a plain HTTPException (by FastAPI or Starlette)
_STATUS_CODES = {405: "METHOD_NOT_ALLOWED", 422: "VALIDATION_ERROR", 500: "INTERNAL_ERROR"}


class ServiceError(StarletteHTTPException):
    """An error of this service, answered in the common format.

    It is an HTTPException, so an app without the handlers of this module still answers
    with its status and ``detail``.
    """

    def __init__(
        self,
        code: str,
        message: str,
        *,
        context: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ):
        spec = CODES[code]
        super().__init__(status_code=spec.status, detail=message, headers=headers)
        self.code = code
        self.visibility = spec.visibility
        self.message = message
        self.context = context


class ErrorResponse(BaseModel):
    """The common DataGEMS error object, on every 4XX and 5XX response."""

    source: str = Field(examples=[SOURCE])
    code: str = Field(examples=["AUTH_TOKEN_INVALID"])
    visibility: str = Field(examples=["system"], description="`user` or `system`")
    message: str
    context: dict[str, Any] | None = None
    correlationId: str | None = None
    causes: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Errors of called services. Always empty: this service calls none.",
    )
    detail: Any | None = Field(default=None, description="Kept from before the common format")


def error_responses(*statuses: int) -> dict[int | str, dict[str, Any]]:
    """OpenAPI ``responses`` for a route: the listed statuses and any other error."""
    responses: dict[int | str, dict[str, Any]] = {
        status: {
            "model": ErrorResponse,
            "description": ", ".join(
                f"`{spec.code}`" for spec in CODES.values() if spec.status == status
            ),
        }
        for status in statuses
    }
    responses["4XX"] = {"model": ErrorResponse, "description": "Any other client error"}
    responses["5XX"] = {"model": ErrorResponse, "description": "Any other server error"}
    return responses


# -- Correlation id -----------------------------------------------------------------------


def incoming_or_new_correlation_id(value: str | None) -> str:
    value = (value or "").strip()
    return value if _VALID_CORRELATION_ID.match(value) else str(uuid.uuid4())


def correlation_id(request: Request) -> str:
    """The request's correlation id, as the middleware set it."""
    value = getattr(request.state, "correlation_id", None)
    return value or incoming_or_new_correlation_id(request.headers.get(CORRELATION_HEADER))


# -- Handlers -----------------------------------------------------------------------------


def error_response(
    request: Request,
    status_code: int,
    code: str,
    visibility: str,
    message: str,
    *,
    context: dict[str, Any] | None = None,
    detail: Any = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    cid = correlation_id(request)
    body: dict[str, Any] = {
        "source": SOURCE,
        "code": code,
        "visibility": visibility,
        "message": message,
    }
    if context:
        body["context"] = context
    body["correlationId"] = cid
    body["causes"] = []
    body["detail"] = message if detail is None else detail
    return JSONResponse(
        jsonable_encoder(body),
        status_code=status_code,
        headers={**(headers or {}), CORRELATION_HEADER: cid},
    )


async def _http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    if isinstance(exc, ServiceError):
        return error_response(
            request,
            exc.status_code,
            exc.code,
            exc.visibility,
            exc.message,
            context=exc.context,
            headers=exc.headers,
        )
    if exc.status_code == 404 and exc.detail == "Not Found":
        code = "ROUTE_NOT_FOUND"
    else:
        code = _STATUS_CODES.get(exc.status_code, "HTTP_ERROR")
    message = exc.detail if isinstance(exc.detail, str) and exc.detail else "The request failed."
    return error_response(
        request, exc.status_code, code, "system", message, detail=exc.detail, headers=exc.headers
    )


def _field(loc: tuple | list) -> str:
    parts = list(loc)
    if parts and parts[0] in ("body", "query", "path", "header", "cookie"):
        parts = parts[1:]
    out = ""
    for part in parts:
        out += f"[{part}]" if isinstance(part, int) else (f".{part}" if out else str(part))
    return out or "body"


async def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    errors = exc.errors()
    return error_response(
        request,
        422,
        "VALIDATION_ERROR",
        "user",
        "The request is not valid.",
        context={
            "errors": [
                {"field": _field(error.get("loc", ())), "message": error.get("msg", "")}
                for error in errors
            ]
        },
        # FastAPI's default 422 body, unchanged for existing callers
        detail=jsonable_encoder(errors),
    )


async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
    logger.exception(
        "Unhandled error", path=request.url.path, DGCorrelationId=correlation_id(request)
    )
    return error_response(
        request,
        500,
        "INTERNAL_ERROR",
        "system",
        "An unexpected error occurred. Report the correlationId to the operators.",
    )


def install_error_handlers(app: FastAPI) -> None:
    """Answer every error of ``app`` in the common format, with the correlation id."""
    app.add_exception_handler(StarletteHTTPException, _http_exception)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(Exception, _unhandled)
