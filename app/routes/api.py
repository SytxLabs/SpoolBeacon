import datetime
import hashlib
from functools import wraps
from pathlib import Path

import yaml
from quart import Blueprint, request, jsonify, Response
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload

from app.database import get_db
from app.models.api_key import ApiKey
from app.models.filament import FilamentProduct, Manufacturer
from app.models.print_job import PrintJob, PrintJobLine, PrintJobStatus
from app.models.printer import Printer, PrinterSlot
from app.models.purchase import Purchase, PurchaseLine
from app.models.scale_reading import ScaleReading
from app.models.spool import Spool, SpoolStatus
from app.print_job_service import (
    create_print_job, deduct_filament, restore_filament, find_insufficient_lines,
)
from app.settings_service import get_all as get_settings, set_many as set_settings
from app.spool_service import (
    apply_remaining, create_spool, effective_empty_weight, net_from_gross, unassign_spool_elsewhere,
)
from app.materials import KNOWN_MATERIALS
from app.pricing import spool_price, spool_price_options, usage_cost
from app.purchase_service import create_line_spools, resolve_link_ids
from app.rfid_service import normalize_rfid, parse_color, rfid_match, rfid_owner, sync_bambu_slot

api_bp = Blueprint("api", __name__, url_prefix="/api")

async def _json_error(status: int, message: str):
    return jsonify({"error": message}), status


def api_key_required(f):
    @wraps(f)
    async def wrapper(*args, **kwargs):
        header = request.headers.get("Authorization", "")
        if not header.startswith("Bearer "):
            return await _json_error(401, "Missing bearer token")
        token = header[7:]
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        async with get_db() as session:
            key = await session.scalar(
                select(ApiKey).where(ApiKey.token_hash == token_hash)
            )
            if not key:
                return await _json_error(401, "Invalid or revoked token")
            key.last_used_at = datetime.datetime.utcnow()
        return await f(*args, **kwargs)

    return wrapper

@api_bp.get("/v1/health")
async def health():
    return jsonify({"status": "ok"})

def _manufacturer_dict(m: Manufacturer) -> dict:
    return {
        "id": m.id,
        "name": m.name,
        "website": m.website,
        "empty_spool_weight_g": m.empty_spool_weight_g,
    }


@api_bp.get("/v1/manufacturers")
@api_key_required
async def list_manufacturers():
    async with get_db() as session:
        rows = (await session.execute(
            select(Manufacturer).order_by(Manufacturer.name)
        )).scalars().all()
    return jsonify([_manufacturer_dict(m) for m in rows])


def _clean_str(data: dict, key: str, max_len: int) -> str | None:
    value = data.get(key)
    if value is None:
        return None
    return str(value).strip()[:max_len] or None


async def _find_manufacturer(session, name: str) -> Manufacturer | None:
    return await session.scalar(
        select(Manufacturer).where(func.lower(Manufacturer.name) == name.lower())
    )


@api_bp.post("/v1/manufacturers")
@api_key_required
async def create_manufacturer():
    data = await request.get_json(silent=True) or {}
    name = _clean_str(data, "name", 128)
    if not name:
        return await _json_error(400, "'name' required")
    empty_weight, ok = _parse_optional_non_negative(data, "empty_spool_weight_g")
    if not ok:
        return await _json_error(400, "'empty_spool_weight_g' must be a non-negative number")
    async with get_db() as session:
        if await _find_manufacturer(session, name):
            return await _json_error(409, f"Manufacturer '{name}' already exists")
        mfr = Manufacturer(
            name=name, website=_clean_str(data, "website", 256), empty_spool_weight_g=empty_weight,
        )
        session.add(mfr)
        await session.flush()
        return jsonify(_manufacturer_dict(mfr)), 201


@api_bp.patch("/v1/manufacturers/<int:manufacturer_id>")
@api_key_required
async def patch_manufacturer(manufacturer_id: int):
    data = await request.get_json(silent=True) or {}
    if not {"empty_spool_weight_g", "website"} & data.keys():
        return await _json_error(400, "Body must include 'empty_spool_weight_g' or 'website'")
    empty_weight, ok = _parse_optional_non_negative(data, "empty_spool_weight_g")
    if not ok:
        return await _json_error(400, "'empty_spool_weight_g' must be a non-negative number or null")
    async with get_db() as session:
        mfr = await session.get(Manufacturer, manufacturer_id)
        if not mfr:
            return await _json_error(404, "Manufacturer not found")
        if "empty_spool_weight_g" in data:
            mfr.empty_spool_weight_g = empty_weight
        if "website" in data:
            mfr.website = _clean_str(data, "website", 256)
        await session.flush()
        return jsonify(_manufacturer_dict(mfr))


@api_bp.get("/v1/materials")
@api_key_required
async def list_materials():
    """Suggested materials plus every material already used by a product."""
    async with get_db() as session:
        used = (await session.execute(
            select(FilamentProduct.material).distinct().order_by(FilamentProduct.material)
        )).scalars().all()
    known_lower = {m.lower() for m in KNOWN_MATERIALS}
    return jsonify({
        "materials": [*KNOWN_MATERIALS, *(m for m in used if m.lower() not in known_lower)],
        "used": list(used),
    })


@api_bp.get("/v1/products")
@api_key_required
async def list_products():
    """Optional filters: manufacturer_id, manufacturer (name), material, color (name or #hex), q (name)."""
    args = request.args
    q = (
        select(FilamentProduct)
        .join(FilamentProduct.manufacturer)
        .options(selectinload(FilamentProduct.manufacturer))
        .order_by(Manufacturer.name, FilamentProduct.material, FilamentProduct.name, FilamentProduct.color_name)
    )
    if args.get("manufacturer_id", "").isdigit():
        q = q.where(FilamentProduct.manufacturer_id == int(args["manufacturer_id"]))
    if args.get("manufacturer"):
        q = q.where(func.lower(Manufacturer.name) == args["manufacturer"].strip().lower())
    if args.get("material"):
        q = q.where(func.lower(FilamentProduct.material) == args["material"].strip().lower())
    if args.get("color"):
        color = args["color"].strip()
        hex_value = parse_color(color) if color.startswith("#") else None
        if hex_value:
            q = q.where(func.upper(FilamentProduct.color_hex) == hex_value)
        else:
            q = q.where(func.lower(FilamentProduct.color_name).contains(color.lower()))
    if args.get("q"):
        q = q.where(func.lower(FilamentProduct.name).contains(args["q"].strip().lower()))
    async with get_db() as session:
        rows = (await session.execute(q)).scalars().all()
    return jsonify([_product_summary(p) for p in rows])


