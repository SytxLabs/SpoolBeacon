"""Spool weight / fill sensors and global stock sensors."""
from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import PERCENTAGE, UnitOfMass
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SpoolBeaconConfigEntry
from .coordinator import SpoolBeaconCoordinator
from .entity import SpoolBeaconEntity

_SPOOL_ATTRS = (
    "spool_code", "product_id", "rfid_uid", "secondary_rfid_uid", "material", "manufacturer", "product_name",
    "color_name", "color_hex", "color_name_2", "color_hex_2", "storage_location", "status", "fill_percent",
    "empty_weight_g", "below_min", "last_weight_update_at", "last_weight_update_source",
    "purchase_line_id", "purchase_price", "price_per_kg", "currency", "price_source", "remaining_value",
)


async def async_setup_entry(
    hass: HomeAssistant, entry: SpoolBeaconConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    async_add_entities([BelowMinSensor(coordinator)])
    known_spools: set[int] = set()
    known_materials: set[str] = set()
    known_currencies: set[str] = set()

    @callback
    def _add_new() -> None:
        new: list[SensorEntity] = []
        for spool_id in coordinator.data.spools.keys() - known_spools:
            known_spools.add(spool_id)
            new += [SpoolRemainingSensor(coordinator, spool_id), SpoolFillSensor(coordinator, spool_id)]
        materials = set(coordinator.data.stats.get("total_by_material_g", {}))
        for material in materials - known_materials:
            known_materials.add(material)
            new.append(MaterialTotalSensor(coordinator, material))
        currencies = set(coordinator.data.stats.get("stock_value_by_currency", {}))
        for currency in currencies - known_currencies:
            known_currencies.add(currency)
            new.append(StockValueSensor(coordinator, currency))
        if new:
            async_add_entities(new)

    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class _SpoolSensor(SpoolBeaconEntity, SensorEntity):
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: SpoolBeaconCoordinator, spool_id: int, key: str) -> None:
        super().__init__(coordinator)
        self._spool_id = spool_id
        self._attr_translation_key = key
        self._attr_unique_id = f"{self._entry_id}_spool_{spool_id}_{key}"
        self._attr_device_info = self.spool_device(coordinator.data.spools[spool_id])

    @property
    def _spool(self) -> dict | None:
        return self.coordinator.data.spools.get(self._spool_id)

    @property
    def available(self) -> bool:
        return super().available and self._spool is not None


class SpoolRemainingSensor(_SpoolSensor):
    _attr_device_class = SensorDeviceClass.WEIGHT
    _attr_native_unit_of_measurement = UnitOfMass.GRAMS
    _attr_suggested_display_precision = 0

    def __init__(self, coordinator: SpoolBeaconCoordinator, spool_id: int) -> None:
        super().__init__(coordinator, spool_id, "remaining")

    @property
    def native_value(self) -> float | None:
        return self._spool["remaining_weight_g"] if self._spool else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if not self._spool:
            return None
        return {"spool_id": self._spool_id} | {k: self._spool.get(k) for k in _SPOOL_ATTRS}


class SpoolFillSensor(_SpoolSensor):
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_suggested_display_precision = 0

    def __init__(self, coordinator: SpoolBeaconCoordinator, spool_id: int) -> None:
        super().__init__(coordinator, spool_id, "fill_level")

    @property
    def native_value(self) -> float | None:
        return self._spool["fill_percent"] if self._spool else None


class BelowMinSensor(SpoolBeaconEntity, SensorEntity):
    _attr_translation_key = "spools_below_min"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: SpoolBeaconCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{self._entry_id}_spools_below_min"
        self._attr_device_info = self.hub_device()

    @property
    def native_value(self) -> int:
        return self.coordinator.data.stats.get("spools_below_min", 0)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data
        ids = data.stats.get("spools_below_min_ids", [])
        return {
            "min_weight_g": data.settings.get("stock_min_weight_g"),
            "spools": [data.spools[i]["label"] for i in ids if i in data.spools],
            "spool_ids": ids,
        }


class MaterialTotalSensor(SpoolBeaconEntity, SensorEntity):
    _attr_translation_key = "material_total"
    _attr_device_class = SensorDeviceClass.WEIGHT
    _attr_native_unit_of_measurement = UnitOfMass.GRAMS
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 0

    def __init__(self, coordinator: SpoolBeaconCoordinator, material: str) -> None:
        super().__init__(coordinator)
        self._material = material
        self._attr_translation_placeholders = {"material": material}
        # Raw material, not slugified: "PLA" and "PLA+" must stay distinct.
        self._attr_unique_id = f"{self._entry_id}_material_{material.lower()}"
        self._attr_device_info = self.hub_device()

    @property
    def native_value(self) -> float:
        return self.coordinator.data.stats.get("total_by_material_g", {}).get(self._material, 0.0)


class StockValueSensor(SpoolBeaconEntity, SensorEntity):
    """Value of the remaining filament of all active spools, at purchase prices."""

    _attr_translation_key = "stock_value"
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_suggested_display_precision = 2

    def __init__(self, coordinator: SpoolBeaconCoordinator, currency: str) -> None:
        super().__init__(coordinator)
        self._currency = currency
        self._attr_native_unit_of_measurement = currency
        self._attr_translation_placeholders = {"currency": currency}
        self._attr_unique_id = f"{self._entry_id}_stock_value_{currency.lower()}"
        self._attr_device_info = self.hub_device()

    @property
    def native_value(self) -> float:
        return self.coordinator.data.stats.get("stock_value_by_currency", {}).get(self._currency, 0.0)
