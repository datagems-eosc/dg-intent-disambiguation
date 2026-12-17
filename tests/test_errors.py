"""The DataGEMS common error format (issue #5): every 4XX/5XX, documented codes."""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from intent_disambiguation.errors import CODES, CORRELATION_HEADER, SOURCE
from intent_disambiguation.main import create_app

from .conftest import FakeLLM, make_settings

DOCS = Path(__file__).resolve().parents[1] / "docs" / "docs" / "error-codes.md"
REQUIRED_FIELDS = {"source", "code", "visibility", "message", "correlationId", "causes"}


@pytest.fixture
def crashing_client():
    """An app whose classifier raises an unexpected error with internal details."""

    class Crashing(FakeLLM):
        async def chat(self, model, messages, **kwargs):
            raise RuntimeError("password=hunter2 at postgresql://10.0.0.5:5432/db")

    app = create_app(settings=make_settings(), llm=Crashing())
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


def assert_error_object(response, status: int, code: str, visibility: str) -> dict:
    assert response.status_code == status
    assert response.headers["content-type"].startswith("application/json")
    body = response.json()
    assert REQUIRED_FIELDS <= body.keys()
    assert body["source"] == SOURCE
    assert body["code"] == code
    assert body["visibility"] == visibility
    assert body["message"]
    assert body["causes"] == []
    assert body["correlationId"] == response.headers[CORRELATION_HEADER]
    assert CODES[code].status == status or code == "HTTP_ERROR"
    return body


def test_validation_error(client):
    response = client.post("/api/v1/intent", json={"query": "   ", "context": {"history": 3}})

    body = assert_error_object(response, 422, "VALIDATION_ERROR", "user")
    fields = {error["field"] for error in body["context"]["errors"]}
    assert fields == {"query", "context.history"}
    # FastAPI's previous body is kept in "detail" for existing callers
    assert body["detail"][0]["loc"] == ["body", "query"]


def test_invalid_json_body(client):
    response = client.post(
        "/api/v1/intent", content="{not json", headers={"content-type": "application/json"}
    )

    assert_error_object(response, 422, "VALIDATION_ERROR", "user")


def test_unknown_route(client):
    assert_error_object(client.get("/api/v1/nothing"), 404, "ROUTE_NOT_FOUND", "system")


def test_wrong_method(client):
    assert_error_object(client.get("/api/v1/intent"), 405, "METHOD_NOT_ALLOWED", "system")


def test_unhandled_error_hides_its_details(crashing_client):
    response = crashing_client.post(
        "/api/v1/intent", json={"query": "q"}, headers={CORRELATION_HEADER: "req-42"}
    )

    body = assert_error_object(response, 500, "INTERNAL_ERROR", "system")
    assert body["correlationId"] == "req-42"
    assert "hunter2" not in response.text
    assert "10.0.0.5" not in response.text


def test_incoming_correlation_id_is_used(client):
    response = client.get("/api/v1/nothing", headers={CORRELATION_HEADER: "abc-123"})

    assert response.json()["correlationId"] == "abc-123"


def test_every_code_is_documented():
    documented = set(re.findall(r"^\| `([A-Z_]+)` \|", DOCS.read_text("utf-8"), re.MULTILINE))

    assert documented == set(CODES), "update docs/docs/error-codes.md"


def test_documented_status_and_visibility_match():
    rows = re.findall(
        r"^\| `([A-Z_]+)` \| (\d{3}|any) \| (user|system) \|", DOCS.read_text("utf-8"), re.M
    )

    for code, status, visibility in rows:
        spec = CODES[code]
        assert visibility == spec.visibility, code
        assert status == "any" or int(status) == spec.status, code


def test_openapi_declares_the_error_object():
    spec = create_app(settings=make_settings(), llm=FakeLLM()).openapi()

    responses = spec["paths"]["/api/v1/intent"]["post"]["responses"]
    for status in ("401", "403", "422", "503", "4XX", "5XX"):
        schema = responses[status]["content"]["application/json"]["schema"]
        assert schema == {"$ref": "#/components/schemas/ErrorResponse"}, status