def _parse_product(data: dict) -> tuple[dict | None, str | None]:
    """Validate a product body. Returns (fields, error)."""
    fields: dict = {}
    for key, max_len in (("name", 128), ("material", 64), ("color_name", 64)):
        fields[key] = _clean_str(data, key, max_len)
        if not fields[key]:
            return None, f"'{key}' required"
    dual = data.get("dual_color")
    if dual is not None and not isinstance(dual, bool):
        return None, "'dual_color' must be a boolean"
    for key in ("color_hex", "color_hex_2"):
        raw = _clean_str(data, key, 16)
        fields[key] = parse_color(raw) if raw else None
        if raw and not fields[key]:
            return None, f"'{key}' must be a hex color like #1A2B3C"
    fields["color_name_2"] = _clean_str(data, "color_name_2", 64)
    if dual is False:
        fields["color_name_2"] = fields["color_hex_2"] = None
    elif dual and not (fields["color_name_2"] or fields["color_hex_2"]):
        return None, "'dual_color' needs 'color_name_2' or 'color_hex_2'"
    try:
        fields["diameter_mm"] = float(data.get("diameter_mm") or 1.75)
        fields["nominal_weight_g"] = int(data.get("nominal_weight_g") or 1000)
    except (TypeError, ValueError):
        return None, "'diameter_mm' and 'nominal_weight_g' must be numbers"
    if fields["diameter_mm"] <= 0 or fields["nominal_weight_g"] <= 0:
        return None, "'diameter_mm' and 'nominal_weight_g' must be positive"
    fields["empty_spool_weight_g"], ok = _parse_optional_non_negative(data, "empty_spool_weight_g")
    if not ok:
        return None, "'empty_spool_weight_g' must be a non-negative number"
    fields["filament_code"] = _clean_str(data, "filament_code", 32)
    fields["notes"] = _clean_str(data, "notes", 10000)
    return fields, None


@api_bp.post("/v1/products")
@api_key_required
async def create_product():
    """Create a filament product; the manufacturer is created by name when unknown.

    Returns the existing product (200, created=false) when manufacturer, name, material,
    color and diameter already match, so retries do not create duplicates.
    """
    data = await request.get_json(silent=True) or {}
    fields, error = _parse_product(data)
    if error:
        return await _json_error(400, error)
    mfr_name = _clean_str(data, "manufacturer_name", 128)
    mfr_empty_weight, ok = _parse_optional_non_negative(data, "manufacturer_empty_spool_weight_g")
    if not ok:
        return await _json_error(400, "'manufacturer_empty_spool_weight_g' must be a non-negative number")

    async with get_db() as session:
        mfr = None
        if data.get("manufacturer_id") is not None:
            try:
                mfr = await session.get(Manufacturer, int(data["manufacturer_id"]))
            except (TypeError, ValueError):
                return await _json_error(400, "'manufacturer_id' must be an integer")
            if not mfr:
                return await _json_error(404, "Manufacturer not found")
        elif mfr_name:
            mfr = await _find_manufacturer(session, mfr_name)
        else:
            return await _json_error(400, "'manufacturer_id' or 'manufacturer_name' required")
        manufacturer_created = mfr is None
        if mfr is None:
            mfr = Manufacturer(name=mfr_name, empty_spool_weight_g=mfr_empty_weight)
            session.add(mfr)
            await session.flush()

        existing = await session.scalar(
            select(FilamentProduct).where(
                FilamentProduct.manufacturer_id == mfr.id,
                FilamentProduct.name == fields["name"],
                FilamentProduct.material == fields["material"],
                FilamentProduct.color_name == fields["color_name"],
                FilamentProduct.diameter_mm == fields["diameter_mm"],
            )
        )
        product = existing or FilamentProduct(manufacturer_id=mfr.id, **fields)
        if not existing:
            session.add(product)
            await session.flush()
        product = (await session.execute(
            select(FilamentProduct).options(selectinload(FilamentProduct.manufacturer))
            .where(FilamentProduct.id == product.id).execution_options(populate_existing=True)
        )).scalar_one()
        result = _product_summary(product)
        result["created"] = existing is None
        result["manufacturer_created"] = manufacturer_created
        return jsonify(result), 200 if existing else 201


@api_bp.get("/v1/products/<int:product_id>")
@api_key_required
async def get_product(product_id: int):
    async with get_db() as session:
        product = (await session.execute(
            select(FilamentProduct)
            .options(
                selectinload(FilamentProduct.manufacturer),
                selectinload(FilamentProduct.spools),
            )
            .where(FilamentProduct.id == product_id)
        )).scalar_one_or_none()
    if not product:
        return await _json_error(404, "Product not found")
    data = _product_summary(product)
    data["spools"] = [_spool_dict(s) for s in product.spools]
    return jsonify(data)


def _product_summary(p: FilamentProduct) -> dict:
    return {
        "id": p.id,
        "name": p.name,
        "manufacturer": p.manufacturer.name,
        "manufacturer_id": p.manufacturer_id,
        "material": p.material,
        "color_name": p.color_name,
        "color_hex": p.color_hex,
        "color_name_2": p.color_name_2,
        "color_hex_2": p.color_hex_2,
        "diameter_mm": p.diameter_mm,
        "nominal_weight_g": p.nominal_weight_g,
        "empty_spool_weight_g": p.empty_spool_weight_g,
        "effective_empty_spool_weight_g": (
            p.empty_spool_weight_g if p.empty_spool_weight_g is not None
            else p.manufacturer.empty_spool_weight_g
        ),
        "filament_code": p.filament_code,
        "display_name": p.display_name,
        "notes": p.notes,
    }

@api_bp.get("/v1/spools")
@api_key_required
async def list_spools():
    status_filter = request.args.get("status")
    async with get_db() as session:
        q = _spool_query().order_by(Spool.id)
        if status_filter:
            try:
                q = q.where(Spool.status == SpoolStatus[status_filter])
            except KeyError:
                valid = [s.value for s in SpoolStatus]
                return await _json_error(400, f"Invalid status. Valid values: {valid}")
        rows = (await session.execute(q)).scalars().all()
    return jsonify([_spool_dict(s) for s in rows])


