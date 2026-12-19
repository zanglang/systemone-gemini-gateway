from __future__ import annotations

import asyncio
import json
from unittest.mock import Mock

import google.auth
import httpx
import pytest
from google.auth.exceptions import DefaultCredentialsError
from opentelemetry.sdk.metrics import MeterProvider
from pydantic import ValidationError

from s1gw.config import Settings
from s1gw.errors import UpstreamConfigError
from s1gw.main import create_app
from s1gw.vertex import VertexAuth, vertex_url

PROJECT = "test-project"
PAYLOAD = {
    "model": "jev-latest",
    "state": "Synthetic",
    "questions": {"a": {"type": "noul", "instructions": "Is this synthetic?"}},
}


@pytest.mark.parametrize(
    ("location", "host"),
    [
        ("global", "aiplatform.googleapis.com"),
        ("us", "aiplatform.us.rep.googleapis.com"),
        ("eu", "aiplatform.eu.rep.googleapis.com"),
    ],
)
def test_vertex_url(location: str, host: str) -> None:
    assert vertex_url(PROJECT, location) == (
        f"https://{host}/v1beta1/projects/{PROJECT}/locations/{location}/decisions"
    )


@pytest.mark.parametrize("project", ["", "//localhost", "../other", "a b"])
def test_invalid_project(project: str) -> None:
    with pytest.raises(ValidationError, match="vertex_project"):
        Settings(gemini_backend="vertex", vertex_project=project)


async def test_reuses_adc_for_concurrent_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    creds = Mock()

    def apply(request: object, method: str, url: str, headers: dict[str, str]) -> None:
        headers["authorization"] = "Bearer synthetic-adc"

    creds.before_request.side_effect = apply
    discover = Mock(return_value=(creds, None))
    monkeypatch.setattr(google.auth, "default", discover)
    auth = VertexAuth(PROJECT, 2)
    url = vertex_url(PROJECT, "global")
    a, b = await asyncio.gather(auth.headers(url), auth.headers(url))
    assert a == b == {"authorization": "Bearer synthetic-adc", "x-goog-user-project": PROJECT}
    discover.assert_called_once()
    assert creds.before_request.call_count == 2


async def test_missing_credentials_redacted(monkeypatch: pytest.MonkeyPatch) -> None:
    discover = Mock(side_effect=DefaultCredentialsError("secret marker"))
    monkeypatch.setattr(google.auth, "default", discover)
    with pytest.raises(UpstreamConfigError) as exc:
        await VertexAuth(PROJECT, 2).headers(vertex_url(PROJECT, "eu"))
    assert exc.value.status_code == 502
    assert "secret marker" not in str(exc.value)


@pytest.mark.parametrize(
    ("status", "body", "expected"),
    [
        (
            200,
            {
                "answers": {"q0": {"type": "noul", "noul": 0.9}},
                "usage": {"total_input_tokens": 12, "total_output_tokens": 0, "total_tokens": 12},
            },
            200,
        ),
        (
            200,
            {"prompt_feedback": {"block_reason": "other", "block_reason_message": "secret marker"}},
            400,
        ),
        (400, {"error": {"code": 400, "message": "secret marker"}}, 400),
        (403, {"error": {"code": 403, "message": "secret marker"}}, 502),
    ],
)
async def test_gateway_vertex(
    monkeypatch: pytest.MonkeyPatch, status: int, body: dict[str, object], expected: int
) -> None:
    calls = 0

    async def headers(self: VertexAuth, url: str) -> dict[str, str]:
        return {"Authorization": "Bearer mock-vertex", "X-Goog-User-Project": PROJECT}

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert str(request.url) == vertex_url(PROJECT, "eu")
        assert request.headers["Authorization"] == "Bearer mock-vertex"
        assert request.headers["X-Goog-User-Project"] == PROJECT
        assert "x-goog-api-key" not in request.headers
        sent = json.loads(request.content)
        assert sent["model"] == "gemini-decision-2"
        assert sent["input"] == "Synthetic"
        return httpx.Response(status, json=body)

    monkeypatch.setattr(VertexAuth, "headers", headers)
    config = Settings(
        gemini_backend="vertex",
        vertex_project=PROJECT,
        vertex_location="eu",
        inbound_api_keys="inbound-only",
        otel_metrics_exporter="none",
    )
    provider = MeterProvider()
    app = create_app(config, provider, httpx.MockTransport(handler))
    try:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client,
        ):
            assert (await client.get("/readyz")).status_code == 200
            assert calls == 0
            response = await client.post(
                "/v1/systemone", json=PAYLOAD, headers={"Authorization": "Bearer inbound-only"}
            )
    finally:
        provider.shutdown()
    assert calls == 1
    assert response.status_code == expected
    assert "secret marker" not in response.text
    if expected == 200:
        assert response.json()["answers"]["a"]["noul"] == 0.9
        assert response.json()["usage"]["input_tokens"] == 12
