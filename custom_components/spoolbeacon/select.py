"""One select per printer slot: which spool is loaded there."""
from __future__ import annotations

from typing import Any

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SpoolBeaconConfigEntry
from .api import SpoolBeaconError
from .const import EMPTY_SLOT_OPTION
from .coordinator import SpoolBeaconCoordinator
from .entity import SpoolBeaconEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: SpoolBeaconConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    known: set[tuple[int, str]] = set()

    @callback
    def _add_new() -> None:
        new = []
        for printer in coordinator.data.printers.values():
            for slot in printer["slots"]:
                key = (printer["id"], slot["slot_key"])
                if key not in known:
                    known.add(key)
                    new.append(SlotSelect(coordinator, printer["id"], slot["slot_key"]))
        if new:
            async_add_entities(new)

    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class SlotSelect(SpoolBeaconEntity, SelectEntity):
    _attr_translation_key = "slot"

    def __init__(self, coordinator: SpoolBeaconCoordinator, printer_id: int, slot_key: str) -> None:
        super().__init__(coordinator)
        self._printer_id = printer_id
        self._slot_key = slot_key
        printer = coordinator.data.printers[printer_id]
        self._attr_unique_id = f"{self._entry_id}_printer_{printer_id}_slot_{slot_key}"
        self._attr_device_info = self.printer_device(printer)
        self._attr_translation_placeholders = {"slot": self._slot["label"] if self._slot else slot_key}

    @property
    def _slot(self) -> dict | None:
        printer = self.coordinator.data.printers.get(self._printer_id)
        if not printer:
            return None
        return next((s for s in printer["slots"] if s["slot_key"] == self._slot_key), None)

    @property
    def available(self) -> bool:
        return super().available and self._slot is not None

    @property
    def options(self) -> list[str]:
        labels = sorted(s["label"] for s in self.coordinator.data.spools.values())
        current = self.current_option
        if current and current != EMPTY_SLOT_OPTION and current not in labels:
            labels.append(current)
        return [EMPTY_SLOT_OPTION, *labels]

    @property
    def current_option(self) -> str | None:
        slot = self._slot
        if not slot or slot["spool_id"] is None:
            return EMPTY_SLOT_OPTION
        # Archived spools are not in the active list; fall back to their code.
        return self.coordinator.data.spool_label(slot["spool_id"]) or slot["spool_code"]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        slot = self._slot
        spool = self.coordinator.data.spools.get(slot["spool_id"]) if slot and slot["spool_id"] else None
        return {"spool_id": slot["spool_id"] if slot else None} | {
            k: spool.get(k) if spool else None
            for k in ("material", "color_hex", "remaining_weight_g", "price_per_kg", "currency")
        }

    async def async_select_option(self, option: str) -> None:
        spool_id = None
        if option != EMPTY_SLOT_OPTION:
            spool_id = next(
                (sid for sid, s in self.coordinator.data.spools.items() if s["label"] == option), None
            )
            if spool_id is None:
                raise HomeAssistantError(f"Unknown spool: {option}")
        try:
            printer = await self.coordinator.api.assign_slot(self._printer_id, self._slot_key, spool_id)
        except SpoolBeaconError as err:
            raise HomeAssistantError(str(err)) from err
        self.coordinator.apply_printer(printer)
        # The spool may have been removed from a slot of another printer.
        await self.coordinator.async_request_refresh()