@api_bp.get("/v1/spools/<int:spool_id>")
@api_key_required
async def get_spool(spool_id: int):
    async with get_db() as session:
        spool = (await session.execute(_spool_query().where(Spool.id == spool_id))).scalar_one_or_none()
    if not spool:
        return await _json_error(404, "Spool not found")
    return jsonify(_spool_dict(spool))


_SPOOL_PATCH_FIELDS = (
    "remaining_g", "rfid_uid", "secondary_rfid_uid", "empty_weight_g", "storage_location", "notes", "status",
    "purchase_line_id",
)


@api_bp.patch("/v1/spools/<int:spool_id>")
@api_key_required
async def patch_spool(spool_id: int):
    """Partial update; null or "" clears rfid_uid, secondary_rfid_uid, empty_weight_g, storage_location, notes."""
    data = await request.get_json(silent=True) or {}
    if not set(_SPOOL_PATCH_FIELDS) & data.keys():
        return await _json_error(400, f"Body must include one of: {list(_SPOOL_PATCH_FIELDS)}")
    remaining = None
    if "remaining_g" in data:
        remaining = _parse_non_negative(data, "remaining_g")
        if remaining is None:
            return await _json_error(400, "'remaining_g' must be a non-negative number")
    empty_weight, ok = _parse_optional_non_negative(data, "empty_weight_g")
    if not ok:
        return await _json_error(400, "'empty_weight_g' must be a non-negative number or null")
    status = None
    if "status" in data:
        try:
            status = SpoolStatus(data["status"])
        except ValueError:
            return await _json_error(400, f"Invalid status. Valid values: {[s.value for s in SpoolStatus]}")
    tags = {key: normalize_rfid(data.get(key)) for key in ("rfid_uid", "secondary_rfid_uid") if key in data}

    async with get_db() as session:
        spool = (await session.execute(
            _spool_query().where(Spool.id == spool_id).with_for_update()
        )).scalar_one_or_none()
        if not spool:
            return await _json_error(404, "Spool not found")
        error = await _check_tags(session, spool, tags)
        if not error and "purchase_line_id" in data:
            error = await _set_purchase_line(session, spool, data["purchase_line_id"])
        if error:
            return await _json_error(*error)
        for key, uid in tags.items():
            setattr(spool, key, uid)
        if "empty_weight_g" in data:
            spool.empty_weight_g = empty_weight
        for key, max_len in (("storage_location", 128), ("notes", 10000)):
            if key in data:
                setattr(spool, key, _clean_str(data, key, max_len))
        if remaining is not None:
            apply_remaining(spool, remaining, "api")
        if status is not None:
            spool.status = status
        await session.flush()
        return jsonify(_spool_dict(spool))


async def _check_tags(session, spool: Spool, tags: dict) -> tuple[int, str] | None:
    """Validate new tag ids for a spool; returns (status, message) on error."""
    new_primary = tags.get("rfid_uid", spool.rfid_uid)
    if new_primary and new_primary == tags.get("secondary_rfid_uid", spool.secondary_rfid_uid):
        return 400, "'rfid_uid' and 'secondary_rfid_uid' must differ"
    for uid in tags.values():
        owner = await rfid_owner(session, uid, spool.id)
        if owner:
            return 409, f"Tag {uid} is already used by spool {owner}"
    return None


async def _set_purchase_line(session, spool: Spool, raw) -> tuple[int, str] | None:
    """Link a spool to a purchase line (None detaches it); returns (status, message) on error."""
    if raw is None:
        spool.purchase_line = None
        return None
    try:
        line = await session.get(PurchaseLine, int(raw))
    except (TypeError, ValueError):
        return 400, "'purchase_line_id' must be an integer or null"
    if not line:
        return 404, "Purchase line not found"
    if line.filament_product_id != spool.filament_product_id:
        return 400, "The purchase line is for a different product"
    spool.purchase_line = line
    return None


def _spool_dict(s: Spool) -> dict:
    d = {
        "id": s.id,
        "spool_code": s.spool_code,
        "rfid_uid": s.rfid_uid,
        "secondary_rfid_uid": s.secondary_rfid_uid,
        "product_id": s.filament_product_id,
        "purchase_line_id": s.purchase_line_id,
        "status": s.status.value,
        "initial_weight_g": s.initial_weight_g,
        "remaining_weight_g": s.remaining_weight_g,
        "fill_percent": s.fill_percent,
        "storage_location": s.storage_location,
        "storage_status": s.storage_status.value,
        "notes": s.notes,
        "opened_at": s.opened_at.isoformat() if s.opened_at else None,
        "last_dried_at": s.last_dried_at.isoformat() if s.last_dried_at else None,
        "last_weight_update_at": s.last_weight_update_at.isoformat() if s.last_weight_update_at else None,
        "last_weight_update_source": s.last_weight_update_source,
        "created_at": s.created_at.isoformat() if s.created_at else None,
        **spool_price(s),
    }
    if "filament_product" in s.__dict__ and s.__dict__["filament_product"] is not None:
        p = s.__dict__["filament_product"]
        mfr = p.__dict__.get("manufacturer")
        d["product_name"] = p.name
        d["manufacturer"] = mfr.name if mfr else None
        d["material"] = p.material
        d["color_name"] = p.color_name
        d["color_hex"] = p.color_hex
        d["color_name_2"] = p.color_name_2
        d["color_hex_2"] = p.color_hex_2
        if mfr is not None:
            d["empty_weight_g"] = effective_empty_weight(s)
    return d


def _spool_query():
    return select(Spool).options(
        selectinload(Spool.filament_product).selectinload(FilamentProduct.manufacturer),
        *spool_price_options(),
    )


def _float_setting(settings: dict, key: str) -> float:
    try:
        return max(0.0, float(settings.get(key) or 0))
    except (TypeError, ValueError):
        return 0.0


def _parse_non_negative(data: dict, key: str) -> float | None:
    try:
        value = float(data[key])
    except (KeyError, TypeError, ValueError):
        return None
    return value if value >= 0 else None


async def _weigh(session, spool: Spool, gross_g: float) -> tuple[dict | None, str | None]:
    """Apply a gross scale reading to a spool. Returns (result, error)."""
    net = net_from_gross(spool, gross_g)
    if net is None:
        return None, (
            f"No empty spool weight known for {spool.spool_code}; set it on the spool, "
            "product or manufacturer"
        )
    if net < 0:
        return None, f"Gross weight {gross_g} g is below the empty spool weight"
    tolerance = _float_setting(await get_settings(session), "scale.tolerance_g")
    updated = abs(net - spool.remaining_weight_g) > tolerance
    if updated:
        apply_remaining(spool, net, "scale")
        await session.flush()
    return {
        "updated": updated,
        "gross_g": gross_g,
        "net_g": round(net, 1),
        "tolerance_g": tolerance,
        "spool": _spool_dict(spool),
    }, None


