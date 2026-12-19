"""Service actions: weights, consumption, slot assignment, print usage, spools and products."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv

from .api import SpoolBeaconError
from .const import (
    ATTR_CONFIG_ENTRY_ID, ATTR_EXTERNAL_ID, ATTR_GROSS_G, ATTR_MODE, ATTR_PRINT_NAME, ATTR_PRINTER_ID,
    ATTR_PRODUCT_ID, ATTR_PROGRESS_PCT, ATTR_SLOT_KEY, ATTR_SPOOL_ID, ATTR_STATUS, ATTR_TRAY_UUID, ATTR_USAGE,
    ATTR_USED_G, ATTR_WEIGHT_G, BAMBU_TRAY_FIELDS, DOMAIN, EVENT_PRODUCT_CREATED, EVENT_SPOOL_CREATED,
    EVENT_SPOOL_UPDATED, SERVICE_ASSIGN_SCALE_READING, SERVICE_ASSIGN_SPOOL, SERVICE_CONSUME, SERVICE_CREATE_PRODUCT,
    SERVICE_CREATE_PURCHASE, SERVICE_CREATE_SPOOL, SERVICE_LIST_MANUFACTURERS, SERVICE_LIST_MATERIALS,
    SERVICE_LIST_PRODUCTS, SERVICE_REPORT_PRINT_USAGE, SERVICE_SCALE_READING, SERVICE_SET_WEIGHT, SERVICE_SYNC_BAMBU_SLOT,
    SERVICE_UPDATE_SPOOL,
)
from .coordinator import SpoolBeaconCoordinator

_BASE = {vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string}
_GRAMS = vol.All(vol.Coerce(float), vol.Range(min=0))

SET_WEIGHT_SCHEMA = vol.Schema({
    **_BASE,
    vol.Required(ATTR_SPOOL_ID): vol.Coerce(int),
    vol.Required(ATTR_WEIGHT_G): _GRAMS,
    vol.Optional(ATTR_MODE, default="net"): vol.In(["net", "gross"]),
})
CONSUME_SCHEMA = vol.Schema({
    **_BASE,
    vol.Required(ATTR_SPOOL_ID): vol.Coerce(int),
    vol.Required(ATTR_USED_G): _GRAMS,
})
ASSIGN_SPOOL_SCHEMA = vol.Schema({
    **_BASE,
    vol.Required(ATTR_PRINTER_ID): vol.Coerce(int),
    vol.Required(ATTR_SLOT_KEY): cv.string,
    vol.Optional(ATTR_SPOOL_ID): vol.Any(None, vol.Coerce(int)),
})
SCALE_READING_SCHEMA = vol.Schema({**_BASE, vol.Required(ATTR_GROSS_G): _GRAMS})
ASSIGN_SCALE_READING_SCHEMA = vol.Schema({**_BASE, vol.Required(ATTR_SPOOL_ID): vol.Coerce(int)})
REPORT_USAGE_SCHEMA = vol.Schema({
    **_BASE,
    vol.Required(ATTR_PRINTER_ID): vol.Coerce(int),
    vol.Optional(ATTR_EXTERNAL_ID): vol.Any(None, cv.string),
    vol.Optional(ATTR_PRINT_NAME): vol.Any(None, cv.string),
    vol.Optional(ATTR_STATUS, default="done"): vol.In(["done", "failed", "cancelled"]),
    vol.Optional(ATTR_PROGRESS_PCT, default=100): vol.All(vol.Coerce(float), vol.Range(min=0, max=100)),
    vol.Required(ATTR_USAGE): vol.All(
        cv.ensure_list,
        [vol.Schema({vol.Required(ATTR_SLOT_KEY): cv.string, vol.Required(ATTR_USED_G): _GRAMS})],
    ),
})

# Values come straight from Bambu sensor attributes, so accept strings/numbers and let the server validate.
_TRAY_VALUE = vol.Any(None, cv.string, vol.Coerce(float))
SYNC_BAMBU_SLOT_SCHEMA = vol.Schema({
    **_BASE,
    vol.Required(ATTR_PRINTER_ID): vol.Coerce(int),
    vol.Required(ATTR_SLOT_KEY): cv.string,
    vol.Required(ATTR_TRAY_UUID): vol.Any(None, cv.string),
    **{vol.Optional(f): _TRAY_VALUE for f in BAMBU_TRAY_FIELDS if f != ATTR_TRAY_UUID},
})
CREATE_SPOOL_SCHEMA = vol.Schema({
    **_BASE,
    vol.Required(ATTR_PRODUCT_ID): vol.Coerce(int),
    vol.Optional("initial_weight_g"): _GRAMS,
    vol.Optional("remaining_weight_g"): _GRAMS,
    vol.Optional("gross_g"): _GRAMS,
    vol.Optional("empty_weight_g"): _GRAMS,
    vol.Optional("rfid_uid"): cv.string,
    vol.Optional("secondary_rfid_uid"): cv.string,
    vol.Optional("storage_location"): cv.string,
    vol.Optional("notes"): cv.string,
})
SPOOL_STATUSES = ["new", "opened", "almost_empty", "empty", "archived"]
# Empty strings clear tags, storage location and notes.
UPDATE_SPOOL_SCHEMA = vol.Schema({
    **_BASE,
    vol.Required(ATTR_SPOOL_ID): vol.Coerce(int),
    vol.Optional("remaining_weight_g"): _GRAMS,
    vol.Optional("empty_weight_g"): _GRAMS,
    vol.Optional("rfid_uid"): vol.Any(None, cv.string),
    vol.Optional("secondary_rfid_uid"): vol.Any(None, cv.string),
    vol.Optional("storage_location"): vol.Any(None, cv.string),
    vol.Optional("notes"): vol.Any(None, cv.string),
    vol.Optional(ATTR_STATUS): vol.In(SPOOL_STATUSES),
    vol.Optional("purchase_line_id"): vol.Any(None, vol.Coerce(int)),
})
# One purchase line; spool_ids assigns existing stock spools, the rest of the quantity is created.
_PURCHASE_LINE_FIELDS = ("quantity", "unit_price", "spool_weight_g", "lot_number", "spool_ids")
CREATE_PURCHASE_SCHEMA = vol.Schema({
    **_BASE,
    vol.Required(ATTR_PRODUCT_ID): vol.Coerce(int),
    vol.Required("unit_price"): vol.All(vol.Coerce(float), vol.Range(min=0)),
    vol.Optional("quantity", default=1): vol.All(vol.Coerce(int), vol.Range(min=1)),
    vol.Optional("spool_weight_g"): vol.All(vol.Coerce(int), vol.Range(min=1)),
    vol.Optional("lot_number"): cv.string,
    vol.Optional("spool_ids"): vol.All(cv.ensure_list, [vol.Coerce(int)]),
    vol.Optional("create_spools"): cv.boolean,
    vol.Required("shop_name"): cv.string,
    vol.Optional("purchase_date"): cv.date,
    vol.Optional("order_number"): cv.string,
    vol.Optional("shipping_price"): vol.All(vol.Coerce(float), vol.Range(min=0)),
    vol.Optional("currency"): cv.string,
    vol.Optional("notes"): cv.string,
})
CREATE_PRODUCT_SCHEMA = vol.Schema({
    **_BASE,
    vol.Exclusive("manufacturer_id", "manufacturer"): vol.Coerce(int),
    vol.Exclusive("manufacturer_name", "manufacturer"): cv.string,
    vol.Required("name"): cv.string,
    vol.Required("material"): cv.string,
    vol.Required("color_name"): cv.string,
    vol.Optional("color_hex"): cv.string,
    vol.Optional("dual_color"): cv.boolean,
    vol.Optional("color_name_2"): cv.string,
    vol.Optional("color_hex_2"): cv.string,
    vol.Optional("diameter_mm"): vol.All(vol.Coerce(float), vol.Range(min=0.1, max=5)),
    vol.Optional("nominal_weight_g"): vol.All(vol.Coerce(int), vol.Range(min=1)),
    vol.Optional("empty_spool_weight_g"): _GRAMS,
    vol.Optional("manufacturer_empty_spool_weight_g"): _GRAMS,
    vol.Optional("filament_code"): cv.string,
    vol.Optional("notes"): cv.string,
})
LIST_PRODUCTS_SCHEMA = vol.Schema({
    **_BASE,
    vol.Optional("manufacturer_id"): vol.Coerce(int),
    vol.Optional("manufacturer"): cv.string,
    vol.Optional("material"): cv.string,
    vol.Optional("color"): cv.string,
    vol.Optional("query"): cv.string,
})
LIST_SCHEMA = vol.Schema(_BASE)


def _coordinator(hass: HomeAssistant, call: ServiceCall) -> SpoolBeaconCoordinator:
    entries = [
        e for e in hass.config_entries.async_entries(DOMAIN) if e.state is ConfigEntryState.LOADED
    ]
    entry_id = call.data.get(ATTR_CONFIG_ENTRY_ID)
    if entry_id:
        entries = [e for e in entries if e.entry_id == entry_id]
    if not entries:
        raise ServiceValidationError("No loaded SpoolBeacon instance found")
    if len(entries) > 1:
        raise ServiceValidationError("Several SpoolBeacon instances are set up; pass config_entry_id")
    return entries[0].runtime_data


async def _run(hass: HomeAssistant, call: ServiceCall, request) -> dict[str, Any]:
    coordinator = _coordinator(hass, call)
    try:
        result = await request(coordinator.api)
    except SpoolBeaconError as err:
        raise HomeAssistantError(str(err)) from err
    await coordinator.async_request_refresh()
    if isinstance(result, dict):
        return result
    return {"result": result}


async def _fetch(hass: HomeAssistant, call: ServiceCall, request) -> Any:
    """Read-only request: no refresh afterwards."""
    try:
        return await request(_coordinator(hass, call).api)
    except SpoolBeaconError as err:
        raise HomeAssistantError(str(err)) from err


def _payload(call: ServiceCall) -> dict[str, Any]:
    return {k: v for k, v in call.data.items() if k not in (ATTR_CONFIG_ENTRY_ID, ATTR_SPOOL_ID)}


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    async def set_weight(call: ServiceCall) -> ServiceResponse:
        spool_id, weight = call.data[ATTR_SPOOL_ID], call.data[ATTR_WEIGHT_G]
        if call.data[ATTR_MODE] == "gross":
            return await _run(hass, call, lambda api: api.weigh(spool_id, weight))
        return await _run(hass, call, lambda api: api.set_remaining(spool_id, weight))

    async def consume(call: ServiceCall) -> ServiceResponse:
        return await _run(
            hass, call, lambda api: api.consume(call.data[ATTR_SPOOL_ID], call.data[ATTR_USED_G])
        )

    async def assign_spool(call: ServiceCall) -> ServiceResponse:
        return await _run(hass, call, lambda api: api.assign_slot(
            call.data[ATTR_PRINTER_ID], call.data[ATTR_SLOT_KEY], call.data.get(ATTR_SPOOL_ID)
        ))

    async def scale_reading(call: ServiceCall) -> ServiceResponse:
        return await _run(hass, call, lambda api: api.scale_reading(call.data[ATTR_GROSS_G]))

    async def assign_scale_reading(call: ServiceCall) -> ServiceResponse:
        return await _run(hass, call, lambda api: api.assign_scale_reading(call.data[ATTR_SPOOL_ID]))

    async def report_print_usage(call: ServiceCall) -> ServiceResponse:
        report = {
            "status": call.data[ATTR_STATUS],
            "progress_pct": call.data[ATTR_PROGRESS_PCT],
            "usage": call.data[ATTR_USAGE],
        }
        for key in (ATTR_EXTERNAL_ID, ATTR_PRINT_NAME):
            if call.data.get(key):
                report[key] = call.data[key]
        return await _run(hass, call, lambda api: api.report_usage(call.data[ATTR_PRINTER_ID], report))

    async def sync_bambu_slot(call: ServiceCall) -> ServiceResponse:
        tray = {f: call.data[f] for f in BAMBU_TRAY_FIELDS if call.data.get(f) is not None}
        return await _run(hass, call, lambda api: api.bambu_sync_slot(
            call.data[ATTR_PRINTER_ID], call.data[ATTR_SLOT_KEY], tray
        ))

    async def create_spool(call: ServiceCall) -> ServiceResponse:
        spool = await _run(hass, call, lambda api: api.create_spool(_payload(call)))
        _coordinator(hass, call).fire_spool_event(EVENT_SPOOL_CREATED, spool)
        return spool

    async def update_spool(call: ServiceCall) -> ServiceResponse:
        changes = _payload(call)
        if "remaining_weight_g" in changes:
            changes["remaining_g"] = changes.pop("remaining_weight_g")
        if not changes:
            raise ServiceValidationError("Pass at least one field to change")
        spool = await _run(hass, call, lambda api: api.update_spool(call.data[ATTR_SPOOL_ID], changes))
        _coordinator(hass, call).fire_spool_event(EVENT_SPOOL_UPDATED, spool)
        return spool

    async def create_product(call: ServiceCall) -> ServiceResponse:
        product = await _run(hass, call, lambda api: api.create_product(_payload(call)))
        if product.get("created"):
            hass.bus.async_fire(
                EVENT_PRODUCT_CREATED, {"config_entry_id": _coordinator(hass, call).config_entry.entry_id, **product}
            )
        return product

    async def create_purchase(call: ServiceCall) -> ServiceResponse:
        payload = _payload(call)
        line = {"product_id": payload.pop(ATTR_PRODUCT_ID)}
        line |= {k: payload.pop(k) for k in _PURCHASE_LINE_FIELDS if k in payload}
        if "purchase_date" in payload:
            payload["purchase_date"] = payload["purchase_date"].isoformat()
        return await _run(hass, call, lambda api: api.create_purchase({**payload, "lines": [line]}))

    async def list_products(call: ServiceCall) -> ServiceResponse:
        filters = _payload(call)
        if "query" in filters:
            filters["q"] = filters.pop("query")
        return {"products": await _fetch(hass, call, lambda api: api.list_products(filters))}

    async def list_manufacturers(call: ServiceCall) -> ServiceResponse:
        return {"manufacturers": await _fetch(hass, call, lambda api: api.list_manufacturers())}

    async def list_materials(call: ServiceCall) -> ServiceResponse:
        return await _fetch(hass, call, lambda api: api.list_materials())

    for name, handler, schema in (
        (SERVICE_SET_WEIGHT, set_weight, SET_WEIGHT_SCHEMA),
        (SERVICE_CONSUME, consume, CONSUME_SCHEMA),
        (SERVICE_ASSIGN_SPOOL, assign_spool, ASSIGN_SPOOL_SCHEMA),
        (SERVICE_SCALE_READING, scale_reading, SCALE_READING_SCHEMA),
        (SERVICE_ASSIGN_SCALE_READING, assign_scale_reading, ASSIGN_SCALE_READING_SCHEMA),
        (SERVICE_REPORT_PRINT_USAGE, report_print_usage, REPORT_USAGE_SCHEMA),
        (SERVICE_SYNC_BAMBU_SLOT, sync_bambu_slot, SYNC_BAMBU_SLOT_SCHEMA),
        (SERVICE_CREATE_SPOOL, create_spool, CREATE_SPOOL_SCHEMA),
        (SERVICE_UPDATE_SPOOL, update_spool, UPDATE_SPOOL_SCHEMA),
        (SERVICE_CREATE_PRODUCT, create_product, CREATE_PRODUCT_SCHEMA),
        (SERVICE_CREATE_PURCHASE, create_purchase, CREATE_PURCHASE_SCHEMA),
    ):
        hass.services.async_register(
            DOMAIN, name, handler, schema=schema, supports_response=SupportsResponse.OPTIONAL
        )
    for name, handler, schema in (
        (SERVICE_LIST_PRODUCTS, list_products, LIST_PRODUCTS_SCHEMA),
        (SERVICE_LIST_MANUFACTURERS, list_manufacturers, LIST_SCHEMA),
        (SERVICE_LIST_MATERIALS, list_materials, LIST_SCHEMA),
    ):
        hass.services.async_register(
            DOMAIN, name, handler, schema=schema, supports_response=SupportsResponse.ONLY
        )
