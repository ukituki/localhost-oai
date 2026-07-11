from typing import Any

import httpx

from app.config import settings


class VisionAPIError(Exception):
    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class VisionClient:
    def __init__(self, base_url: str | None = None, timeout: float = 120.0) -> None:
        self.base_url = (base_url or settings.api_url).rstrip("/")
        self.timeout = timeout

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> Any:
        url = f"{self.base_url}{path}"
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.request(method, url, json=json, params=params)
                response.raise_for_status()
                if response.content:
                    return response.json()
                return {}
        except httpx.ConnectError as exc:
            raise VisionAPIError(
                f"Vision server unavailable at {self.base_url}. Start it with ./run-server.sh."
            ) from exc
        except httpx.HTTPStatusError as exc:
            detail = exc.response.text.strip() or exc.response.reason_phrase
            raise VisionAPIError(detail, status_code=exc.response.status_code) from exc

    async def health(self) -> dict[str, Any]:
        return await self._request("GET", "/health")

    async def get_status(self) -> dict[str, Any]:
        return await self._request("GET", "/api/status")

    async def observe(
        self,
        *,
        target: str | None = None,
        include_objects: bool = True,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"include_objects": include_objects}
        if target is not None:
            payload["target"] = target
        return await self._request("POST", "/api/observe", json=payload)

    async def list_detections(self, limit: int = 20) -> dict[str, Any]:
        return await self._request("GET", "/api/detections", params={"limit": limit})

    async def get_latest_detection(self) -> dict[str, Any] | None:
        return await self._request("GET", "/api/detections/latest")

    async def update_config(
        self,
        *,
        target: str | None = None,
        interval: float | None = None,
        cooldown: float | None = None,
        detecting: bool | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        if target is not None:
            payload["target"] = target
        if interval is not None:
            payload["interval"] = interval
        if cooldown is not None:
            payload["cooldown"] = cooldown
        if detecting is not None:
            payload["detecting"] = detecting
        return await self._request("POST", "/api/config", json=payload)
