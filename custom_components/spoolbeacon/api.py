"""Thin async client for the SpoolBeacon REST API (/api/v1)."""
from __future__ import annotations

import asyncio
from typing import Any

import aiohttp


class SpoolBeaconError(Exception):
    """Request failed or the server returned an error."""


class SpoolBeaconAuthError(SpoolBeaconError):
    """API key missing, invalid or revoked."""


class SpoolBeaconApi:
    def __init__(self, session: aiohttp.ClientSession, url: str, api_key: str) -> None:
        self._session = session
        self._base = url.rstrip("/") + "/api/v1"
        self._headers = {"Authorization": f"Bearer {api_key}"}

    async def _request(
        self, method: str, path: str, payload: dict | None = None, params: dict | None = None
    ) -> Any:
        try:
            async with self._session.request(
                method,
                self._base + path,
                json=payload,
                params=params,
                headers=self._headers,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                if resp.status == 401:
                    raise SpoolBeaconAuthError("Invalid or revoked API key")
                try:
                    data = await resp.json(content_type=None)
                except (aiohttp.ContentTypeError, ValueError):
                    data = None
                if resp.status >= 400:
                    message = data.get("error") if isinstance(data, dict) else None
                    raise SpoolBeaconError(message or f"HTTP {resp.status}")
                return data
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise SpoolBeaconError(f"Cannot reach SpoolBeacon: {err}") from err

    async def get_state(self) -> dict:
        return await self._request("GET", "/ha/state")

    async def weigh(self, spool_id: int, gross_g: float) -> dict:
        return await self._request("POST", f"/spools/{spool_id}/weigh", {"gross_g": gross_g})

    async def set_remaining(self, spool_id: int, remaining_g: float) -> dict:
        return await self._request("PATCH", f"/spools/{spool_id}", {"remaining_g": remaining_g})

    async def consume(self, spool_id: int, used_g: float) -> dict:
        return await self._request("POST", f"/spools/{spool_id}/consume", {"used_g": used_g})

    async def scale_reading(self, gross_g: float) -> dict:
        return await self._request("POST", "/scale/readings", {"gross_g": gross_g})

    async def assign_scale_reading(self, spool_id: int) -> dict:
        return await self._request("POST", "/scale/assign", {"spool_id": spool_id})

    async def assign_slot(self, printer_id: int, slot_key: str, spool_id: int | None) -> dict:
        return await self._request(
            "PUT", f"/printers/{printer_id}/slots/{slot_key}", {"spool_id": spool_id}
        )

    async def set_auto_deduct(self, printer_id: int, enabled: bool) -> dict:
        return await self._request("PATCH", f"/printers/{printer_id}", {"auto_deduct": enabled})

    async def update_settings(self, **values: float | bool) -> dict:
        return await self._request("PATCH", "/settings", values)

    async def bambu_sync_slot(self, printer_id: int, slot_key: str, tray: dict) -> dict:
        return await self._request("POST", f"/printers/{printer_id}/slots/{slot_key}/bambu-sync", tray)

    async def create_spool(self, payload: dict) -> dict:
        return await self._request("POST", "/spools", payload)

    async def report_usage(self, printer_id: int, report: dict) -> dict:
        return await self._request("POST", f"/printers/{printer_id}/usage", report)

    async def update_spool(self, spool_id: int, changes: dict) -> dict:
        return await self._request("PATCH", f"/spools/{spool_id}", changes)

    async def create_product(self, payload: dict) -> dict:
        return await self._request("POST", "/products", payload)

    async def list_products(self, filters: dict) -> list[dict]:
        return await self._request("GET", "/products", params=filters or None)

    async def list_manufacturers(self) -> list[dict]:
        return await self._request("GET", "/manufacturers")

    async def list_materials(self) -> dict:
        return await self._request("GET", "/materials")

    async def create_purchase(self, payload: dict) -> dict:
        return await self._request("POST", "/purchases", payload)
