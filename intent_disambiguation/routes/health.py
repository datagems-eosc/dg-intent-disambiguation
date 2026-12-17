import asyncio

from fastapi import APIRouter, Request

from intent_disambiguation import APP_COMMIT, APP_VERSION
from intent_disambiguation.llm import ScayleError
from intent_disambiguation.logging_setup import logger

router = APIRouter(prefix="/monitoring", tags=["Health"])

HEALTH_CHECK_TIMEOUT = 10.0


@router.get("/ready")
async def readiness() -> dict:
    """Readiness probe. Does not depend on SCAYLE: an LLM outage must not take the pod
    out of the Service, because the intent endpoint degrades gracefully."""
    return {"status": "ready"}


@router.get("/health-check")
async def check_health(request: Request) -> dict:
    """
    Report whether SCAYLE is reachable and the configured model is listed.

    Always returns HTTP 200 from a live pod; a problem shows up as `status: degraded`.
    `version` is the release tag the image was built from, `commit` its commit (when known).

    ```json
    {
        "status": "healthy",
        "version": "v1.0.0",
        "commit": "0123abc...",
        "scayle": {"status": "healthy", "model": "qwen3.8-flash-next", "model_available": true}
    }
    ```
    """
    model = request.app.state.settings.intent_model
    scayle = {"status": "healthy", "model": model, "model_available": True}
    try:
        models = await asyncio.wait_for(
            request.app.state.llm.list_models(), timeout=HEALTH_CHECK_TIMEOUT
        )
        if model not in models:
            scayle.update(
                status="degraded",
                model_available=False,
                message=f"Model {model!r} is not listed (ids are case sensitive)",
            )
    except (ScayleError, TimeoutError) as exc:
        # The endpoint is public: the cause (hosts, upstream bodies) goes to the log only
        logger.warning("SCAYLE health check failed", error=repr(exc))
        scayle.update(
            status="degraded",
            model_available=False,
            message="SCAYLE is unreachable or rejected the request; see the service log",
        )

    report = {"status": scayle["status"], "version": APP_VERSION}
    if APP_COMMIT:
        report["commit"] = APP_COMMIT
    report["scayle"] = scayle
    logger.info("Health check completed", report=report)
    return report
