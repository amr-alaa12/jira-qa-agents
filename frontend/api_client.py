"""The front end's only way to stories and drafts: the backend API."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

import requests

# Model B needs up to 280 s for one file; everything else is quick.
MODEL_TIMEOUT = 295
TIMEOUT = 90


class ApiError(Exception):
    """The backend refused the request; the text can be shown to the user."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class ApiClient:
    def __init__(self, base_url: str, token: str | None) -> None:
        self._base_url = base_url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {token}"} if token else {}

    def login_url(self, return_to: str) -> str:
        return f"{self._base_url}/auth/atlassian/login?{urlencode({'next': return_to})}"

    def me(self) -> dict[str, Any]:
        return self._call("GET", "/auth/me")

    def sync(self, project_key: str, site_id: str) -> dict[str, Any]:
        return self._call(
            "POST", "/stories/sync", json={"project_key": project_key, "site_id": site_id}
        )

    def stories(self, site_id: str) -> list[dict[str, Any]]:
        return self._call("GET", "/stories", params={"site_id": site_id})

    def drafts(self, story_key: str, site_id: str) -> list[dict[str, Any]]:
        return self._call("GET", f"/stories/{story_key}/drafts", params={"site_id": site_id})

    def create_draft(self, story_key: str, site_id: str, **body: Any) -> dict[str, Any]:
        return self._call(
            "POST",
            f"/stories/{story_key}/drafts",
            params={"site_id": site_id},
            json=body,
            timeout=MODEL_TIMEOUT,
        )

    def _call(self, method: str, path: str, timeout: float = TIMEOUT, **kwargs: Any) -> Any:
        try:
            response = requests.request(
                method, self._base_url + path, headers=self._headers, timeout=timeout, **kwargs
            )
        except requests.Timeout:
            raise ApiError("The backend did not answer in time.") from None
        except requests.RequestException:
            raise ApiError(f"Cannot reach the backend at {self._base_url}.") from None
        if response.ok:
            return response.json()
        try:
            detail = response.json()["detail"]
        except (ValueError, KeyError, TypeError):
            detail = f"The backend answered with status {response.status_code}."
        raise ApiError(detail if isinstance(detail, str) else "Invalid input.", response.status_code)