@api_bp.get("/v1/spools/by-code/<path:code>")
@api_key_required
async def get_spool_by_code(code: str):
    async with get_db() as session:
        spool = (await session.execute(
            _spool_query().where(Spool.spool_code == code)
        )).scalar_one_or_none()
    if not spool:
        return await _json_error(404, "Spool not found")
    return jsonify(_spool_dict(spool))


@api_bp.get("/v1/spools/by-rfid/<uid>")
@api_key_required
async def get_spool_by_rfid(uid: str):
    normalized = normalize_rfid(uid)
    if normalized is None:
        return await _json_error(404, "Spool not found")
    async with get_db() as session:
        spool = (await session.execute(
            _spool_query().where(rfid_match(normalized))
        )).scalar_one_or_none()
    if not spool:
        return await _json_error(404, "Spool not found")
    return jsonify(_spool_dict(spool))


def _parse_optional_non_negative(data: dict, key: str) -> tuple[float | None, bool]:
    if data.get(key) is None:
        return None, True
    value = _parse_non_negative(data, key)
    return value, value is not None


@api_bp.post("/v1/spools")
@api_key_required
async def create_spool_endpoint():
    """Create a spool outside a purchase, e.g. a third-party spool weighed on the scale."""
    data = await request.get_json(silent=True) or {}
    try:
        product_id = int(data["product_id"])
    except (KeyError, TypeError, ValueError):
        return await _json_error(400, "'product_id' (int) required")
    values = {}
    for key in ("initial_weight_g", "remaining_weight_g", "gross_g", "empty_weight_g"):
        values[key], ok = _parse_optional_non_negative(data, key)
        if not ok:
            return await _json_error(400, f"'{key}' must be a non-negative number")
    if values["remaining_weight_g"] is not None and values["gross_g"] is not None:
        return await _json_error(400, "Pass either 'remaining_weight_g' or 'gross_g', not both")
    rfid_uid = normalize_rfid(data.get("rfid_uid"))
    secondary_rfid_uid = normalize_rfid(data.get("secondary_rfid_uid"))
    if rfid_uid and rfid_uid == secondary_rfid_uid:
        return await _json_error(400, "'rfid_uid' and 'secondary_rfid_uid' must differ")

    async with get_db() as session:
        product = (await session.execute(
            select(FilamentProduct).options(selectinload(FilamentProduct.manufacturer))
            .where(FilamentProduct.id == product_id)
        )).scalar_one_or_none()
        if not product:
            return await _json_error(404, "Product not found")
        for uid in (rfid_uid, secondary_rfid_uid):
            owner = await rfid_owner(session, uid)
            if owner:
                return await _json_error(409, f"Tag {uid} is already used by spool {owner}")

        initial = values["initial_weight_g"] or float(product.nominal_weight_g or 1000)
        remaining = values["remaining_weight_g"]
        if values["gross_g"] is not None:
            tare = values["empty_weight_g"]
            if tare is None:
                tare = product.empty_spool_weight_g
            if tare is None and product.manufacturer is not None:
                tare = product.manufacturer.empty_spool_weight_g
            if tare is None:
                return await _json_error(422, "No empty spool weight known for 'gross_g'")
            remaining = values["gross_g"] - tare
            if remaining < 0:
                return await _json_error(422, "'gross_g' is below the empty spool weight")
        spool = await create_spool(
            session, product.id, initial, initial if remaining is None else remaining,
            "scale" if values["gross_g"] is not None else "api",
            rfid_uid=rfid_uid,
            secondary_rfid_uid=secondary_rfid_uid,
            empty_weight_g=values["empty_weight_g"],
            storage_location=str(data.get("storage_location") or "").strip()[:128] or None,
            notes=str(data.get("notes") or "").strip() or None,
        )
        spool = (await session.execute(
            _spool_query().where(Spool.id == spool.id).execution_options(populate_existing=True)
        )).scalar_one()
        return jsonify(_spool_dict(spool)), 201


@api_bp.post("/v1/spools/<int:spool_id>/weigh")
@api_key_required
async def weigh_spool(spool_id: int):
    data = await request.get_json(silent=True) or {}
    gross = _parse_non_negative(data, "gross_g")
    if gross is None:
        return await _json_error(400, "'gross_g' must be a non-negative number")
    async with get_db() as session:
        spool = (await session.execute(
            _spool_query().where(Spool.id == spool_id).with_for_update()
        )).scalar_one_or_none()
        if not spool:
            return await _json_error(404, "Spool not found")
        result, error = await _weigh(session, spool, gross)
    if error:
        return await _json_error(422, error)
    return jsonify(result)


@api_bp.post("/v1/spools/<int:spool_id>/consume")
@api_key_required
async def consume_spool(spool_id: int):
    data = await request.get_json(silent=True) or {}
    used = _parse_non_negative(data, "used_g")
    if used is None:
        return await _json_error(400, "'used_g' must be a non-negative number")
    async with get_db() as session:
        spool = (await session.execute(
            _spool_query().where(Spool.id == spool_id).with_for_update()
        )).scalar_one_or_none()
        if not spool:
            return await _json_error(404, "Spool not found")
        apply_remaining(spool, spool.remaining_weight_g - used, "api-consume")
        await session.flush()
        return jsonify(_spool_dict(spool))


_SCALE_READING_MAX_AGE = datetime.timedelta(minutes=10)


@api_bp.post("/v1/scale/readings")
@api_key_required
async def create_scale_reading():
    data = await request.get_json(silent=True) or {}
    gross = _parse_non_negative(data, "gross_g")
    if gross is None:
        return await _json_error(400, "'gross_g' must be a non-negative number")
    async with get_db() as session:
        reading = ScaleReading(gross_g=gross, created_at=datetime.datetime.utcnow())
        session.add(reading)
        await session.flush()
        return jsonify({
            "id": reading.id,
            "gross_g": reading.gross_g,
            "created_at": reading.created_at.isoformat(),
        }), 201


