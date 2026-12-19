"""Vertex Decisions routing and Application Default Credentials."""

from __future__ import annotations

import asyncio
from typing import Any

from s1gw.errors import UpstreamConfigError


def vertex_url(project: str, location: str) -> str:
    host = (
        "aiplatform.googleapis.com"
        if location == "global"
        else f"aiplatform.{location}.rep.googleapis.com"
    )
    return f"https://{host}/v1beta1/projects/{project}/locations/{location}/decisions"


class VertexAuth:
    """Reuse a single ADC object. Serialize refreshes and keep them off the event loop."""

    def __init__(self, project: str, timeout: float) -> None:
        self._project = project
        self._timeout = timeout
        self._credentials: Any = None
        self._lock = asyncio.Lock()

    def _headers(self, url: str) -> dict[str, str]:
        import google.auth
        from google.auth.exceptions import GoogleAuthError
        from google.auth.transport.requests import Request
        from requests import Session

        class BoundedRequest(Request):
            def __call__(
                request_self,
                url: str,
                method: str = "GET",
                body: bytes | None = None,
                headers: dict[str, str] | None = None,
                timeout: float | None = None,
                **kwargs: Any,
            ) -> Any:
                limit = self._timeout if timeout is None else min(timeout, self._timeout)
                return super().__call__(  # type: ignore[no-untyped-call]
                    url, method, body, headers, limit, **kwargs
                )

        try:
            with Session() as session:
                request = BoundedRequest(session=session)
                if self._credentials is None:
                    self._credentials, _ = google.auth.default(
                        scopes=["https://www.googleapis.com/auth/cloud-platform"],
                        quota_project_id=self._project,
                        request=request,
                    )
                headers: dict[str, str] = {}
                self._credentials.before_request(request, "POST", url, headers)
                # Use the explicitly chosen project, also for user ADC quota billing.
                headers["x-goog-user-project"] = self._project
                return headers
        except (GoogleAuthError, OSError, ValueError):
            # Exceptions can contain credential or identity data.
            raise UpstreamConfigError() from None

    async def headers(self, url: str) -> dict[str, str]:
        async with self._lock:
            return await asyncio.to_thread(self._headers, url)
