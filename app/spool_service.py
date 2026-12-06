import datetime

from app.models.spool import Spool, SpoolStatus

LOW_FILL_PERCENT = 20.0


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