@api_bp.post("/v1/scale/assign")
@api_key_required
async def assign_scale_reading():
    data = await request.get_json(silent=True) or {}
    try:
        spool_id = int(data["spool_id"])
    except (KeyError, TypeError, ValueError):
        return await _json_error(400, "'spool_id' (int) required")

    async with get_db() as session:
        cutoff = datetime.datetime.utcnow() - _SCALE_READING_MAX_AGE
        reading = await session.scalar(
            select(ScaleReading)
            .where(ScaleReading.consumed_at.is_(None), ScaleReading.created_at >= cutoff)
            .order_by(ScaleReading.created_at.desc(), ScaleReading.id.desc())
            .limit(1)
            .with_for_update()
        )
        if not reading:
            return await _json_error(404, "No unassigned scale reading from the last 10 minutes")
        spool = (await session.execute(
            _spool_query().where(Spool.id == spool_id).with_for_update()
        )).scalar_one_or_none()
        if not spool:
            return await _json_error(404, "Spool not found")
        result, error = await _weigh(session, spool, reading.gross_g)
        if error:
            return await _json_error(422, error)
        reading.consumed_at = datetime.datetime.utcnow()
        result["reading_id"] = reading.id
        return jsonify(result)


# ── Printers / slots ─────────────────────────────────────────────────────────

def _printer_query():
    return select(Printer).options(selectinload(Printer.slots).selectinload(PrinterSlot.spool))


def _printer_dict(p: Printer) -> dict:
    return {
        "id": p.id,
        "name": p.name,
        "model": p.model,
        "auto_deduct": p.auto_deduct,
        "slots": [
            {
                "slot_key": sl.slot_key,
                "label": sl.display_label,
                "spool_id": sl.spool_id,
                "spool_code": sl.spool.spool_code if sl.spool else None,
            }
            for sl in p.slots
        ],
    }


@api_bp.get("/v1/printers")
@api_key_required
async def list_printers():
    async with get_db() as session:
        rows = (await session.execute(_printer_query().order_by(Printer.name))).scalars().all()
    return jsonify([_printer_dict(p) for p in rows])


@api_bp.get("/v1/printers/<int:printer_id>")
@api_key_required
async def get_printer(printer_id: int):
    async with get_db() as session:
        printer = (await session.execute(
            _printer_query().where(Printer.id == printer_id)
        )).scalar_one_or_none()
    if not printer:
        return await _json_error(404, "Printer not found")
    return jsonify(_printer_dict(printer))


@api_bp.patch("/v1/printers/<int:printer_id>")
@api_key_required
async def patch_printer(printer_id: int):
    data = await request.get_json(silent=True) or {}
    if not isinstance(data.get("auto_deduct"), bool):
        return await _json_error(400, "Body must include boolean 'auto_deduct'")
    async with get_db() as session:
        printer = (await session.execute(
            _printer_query().where(Printer.id == printer_id)
        )).scalar_one_or_none()
        if not printer:
            return await _json_error(404, "Printer not found")
        printer.auto_deduct = data["auto_deduct"]
        await session.flush()
        return jsonify(_printer_dict(printer))


@api_bp.put("/v1/printers/<int:printer_id>/slots/<slot_key>")
@api_key_required
async def assign_slot(printer_id: int, slot_key: str):
    data = await request.get_json(silent=True)
    if not isinstance(data, dict) or "spool_id" not in data:
        return await _json_error(400, "Body must include 'spool_id' (int or null)")
    raw = data["spool_id"]
    spool_id = None
    if raw is not None:
        try:
            spool_id = int(raw)
        except (TypeError, ValueError):
            return await _json_error(400, "'spool_id' must be an integer or null")

    async with get_db() as session:
        slot = await session.scalar(
            select(PrinterSlot).where(
                PrinterSlot.printer_id == printer_id, PrinterSlot.slot_key == slot_key
            )
        )
        if not slot:
            return await _json_error(404, "Printer slot not found")
        if spool_id is not None:
            spool = await session.get(Spool, spool_id)
            if not spool or spool.status == SpoolStatus.archived:
                return await _json_error(404, "Spool not found or archived")
            await unassign_spool_elsewhere(session, spool_id, keep_slot_id=slot.id)
        slot.spool_id = spool_id
        await session.flush()
        printer = (await session.execute(
            _printer_query().where(Printer.id == printer_id).execution_options(populate_existing=True)
        )).scalar_one()
        return jsonify(_printer_dict(printer))


@api_bp.post("/v1/printers/<int:printer_id>/slots/<slot_key>/bambu-sync")
@api_key_required
async def bambu_sync_slot(printer_id: int, slot_key: str):
    """Sync the RFID spool a Bambu Lab AMS slot reports (tray_uuid, name, type, filament_id, color, ...)."""
    data = await request.get_json(silent=True)
    if not isinstance(data, dict):
        return await _json_error(400, "JSON body required")
    async with get_db() as session:
        slot = await session.scalar(
            select(PrinterSlot).where(PrinterSlot.printer_id == printer_id, PrinterSlot.slot_key == slot_key)
        )
        if not slot:
            return await _json_error(404, "Printer slot not found")
        settings = await get_settings(session)
        result = await sync_bambu_slot(
            session, slot, data,
            auto_create=settings.get("rfid.auto_create") == "1",
            tolerance_g=_float_setting(settings, "scale.tolerance_g"),
        )
        if result.get("spool_id"):
            spool = (await session.execute(
                _spool_query().where(Spool.id == result["spool_id"]).execution_options(populate_existing=True)
            )).scalar_one()
            result["spool"] = _spool_dict(spool)
        printer = (await session.execute(
            _printer_query().where(Printer.id == printer_id).execution_options(populate_existing=True)
        )).scalar_one()
        result["printer"] = _printer_dict(printer)
        return jsonify(result), 201 if result.get("created") else 200


_USAGE_STATUSES = ("done", "failed", "cancelled")


