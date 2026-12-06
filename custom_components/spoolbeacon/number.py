"""Global settings exposed as numbers: minimum stock and scale tolerance."""
from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.number import NumberEntity, NumberEntityDescription, NumberMode
from homeassistant.const import EntityCategory, UnitOfMass
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SpoolBeaconConfigEntry
from .api import SpoolBeaconError
from .coordinator import SpoolBeaconCoordinator
from .entity import SpoolBeaconEntity


@dataclass(frozen=True, kw_only=True)
class SettingNumberDescription(NumberEntityDescription):
    setting: str


NUMBERS = (
    SettingNumberDescription(
        key="stock_min_weight_g",
        translation_key="stock_min_weight",
        setting="stock_min_weight_g",
        native_min_value=0,
        native_max_value=10000,
        native_step=10,
        native_unit_of_measurement=UnitOfMass.GRAMS,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
    ),
    SettingNumberDescription(
        key="scale_tolerance_g",
        translation_key="scale_tolerance",
        setting="scale_tolerance_g",
        native_min_value=0,
        native_max_value=100,
        native_step=0.5,
        native_unit_of_measurement=UnitOfMass.GRAMS,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: SpoolBeaconConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities(SettingNumber(entry.runtime_data, d) for d in NUMBERS)


class SettingNumber(SpoolBeaconEntity, NumberEntity):
    entity_description: SettingNumberDescription

    def __init__(self, coordinator: SpoolBeaconCoordinator, description: SettingNumberDescription) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{self._entry_id}_{description.key}"
        self._attr_device_info = self.hub_device()

    @property
    def native_value(self) -> float | None:
        return self.coordinator.data.settings.get(self.entity_description.setting)

    async def async_set_native_value(self, value: float) -> None:
        try:
            settings = await self.coordinator.api.update_settings(**{self.entity_description.setting: value})
        except SpoolBeaconError as err:
            raise HomeAssistantError(str(err)) from err
        self.coordinator.apply_settings(settings)
        # Minimum stock changes the below-minimum count.
        await self.coordinator.async_request_refresh()
