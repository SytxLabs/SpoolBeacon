"""Polling coordinator: one /ha/state call per interval feeds every entity."""
from __future__ import annotations

from dataclasses import dataclass, field
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import SpoolBeaconApi, SpoolBeaconAuthError, SpoolBeaconError
from .const import DEFAULT_SCAN_INTERVAL, DOMAIN

_LOGGER = logging.getLogger(__name__)


@dataclass
class SpoolBeaconData:
    spools: dict[int, dict] = field(default_factory=dict)
    printers: dict[int, dict] = field(default_factory=dict)
    stats: dict = field(default_factory=dict)
    settings: dict = field(default_factory=dict)

    def spool_label(self, spool_id: int | None) -> str | None:
        spool = self.spools.get(spool_id) if spool_id is not None else None
        return spool["label"] if spool else None


class SpoolBeaconCoordinator(DataUpdateCoordinator[SpoolBeaconData]):
    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, api: SpoolBeaconApi) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=DEFAULT_SCAN_INTERVAL,
        )
        self.api = api

    def apply_printer(self, printer: dict) -> None:
        """Show a write result immediately; the debounced refresh may lag up to 10 s."""
        self.data.printers[printer["id"]] = printer
        self.async_set_updated_data(self.data)

    def apply_settings(self, settings: dict) -> None:
        self.data.settings = settings
        self.async_set_updated_data(self.data)

    async def _async_update_data(self) -> SpoolBeaconData:
        try:
            raw = await self.api.get_state()
        except SpoolBeaconAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except SpoolBeaconError as err:
            raise UpdateFailed(str(err)) from err
        return SpoolBeaconData(
            spools={s["id"]: s for s in raw.get("spools", [])},
            printers={p["id"]: p for p in raw.get("printers", [])},
            stats=raw.get("stats", {}),
            settings=raw.get("settings", {}),
        )
