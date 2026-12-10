"""Sync RFID-tagged spools reported by a printer slot (currently Bambu Lab AMS data)."""
import re

from sqlalchemy import select, func, or_

from app.models.filament import FilamentProduct, Manufacturer
from app.models.printer import PrinterSlot
from app.models.spool import Spool, SpoolStatus
from app.spool_service import create_spool, unassign_spool_elsewhere

BAMBU_MANUFACTURER = "Bambu Lab"
_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6})([0-9a-fA-F]{2})?$")


_UID_SEPARATORS = re.compile(r"[\s:\-]")


def normalize_rfid(uid) -> str | None:
    """Uppercase id without separators, or None for spools without RFID (empty or all zeros)."""
    uid = _UID_SEPARATORS.sub("", str(uid or "")).upper()
    if not uid or set(uid) <= {"0"}:
        return None
    return uid[:64]


def rfid_match(uid: str):
    """WHERE clause matching a spool by its primary or secondary tag."""
    return or_(Spool.rfid_uid == uid, Spool.secondary_rfid_uid == uid)


async def rfid_owner(session, uid: str | None, exclude_spool_id: int | None = None) -> int | None:
    """Id of another spool already carrying this tag (in either field)."""
    if not uid:
        return None
    q = select(Spool.id).where(rfid_match(uid))
    if exclude_spool_id is not None:
        q = q.where(Spool.id != exclude_spool_id)
    return await session.scalar(q.limit(1))


def parse_color(color) -> str | None:
    """'#000000FF' / '000000' / '#000000' -> '#000000'."""
    match = _HEX_RE.match(str(color or "").strip())
    return f"#{match.group(1).upper()}" if match else None


# Basic English color names for products created from RFID data (tags carry only a hex color).
_COLOR_NAMES = {
    "Black": (0, 0, 0), "White": (255, 255, 255), "Gray": (128, 128, 128), "Silver": (192, 192, 192),
    "Red": (200, 30, 40), "Orange": (255, 130, 0), "Yellow": (250, 210, 0), "Green": (0, 160, 70),
    "Blue": (0, 90, 200), "Cyan": (0, 180, 220), "Purple": (130, 50, 170), "Pink": (240, 120, 180),
    "Brown": (120, 70, 30), "Beige": (225, 200, 160),
}


def color_name(color_hex: str | None) -> str:
    if not color_hex:
        return "Unknown"
    rgb = tuple(int(color_hex[i:i + 2], 16) for i in (1, 3, 5))
    return min(_COLOR_NAMES, key=lambda n: sum((a - b) ** 2 for a, b in zip(rgb, _COLOR_NAMES[n])))


def estimate_remaining(tray_weight, remain) -> float | None:
    """Printer estimate in grams, or None when unknown (Bambu reports remain = -1)."""
    try:
        weight, percent = float(tray_weight), float(remain)
    except (TypeError, ValueError):
        return None
    if weight <= 0 or percent < 0:
        return None
    return round(weight * min(percent, 100.0) / 100.0, 1)


async def _bambu_manufacturer(session) -> Manufacturer:
    manufacturer = await session.scalar(
        select(Manufacturer).where(func.lower(Manufacturer.name) == BAMBU_MANUFACTURER.lower())
    )
    if not manufacturer:
        manufacturer = Manufacturer(name=BAMBU_MANUFACTURER, website="https://bambulab.com")
        session.add(manufacturer)
        await session.flush()
    return manufacturer


async def _find_or_create_product(session, data: dict) -> tuple[FilamentProduct, bool]:
    manufacturer = await _bambu_manufacturer(session)
    color_hex = parse_color(data.get("color"))
    material = str(data.get("type") or "").strip()[:64] or "PLA"
    # "Bambu PLA Basic" -> "PLA Basic"
    name = re.sub(r"^bambu\s+", "", str(data.get("name") or "").strip(), flags=re.IGNORECASE)[:128] or material
    code = str(data.get("filament_id") or "").strip()[:32] or None

    q = select(FilamentProduct).where(FilamentProduct.manufacturer_id == manufacturer.id)
    q = q.where(func.upper(FilamentProduct.color_hex) == color_hex) if color_hex else q.where(
        FilamentProduct.color_hex.is_(None)
    )
    candidates = (await session.execute(q.order_by(FilamentProduct.id))).scalars().all()
    for product in candidates:
        if code and product.filament_code == code:
            return product, False
    for product in candidates:
        if product.name.lower() == name.lower() and product.material.lower() == material.lower():
            if code and not product.filament_code:
                product.filament_code = code
            return product, False

    try:
        diameter = float(data.get("filament_diameter") or 1.75)
    except (TypeError, ValueError):
        diameter = 1.75
    try:
        nominal = int(float(data.get("tray_weight") or 1000))
    except (TypeError, ValueError):
        nominal = 1000
    product = FilamentProduct(
        manufacturer_id=manufacturer.id,
        name=name,
        material=material,
        color_name=color_name(color_hex),
        color_hex=color_hex,
        diameter_mm=diameter,
        nominal_weight_g=nominal if nominal > 0 else 1000,
        filament_code=code,
    )
    session.add(product)
    await session.flush()
    return product, True


async def sync_bambu_slot(session, slot: PrinterSlot, data: dict, auto_create: bool, tolerance_g: float) -> dict:
    """Assign (or create and assign) the RFID spool a printer slot reports.

    - no RFID (empty / zero tray_uuid): ignored, slot unchanged (third-party spool, assign by hand)
    - known tray_uuid: assigned to the slot; stored weight is kept (scale and deductions are more
      accurate), a hint is returned when the printer estimate differs by more than the tolerance
    - unknown tray_uuid: created under "Bambu Lab" when auto_create is on, else slot unchanged
    """
    uid = normalize_rfid(data.get("tray_uuid"))
    if uid is None:
        return {"action": "ignored", "reason": "no RFID spool id (third-party spool)", "created": False}

    estimate = estimate_remaining(data.get("tray_weight"), data.get("remain"))
    spool = await session.scalar(select(Spool).where(rfid_match(uid)))
    result: dict = {"created": False, "product_created": False}

    if spool is None:
        if not auto_create:
            return {"action": "not_found", "reason": "automatic creation of RFID spools is off",
                    "created": False, "rfid_uid": uid}
        product, product_created = await _find_or_create_product(session, data)
        initial = float(product.nominal_weight_g or 1000)
        spool = await create_spool(
            session, product.id, initial, estimate if estimate is not None else initial,
            "rfid", rfid_uid=uid,
        )
        result.update(action="created", created=True, product_created=product_created)
    else:
        result["action"] = "assigned"
        if spool.status == SpoolStatus.archived:
            result["warning"] = "spool is archived"
        if estimate is not None and abs(estimate - spool.remaining_weight_g) > tolerance_g:
            result["remaining_hint"] = {
                "printer_estimate_g": estimate,
                "stored_g": spool.remaining_weight_g,
                "difference_g": round(estimate - spool.remaining_weight_g, 1),
            }

    await unassign_spool_elsewhere(session, spool.id, keep_slot_id=slot.id)
    slot.spool_id = spool.id
    await session.flush()
    result["spool_id"] = spool.id
    return result
