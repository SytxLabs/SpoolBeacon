"""Per-printer switch: automatically deduct reported print usage."""
from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SpoolBeaconConfigEntry
from .api import SpoolBeaconError
from .coordinator import SpoolBeaconCoordinator
from .entity import SpoolBeaconEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: SpoolBeaconConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    known: set[int] = set()

    @callback
    def _add_new() -> None:
        new = [AutoDeductSwitch(coordinator, pid) for pid in coordinator.data.printers.keys() - known]
        known.update(coordinator.data.printers.keys())
        if new:
            async_add_entities(new)

    async_add_entities([RfidAutoCreateSwitch(coordinator)])
    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class AutoDeductSwitch(SpoolBeaconEntity, SwitchEntity):
    _attr_translation_key = "auto_deduct"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: SpoolBeaconCoordinator, printer_id: int) -> None:
        super().__init__(coordinator)
        self._printer_id = printer_id
        self._attr_unique_id = f"{self._entry_id}_printer_{printer_id}_auto_deduct"
        self._attr_device_info = self.printer_device(coordinator.data.printers[printer_id])

    @property
    def available(self) -> bool:
        return super().available and self._printer_id in self.coordinator.data.printers

    @property
    def is_on(self) -> bool | None:
        printer = self.coordinator.data.printers.get(self._printer_id)
        return printer["auto_deduct"] if printer else None

    async def _set(self, enabled: bool) -> None:
        try:
            printer = await self.coordinator.api.set_auto_deduct(self._printer_id, enabled)
        except SpoolBeaconError as err:
            raise HomeAssistantError(str(err)) from err
        self.coordinator.apply_printer(printer)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)


class RfidAutoCreateSwitch(SpoolBeaconEntity, SwitchEntity):
    """Create unknown RFID spools (e.g. Bambu Lab) automatically when a slot reports them."""

    _attr_translation_key = "rfid_auto_create"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: SpoolBeaconCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{self._entry_id}_rfid_auto_create"
        self._attr_device_info = self.hub_device()

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.data.settings.get("rfid_auto_create")

    async def _set(self, enabled: bool) -> None:
        try:
            settings = await self.coordinator.api.update_settings(rfid_auto_create=enabled)
        except SpoolBeaconError as err:
            raise HomeAssistantError(str(err)) from err
        self.coordinator.apply_settings(settings)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)
