"""Shared entity base and device helpers."""
from __future__ import annotations

from homeassistant.const import CONF_URL
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import SpoolBeaconCoordinator

# HA 2026.12+ links child devices by registry id; `via_device` is removed in 2027.8.
_HAS_VIA_DEVICE_ID = "via_device_id" in getattr(DeviceInfo, "__dataclass_fields__", {})


class SpoolBeaconEntity(CoordinatorEntity[SpoolBeaconCoordinator]):
    _attr_has_entity_name = True

    @property
    def _entry_id(self) -> str:
        return self.coordinator.config_entry.entry_id

    def hub_device(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self._entry_id)},
            name="SpoolBeacon",
            manufacturer="SytxLabs",
            configuration_url=self.coordinator.config_entry.data[CONF_URL],
        )

    def _parent(self) -> dict:
        if _HAS_VIA_DEVICE_ID and self.coordinator.hub_device_id:
            return {"via_device_id": self.coordinator.hub_device_id}
        return {"via_device": (DOMAIN, self._entry_id)}

    def printer_device(self, printer: dict) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, f"{self._entry_id}_printer_{printer['id']}")},
            name=printer["name"],
            model=printer.get("model"),
            **self._parent(),
        )

    def spool_device(self, spool: dict) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, f"{self._entry_id}_spool_{spool['id']}")},
            name=spool["label"],
            manufacturer=spool.get("manufacturer"),
            model=spool.get("material"),
            serial_number=spool.get("spool_code"),
            **self._parent(),
        )
