"""One opt-in synthetic Vertex request through the public gateway contract."""

from __future__ import annotations

import os

import httpx
import pytest

from s1gw.config import Settings
from s1gw.main import create_app
from tests.conftest import load_fixture

PROJECT = os.getenv("VERTEX_PROJECT", "")
LOCATION = os.getenv("VERTEX_LOCATION", "global")

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.getenv("RUN_VERTEX_LIVE") != "1" or not PROJECT,
        reason="explicitly set RUN_VERTEX_LIVE=1 and VERTEX_PROJECT",
    ),
]


async def test_vertex_decision_smoke() -> None:
    settings = Settings.model_validate(
        {
            "gemini_backend": "vertex",
            "vertex_project": PROJECT,
            "vertex_location": LOCATION,
            "otel_metrics_exporter": "none",
            "upstream_max_retries": 0,
        }
    )
    app = create_app(settings)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gw") as client,
    ):
        response = await client.post(
            "/v1/systemone", json=load_fixture("systemone", "01_ticket_triage.request.json")
        )
    assert response.status_code == 200, f"gateway returned HTTP {response.status_code}"
    result = response.json()
    assert result["model"] == "gemini-decision-2"
    assert set(result["answers"]) == {"is it a bug?", "severity", "team"}
    assert result["usage"]["input_tokens"] > 0