@api_bp.post("/v1/printers/<int:printer_id>/usage")
@api_key_required
async def report_usage(printer_id: int):
    data = await request.get_json(silent=True) or {}
    status = data.get("status", "done")
    if status not in _USAGE_STATUSES:
        return await _json_error(400, f"Invalid status. Valid values: {list(_USAGE_STATUSES)}")
    try:
        progress = float(data.get("progress_pct", 100))
    except (TypeError, ValueError):
        return await _json_error(400, "'progress_pct' must be a number")
    if not 0 <= progress <= 100:
        return await _json_error(400, "'progress_pct' must be between 0 and 100")
    usage = data.get("usage")
    if not usage or not isinstance(usage, list):
        return await _json_error(400, "'usage' must be a non-empty array")
    external_id = str(data["external_id"])[:128] if data.get("external_id") else None

    entries = []
    for i, entry in enumerate(usage):
        if not isinstance(entry, dict) or not entry.get("slot_key"):
            return await _json_error(400, f"Usage entry {i + 1}: 'slot_key' required")
        used = _parse_non_negative(entry, "used_g")
        if used is None:
            return await _json_error(400, f"Usage entry {i + 1}: 'used_g' must be a non-negative number")
        entries.append((str(entry["slot_key"]), used))

    factor = 1.0 if status == "done" else progress / 100.0

    async with get_db() as session:
        printer = (await session.execute(
            select(Printer)
            .options(
                selectinload(Printer.slots)
                .selectinload(PrinterSlot.spool)
                .selectinload(Spool.filament_product)
                .selectinload(FilamentProduct.manufacturer),
                selectinload(Printer.slots).selectinload(PrinterSlot.spool).options(*spool_price_options()),
            )
            .where(Printer.id == printer_id)
        )).scalar_one_or_none()
        if not printer:
            return await _json_error(404, "Printer not found")

        if external_id:
            existing = await session.scalar(
                select(PrintJob).options(selectinload(PrintJob.lines))
                .where(PrintJob.external_id == external_id)
            )
            if existing:
                return jsonify({"deducted": False, "duplicate": True, "job": _job_dict(existing)})

        if not printer.auto_deduct:
            return jsonify({"deducted": False, "reason": "auto_deduct is disabled for this printer"})

        slots = {sl.slot_key: sl for sl in printer.slots}
        per_spool: dict[int, list] = {}
        skipped = []
        for slot_key, used in entries:
            slot = slots.get(slot_key)
            grams = round(used * factor, 2)
            if not slot or not slot.spool:
                skipped.append({"slot_key": slot_key, "used_g": grams, "reason": "no spool assigned"})
                continue
            if grams <= 0:
                continue
            bucket = per_spool.setdefault(slot.spool.id, [slot.spool, 0.0])
            bucket[1] += grams

        if not per_spool:
            return jsonify({"deducted": False, "skipped": skipped})

        now = datetime.datetime.utcnow()
        job = await create_print_job(
            session,
            external_id=external_id,
            print_name=str(data.get("print_name") or f"{printer.name} print")[:200],
            notes=f"Reported for {printer.name} ({status}, {progress:g}% progress)",
            status=PrintJobStatus.done,
            printed_at=now,
            completed_at=now,
            created_at=now,
        )
        for spool, grams in per_spool.values():
            cost, currency = usage_cost(spool, grams)
            session.add(PrintJobLine(
                print_job_id=job.id,
                spool_id=spool.id,
                spool_code=spool.spool_code,
                product_name=spool.filament_product.display_name[:200],
                used_g=grams,
                cost=cost,
                currency=currency,
            ))
            # The print already happened physically, so deduct even if it overdraws the spool.
            apply_remaining(spool, spool.remaining_weight_g - grams, "printer-usage")
        await session.flush()

        refreshed = (await session.execute(
            select(PrintJob).options(selectinload(PrintJob.lines)).where(PrintJob.id == job.id)
        )).scalar_one()
        return jsonify({"deducted": True, "skipped": skipped, "job": _job_dict(refreshed)}), 201


# ── Purchases ────────────────────────────────────────────────────────────────

def _purchase_dict(p: Purchase) -> dict:
    return {
        "id": p.id,
        "purchase_date": p.purchase_date.isoformat(),
        "shop_name": p.shop_name,
        "order_number": p.order_number,
        "shipping_price": p.shipping_price,
        "currency": p.currency,
        "notes": p.notes,
        "lines": [
            {
                "id": ln.id,
                "product_id": ln.filament_product_id,
                "quantity": ln.quantity,
                "unit_price": ln.unit_price,
                "currency": ln.currency,
                "spool_weight_g": ln.spool_weight_g,
                "price_per_kg": round(ln.unit_price / ln.spool_weight_g * 1000, 2) if ln.spool_weight_g else None,
                "lot_number": ln.lot_number,
                "notes": ln.notes,
                "spool_ids": sorted(sp.id for sp in ln.spools),
            }
            for ln in p.lines
        ],
    }


def _purchase_query():
    return select(Purchase).options(selectinload(Purchase.lines).selectinload(PurchaseLine.spools))


@api_bp.get("/v1/purchases")
@api_key_required
async def list_purchases():
    q = _purchase_query().order_by(Purchase.purchase_date.desc(), Purchase.id.desc())
    product_id = request.args.get("product_id", type=int)
    if product_id is not None:
        q = q.where(Purchase.lines.any(PurchaseLine.filament_product_id == product_id))
    async with get_db() as session:
        rows = (await session.execute(q)).scalars().all()
    return jsonify([_purchase_dict(p) for p in rows])


def _parse_purchase_line(i: int, entry) -> tuple[dict | None, str | None]:
    prefix = f"Line {i + 1}: "
    if not isinstance(entry, dict):
        return None, prefix + "must be an object"
    try:
        product_id = int(entry["product_id"])
        quantity = int(entry.get("quantity", 1))
        unit_price = float(entry["unit_price"])
        spool_ids = [int(x) for x in entry.get("spool_ids") or []]
    except (KeyError, TypeError, ValueError):
        return None, prefix + "'product_id' and 'unit_price' required; 'quantity' and 'spool_ids' must be integers"
    if quantity <= 0 or unit_price < 0:
        return None, prefix + "'quantity' must be > 0 and 'unit_price' >= 0"
    if len(set(spool_ids)) > quantity:
        return None, prefix + f"at most {quantity} 'spool_ids' (the quantity)"
    weight = entry.get("spool_weight_g")
    if weight is not None:
        try:
            weight = int(weight)
        except (TypeError, ValueError):
            weight = 0
        if weight <= 0:
            return None, prefix + "'spool_weight_g' must be a positive integer"
    return {
        "product_id": product_id, "quantity": quantity, "unit_price": unit_price, "spool_ids": spool_ids,
        "spool_weight_g": weight, "lot_number": _clean_str(entry, "lot_number", 64),
        "notes": _clean_str(entry, "notes", 10000),
    }, None


