"""The agent's only way to read or write anything: the backend's /internal API with the service token."""

from __future__ import annotations

import asyncio

import httpx


class BackendClient:
    def __init__(self, base_url: str, token: str, *, transport: httpx.AsyncBaseTransport | None = None, verify=True):
        # verify: a prebuilt SSLContext. httpx otherwise builds one per client, which blocks the event loop.
        self._http = httpx.AsyncClient(base_url=base_url, timeout=10.0, transport=transport, verify=verify,
                                       headers={"Authorization": f"Bearer {token}"})

    async def _post(self, path: str, body: dict) -> dict:
        r = await self._http.post(path, json=body)
        r.raise_for_status()
        return r.json()

    async def context(self, call_id: str) -> dict:
        """Retried once: a call that cannot load its context never starts, and the customer hears nothing."""
        for attempt in (1, 2):
            try:
                r = await self._http.get(f"/internal/calls/{call_id}/context")
                r.raise_for_status()
                return r.json()
            except (httpx.HTTPStatusError, httpx.TransportError):
                if attempt == 2:
                    raise
                await asyncio.sleep(0.5)
        raise RuntimeError("unreachable")

    async def customer(self, call_id: str) -> dict:
        r = await self._http.get(f"/internal/calls/{call_id}/customer")
        r.raise_for_status()
        return r.json()

    async def log(self, call_id: str, turns: list[dict], events: list[dict], status: str | None = None) -> None:
        await self._post(f"/internal/calls/{call_id}/log", {"turns": turns, "events": events, "status": status})

    async def watchdog(self, call_id: str, body: dict) -> dict:
        return await self._post(f"/internal/calls/{call_id}/watchdog", body)

    async def end(self, call_id: str) -> dict:
        return await self._post(f"/internal/calls/{call_id}/end", {})

    async def aclose(self) -> None:
        await self._http.aclose()
