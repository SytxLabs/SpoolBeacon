import datetime

from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError

from app.code_template import generate_code, SPOOL_DEFAULT_TEMPLATE
from app.models.printer import PrinterSlot
from app.models.spool import Spool, SpoolStatus, StorageStatus
from app.settings_service import get_all as get_settings

LOW_FILL_PERCENT = 20.0
_MAX_CODE_ATTEMPTS = 5


async def create_spool(
    session, product_id: int, initial_weight_g: float, remaining_weight_g: float, source: str, **fields
) -> Spool:
    """Create and flush a spool outside the purchase flow (API, RFID sync).

    Uses the configured spool code template (line_id = 0) and retries in a SAVEPOINT
    on a code collision so the enclosing transaction survives.
    """
    settings = await get_settings(session)
    template = settings.get("spool.code_template", SPOOL_DEFAULT_TEMPLATE)
    now = datetime.datetime.utcnow()
    for attempt in range(_MAX_CODE_ATTEMPTS):
        count = await session.scalar(
            select(func.count(Spool.id)).where(Spool.filament_product_id == product_id)
        ) or 0
        spool = Spool(
            filament_product_id=product_id,
            spool_code=generate_code(template, product_id=product_id, line_id=0, seq=count + 1 + attempt, now=now),
            status=SpoolStatus.new,
            initial_weight_g=initial_weight_g,
            remaining_weight_g=initial_weight_g,
            storage_status=fields.pop("storage_status", StorageStatus.unknown),
            **fields,
        )
        session.add(spool)
        try:
            async with session.begin_nested():
                await session.flush()
        except IntegrityError:
            session.expunge(spool)
            continue
        if remaining_weight_g != initial_weight_g:
            apply_remaining(spool, remaining_weight_g, source)
        else:
            spool.last_weight_update_at = now
            spool.last_weight_update_source = source
        await session.flush()
        return spool
    raise RuntimeError("Could not generate a unique spool code")


def apply_remaining(spool: Spool, new_remaining_g: float, source: str) -> None:
    """Set a spool's net remaining weight and derive its status.

    Single source of truth for weight updates (API, scale, print log, HA
    usage reports): clamps to 0..initial_weight_g and keeps status in sync.
    """
    clamped = max(0.0, float(new_remaining_g))
    if spool.initial_weight_g:
        clamped = min(clamped, spool.initial_weight_g)
    spool.remaining_weight_g = clamped
    spool.last_weight_update_at = datetime.datetime.utcnow()
    spool.last_weight_update_source = source

    if spool.status == SpoolStatus.archived:
        return
    if clamped <= 0:
        spool.status = SpoolStatus.empty
    elif spool.fill_percent < LOW_FILL_PERCENT:
        spool.status = SpoolStatus.almost_empty
    elif spool.status in (SpoolStatus.new, SpoolStatus.empty, SpoolStatus.almost_empty):
        spool.status = SpoolStatus.opened


def effective_empty_weight(spool: Spool) -> float | None:
    """Empty-spool (tare) weight: spool override, then product, then manufacturer.

    Callers must have filament_product and its manufacturer loaded.
    """
    if spool.empty_weight_g is not None:
        return spool.empty_weight_g
    product = spool.filament_product
    if product is None:
        return None
    if product.empty_spool_weight_g is not None:
        return product.empty_spool_weight_g
    manufacturer = product.manufacturer
    if manufacturer is not None and manufacturer.empty_spool_weight_g is not None:
        return manufacturer.empty_spool_weight_g
    return None


def parse_optional_weight(raw: str | None) -> tuple[float | None, bool]:
    """Parse an optional non-negative gram value from a form field. Returns (value, ok)."""
    raw = (raw or "").strip().replace(",", ".")
    if not raw:
        return None, True
    try:
        value = float(raw)
    except ValueError:
        return None, False
    return (value, True) if value >= 0 else (None, False)


def net_from_gross(spool: Spool, gross_g: float) -> float | None:
    """Net filament weight for a gross scale reading, or None if no tare is known."""
    tare = effective_empty_weight(spool)
    if tare is None:
        return None
    return float(gross_g) - tare


async def unassign_spool_elsewhere(session, spool_id: int, keep_slot_id: int | None) -> None:
    """A physical spool can only sit in one slot; clear it from every other slot."""
    others = (await session.execute(
        select(PrinterSlot).where(PrinterSlot.spool_id == spool_id)
    )).scalars().all()
    for other in others:
        if other.id != keep_slot_id:
            other.spool_id = None