@api_bp.post("/v1/purchases")
@api_key_required
async def create_purchase():
    """Record a purchase; spool_ids assigns existing stock spools, the rest of the quantity is created."""
    data = await request.get_json(silent=True) or {}
    shop_name = _clean_str(data, "shop_name", 128)
    if not shop_name:
        return await _json_error(400, "'shop_name' required")
    try:
        purchase_date = (
            datetime.date.fromisoformat(str(data["purchase_date"])) if data.get("purchase_date")
            else datetime.date.today()
        )
    except ValueError:
        return await _json_error(400, "'purchase_date' must be YYYY-MM-DD")
    shipping, ok = _parse_optional_non_negative(data, "shipping_price")
    if not ok:
        return await _json_error(400, "'shipping_price' must be a non-negative number")
    if not isinstance(data.get("lines"), list) or not data["lines"]:
        return await _json_error(400, "'lines' must be a non-empty array")
    lines = []
    for i, entry in enumerate(data["lines"]):
        parsed, error = _parse_purchase_line(i, entry)
        if error:
            return await _json_error(400, error)
        lines.append(parsed)
    all_ids = [sid for ln in lines for sid in set(ln["spool_ids"])]
    if len(all_ids) != len(set(all_ids)):
        return await _json_error(400, "A spool can be assigned to one line only")
    currency = (_clean_str(data, "currency", 8) or "EUR").upper()
    create_missing = data.get("create_spools", True) is not False

    async with get_db() as session:
        products = {}
        for ln in lines:
            product = products.get(ln["product_id"]) or await session.get(FilamentProduct, ln["product_id"])
            if not product:
                return await _json_error(404, f"Product {ln['product_id']} not found")
            products[product.id] = product
            ln["spools"] = await resolve_link_ids(session, product.id, ln["spool_ids"])
            if ln["spools"] is None:
                return await _json_error(
                    409, f"Spools must belong to product {product.id}, not be archived and have no purchase yet"
                )
        purchase = Purchase(
            purchase_date=purchase_date, shop_name=shop_name, order_number=_clean_str(data, "order_number", 64),
            shipping_price=shipping, currency=currency, notes=_clean_str(data, "notes", 10000),
        )
        session.add(purchase)
        await session.flush()
        for ln in lines:
            line = PurchaseLine(
                purchase_id=purchase.id, filament_product_id=ln["product_id"], quantity=ln["quantity"],
                unit_price=ln["unit_price"], currency=currency,
                spool_weight_g=ln["spool_weight_g"] or products[ln["product_id"]].nominal_weight_g or 1000,
                lot_number=ln["lot_number"], notes=ln["notes"],
            )
            session.add(line)
            await session.flush()
            for spool in ln["spools"]:
                spool.purchase_line_id = line.id
            if create_missing:
                await create_line_spools(session, line, ln["quantity"] - len(ln["spools"]))
        await session.flush()
        purchase = (await session.execute(
            _purchase_query().where(Purchase.id == purchase.id).execution_options(populate_existing=True)
        )).scalar_one()
        return jsonify(_purchase_dict(purchase)), 201


# ── Settings / Home Assistant ────────────────────────────────────────────────

_API_SETTINGS = {
    "stock_min_weight_g": "stock.min_weight_g",
    "scale_tolerance_g": "scale.tolerance_g",
}
_API_BOOL_SETTINGS = {
    "rfid_auto_create": "rfid.auto_create",
}


def _settings_dict(settings: dict) -> dict:
    result: dict = {name: _float_setting(settings, key) for name, key in _API_SETTINGS.items()}
    result.update({name: settings.get(key) == "1" for name, key in _API_BOOL_SETTINGS.items()})
    return result


@api_bp.get("/v1/settings")
@api_key_required
async def get_api_settings():
    async with get_db() as session:
        settings = await get_settings(session)
    return jsonify(_settings_dict(settings))


@api_bp.patch("/v1/settings")
@api_key_required
async def patch_api_settings():
    data = await request.get_json(silent=True) or {}
    updates = {}
    for name, key in _API_SETTINGS.items():
        if name not in data:
            continue
        value = _parse_non_negative(data, name)
        if value is None:
            return await _json_error(400, f"'{name}' must be a non-negative number")
        updates[key] = f"{value:g}"
    for name, key in _API_BOOL_SETTINGS.items():
        if name not in data:
            continue
        if not isinstance(data[name], bool):
            return await _json_error(400, f"'{name}' must be a boolean")
        updates[key] = "1" if data[name] else "0"
    if not updates:
        return await _json_error(400, f"Body must include one of: {[*_API_SETTINGS, *_API_BOOL_SETTINGS]}")
    async with get_db() as session:
        await set_settings(session, updates)
        await session.flush()
        settings = await get_settings(session)
    return jsonify(_settings_dict(settings))


@api_bp.get("/v1/ha/state")
@api_key_required
async def ha_state():
    """Aggregated snapshot for the Home Assistant integration's coordinator."""
    async with get_db() as session:
        spools = (await session.execute(
            _spool_query().where(Spool.status != SpoolStatus.archived).order_by(Spool.id)
        )).scalars().all()
        printers = (await session.execute(_printer_query().order_by(Printer.name))).scalars().all()
        settings = await get_settings(session)

    min_weight = _float_setting(settings, "stock.min_weight_g")
    totals: dict[str, float] = {}
    for s in spools:
        material = s.filament_product.material
        totals[material] = round(totals.get(material, 0.0) + s.remaining_weight_g, 1)
    below_min = [s.id for s in spools if min_weight > 0 and s.remaining_weight_g < min_weight]
    values: dict[str, float] = {}

    spool_items = []
    for s in spools:
        item = _spool_dict(s)
        item["label"] = f"{s.spool_code} – {s.filament_product.display_name}"
        item["below_min"] = s.id in below_min
        if item["remaining_value"] is not None:
            values[item["currency"]] = round(values.get(item["currency"], 0.0) + item["remaining_value"], 2)
        spool_items.append(item)

    return jsonify({
        "spools": spool_items,
        "printers": [_printer_dict(p) for p in printers],
        "stats": {
            "spools_below_min": len(below_min),
            "spools_below_min_ids": below_min,
            "total_by_material_g": totals,
            "active_spools": len(spools),
            "stock_value_by_currency": values,
        },
        "settings": _settings_dict(settings),
    })


_MAX_PER_PAGE = 100
_DEFAULT_PER_PAGE = 20


@api_bp.get("/v1/prints")
@api_key_required
async def list_prints():
    try:
        page = max(1, int(request.args.get("page", 1)))
        per_page = min(_MAX_PER_PAGE, max(1, int(request.args.get("per_page", _DEFAULT_PER_PAGE))))
    except (ValueError, TypeError):
        page, per_page = 1, _DEFAULT_PER_PAGE

    async with get_db() as session:
        total = await session.scalar(select(func.count(PrintJob.id)))
        jobs = (await session.execute(
            select(PrintJob)
            .options(selectinload(PrintJob.lines))
            .order_by(PrintJob.printed_at.desc())
            .limit(per_page)
            .offset((page - 1) * per_page)
        )).scalars().all()

    return jsonify({
        "page": page,
        "per_page": per_page,
        "total": total,
        "total_pages": max(1, -(-total // per_page)),
        "results": [_job_dict(j) for j in jobs],
    })


@api_bp.post("/v1/prints")
@api_key_required
async def create_print():
    data = await request.get_json(silent=True) or {}
    lines_input = data.get("lines", [])
    if not lines_input or not isinstance(lines_input, list):
        return await _json_error(400, "'lines' must be a non-empty array")

    async with get_db() as session:
        spools_q = (await session.execute(
            _spool_query().where(Spool.status.notin_([SpoolStatus.archived, SpoolStatus.empty]))
        )).scalars().all()
        spool_map = {s.id: s for s in spools_q}

        lines_data = []
        errors = []
        for i, entry in enumerate(lines_input):
            try:
                sid = int(entry["spool_id"])
                used_g = float(entry["used_g"])
                if used_g <= 0:
                    raise ValueError
            except (KeyError, TypeError, ValueError):
                errors.append(f"Line {i + 1}: 'spool_id' (int) and 'used_g' (> 0) required")
                continue
            spool = spool_map.get(sid)
            if not spool:
                errors.append(f"Line {i + 1}: spool {sid} not found or not active")
                continue
            if used_g > spool.remaining_weight_g:
                errors.append(
                    f"Line {i + 1}: {used_g} g exceeds remaining {spool.remaining_weight_g} g on {spool.spool_code}"
                )
                continue
            lines_data.append((spool, used_g))

        if errors:
            return await _json_error(422, "; ".join(errors))

        now = datetime.datetime.utcnow()
        job = await create_print_job(
            session,
            print_name=data.get("print_name") or None,
            notes=data.get("notes") or None,
            status=PrintJobStatus.planned,
            printed_at=now,
            created_at=now,
        )

        for spool, used_g in lines_data:
            product = spool.filament_product
            cost, currency = usage_cost(spool, used_g)
            line = PrintJobLine(
                print_job_id=job.id,
                spool_id=spool.id,
                spool_code=spool.spool_code,
                product_name=f"{product.manufacturer.name} {product.name} – {product.color_name}",
                used_g=used_g,
                cost=cost,
                currency=currency,
            )
            session.add(line)

        await session.flush()

        refreshed = (await session.execute(
            select(PrintJob)
            .options(selectinload(PrintJob.lines))
            .where(PrintJob.id == job.id)
        )).scalar_one()
        result = _job_dict(refreshed)

    return jsonify(result), 201


@api_bp.patch("/v1/prints/<int:job_id>/status")
@api_key_required
async def update_print_status(job_id: int):
    data = await request.get_json(silent=True) or {}
    status_raw = data.get("status", "")
    try:
        new_status = PrintJobStatus(status_raw)
    except ValueError:
        valid = [s.value for s in PrintJobStatus]
        return await _json_error(400, f"Invalid status. Valid values: {valid}")

    async with get_db() as session:
        job = (await session.execute(
            select(PrintJob)
            .options(selectinload(PrintJob.lines).selectinload(PrintJobLine.spool))
            .where(PrintJob.id == job_id)
        )).scalar_one_or_none()
        if not job:
            return await _json_error(404, "Print job not found")

        old_status = job.status
        if old_status != PrintJobStatus.done and new_status == PrintJobStatus.done:
            insufficient = find_insufficient_lines(job)
            if insufficient:
                return await _json_error(
                    422, f"Not enough remaining filament on spool(s): {', '.join(insufficient)}"
                )
            deduct_filament(job)
            job.completed_at = datetime.datetime.utcnow()
        elif old_status == PrintJobStatus.done and new_status != PrintJobStatus.done:
            restore_filament(job)
            job.completed_at = None

        job.status = new_status
        await session.flush()
        result = _job_dict(job)

    return jsonify(result)


def _job_dict(j: PrintJob) -> dict:
    return {
        "id": j.id,
        "job_code": j.job_code,
        "print_name": j.print_name,
        "notes": j.notes,
        "status": j.status.value,
        "printed_at": j.printed_at.isoformat() if j.printed_at else None,
        "completed_at": j.completed_at.isoformat() if j.completed_at else None,
        "total_used_g": j.total_used_g,
        "total_cost": j.total_cost,
        "currency": j.cost_currency,
        "lines": [
            {
                "id": ln.id,
                "spool_id": ln.spool_id,
                "spool_code": ln.spool_code,
                "product_name": ln.product_name,
                "used_g": ln.used_g,
                "cost": ln.cost,
                "currency": ln.currency,
            }
            for ln in j.lines
        ],
    }


_SPEC_PATH = Path(__file__).parent.parent / "openapi.yaml"
_openapi_cache: dict | None = None


def _load_spec() -> dict | None:
    global _openapi_cache
    if _openapi_cache is None:
        with open(_SPEC_PATH, encoding="utf-8") as f:
            _openapi_cache = yaml.safe_load(f)
    return _openapi_cache


@api_bp.get("/openapi.json")
async def openapi_spec():
    return jsonify(_load_spec())


@api_bp.get("/docs")
async def swagger_ui():
    html = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>SpoolBeacon API Docs</title>
  <link rel="stylesheet" href="https://unpkg.com/swagger-ui-dist@5/swagger-ui.css">
</head>
<body>
<div id="swagger-ui"></div>
<script src="https://unpkg.com/swagger-ui-dist@5/swagger-ui-bundle.js"></script>
<script>
  SwaggerUIBundle({
    url: "/api/openapi.json",
    dom_id: "#swagger-ui",
    presets: [SwaggerUIBundle.presets.apis, SwaggerUIBundle.SwaggerUIStandalonePreset],
    layout: "BaseLayout",
    deepLinking: true,
    persistAuthorization: true,
  });
</script>
</body>
</html>"""
    return Response(html, content_type="text/html")
