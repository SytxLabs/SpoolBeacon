"""Physical inventory counts (stocktakes).

Starting a stocktake copies every spool in stock into a list. Counting a spool sets its
weight right away (like weighing it), so prints between start and count are respected.
Completing the stocktake freezes prices for the report and can archive missing spools.
"""
import datetime

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.models.filament import FilamentProduct
from app.models.spool import Spool, SpoolStatus
from app.models.stocktake import Stocktake, StocktakeItem, StocktakeResult, StocktakeStatus
from app.pricing import spool_price
from app.rfid_service import normalize_rfid, rfid_match
from app.spool_service import apply_remaining, net_from_gross

WEIGHT_SOURCE = "stocktake"

# Spools in these states are not stock and are left out of a new stocktake.
_NOT_IN_STOCK = (SpoolStatus.archived, SpoolStatus.empty)


def spool_options(rel=None) -> tuple:
    """Loader options for spools in a stocktake: product, manufacturer (tare) and prices."""
    def chain(*attrs):
        path = [rel, *attrs] if rel is not None else list(attrs)
        opt = selectinload(path[0])
        for attr in path[1:]:
            opt = opt.selectinload(attr)
        return opt

    return (
        chain(Spool.purchase_line),
        chain(Spool.filament_product, FilamentProduct.manufacturer),
        chain(Spool.filament_product, FilamentProduct.purchase_lines),
    )


def item_options() -> tuple:
    return spool_options(StocktakeItem.spool)


def _copy_spool(item: StocktakeItem, spool: Spool) -> None:
    product = spool.filament_product
    item.spool_code = spool.spool_code
    item.product_name = product.display_name[:300] if product else None
    item.material = product.material if product else None
    item.storage_location = spool.storage_location


def new_item(spool: Spool, found_extra: bool = False) -> StocktakeItem:
    item = StocktakeItem(
        spool_id=spool.id, expected_g=spool.remaining_weight_g,
        result=StocktakeResult.pending, found_extra=found_extra,
    )
    _copy_spool(item, spool)
    return item


async def open_stocktake_id(session) -> int | None:
    return await session.scalar(
        select(Stocktake.id).where(Stocktake.status == StocktakeStatus.open).limit(1)
    )


async def start_stocktake(session, name: str, notes: str | None) -> Stocktake:
    spools = (await session.execute(
        select(Spool)
        .options(*spool_options())
        .where(Spool.status.notin_(_NOT_IN_STOCK))
        .order_by(Spool.storage_location, Spool.spool_code)
    )).scalars().all()
    stocktake = Stocktake(name=name, notes=notes, status=StocktakeStatus.open,
                          created_at=datetime.datetime.utcnow())
    stocktake.items = [new_item(spool) for spool in spools]
    session.add(stocktake)
    await session.flush()
    return stocktake


async def untracked_spools(session, stocktake_id: int) -> list[Spool]:
    """Spools in stock that are not on the list, e.g. created after the stocktake started."""
    listed = select(StocktakeItem.spool_id).where(
        StocktakeItem.stocktake_id == stocktake_id, StocktakeItem.spool_id.is_not(None)
    )
    return list((await session.execute(
        select(Spool)
        .options(*spool_options())
        .where(Spool.status.notin_(_NOT_IN_STOCK), Spool.id.notin_(listed))
        .order_by(Spool.storage_location, Spool.spool_code)
    )).scalars().all())


async def find_spool(session, query: str) -> Spool | None:
    """Spool by code (exact) or RFID tag, as typed or scanned."""
    query = query.strip()
    if not query:
        return None
    spool = (await session.execute(
        select(Spool).options(*spool_options()).where(Spool.spool_code == query)
    )).scalar_one_or_none()
    if spool is None and (uid := normalize_rfid(query)):
        spool = (await session.execute(
            select(Spool).options(*spool_options()).where(rfid_match(uid)).limit(1)
        )).scalar_one_or_none()
    return spool


def weight_from_input(spool: Spool, raw: str, mode: str) -> tuple[float | None, str | None]:
    """Net weight from a form value. Empty input confirms the book weight.

    Returns (net_g, error_key); error_key is a translation key.
    """
    raw = (raw or "").strip().replace(",", ".")
    if not raw:
        return spool.remaining_weight_g, None
    try:
        value = float(raw)
    except ValueError:
        return None, "stocktake.flash.weight_invalid"
    if value < 0:
        return None, "stocktake.flash.weight_invalid"
    if mode != "gross":
        return value, None
    net = net_from_gross(spool, value)
    if net is None:
        return None, "stocktake.flash.no_tare"
    if net < 0:
        return None, "stocktake.flash.below_tare"
    return net, None


def count_item(item: StocktakeItem, spool: Spool, net_g: float) -> None:
    """Record the counted weight and apply it to the spool."""
    if item.result == StocktakeResult.pending:
        # Book weight at the moment of counting, so prints since the start do not show as a loss.
        item.expected_g = spool.remaining_weight_g
    _copy_spool(item, spool)
    if spool.status == SpoolStatus.archived:
        # Found physically: back in stock.
        spool.status = SpoolStatus.opened
    apply_remaining(spool, net_g, WEIGHT_SOURCE)
    item.counted_g = spool.remaining_weight_g
    item.result = StocktakeResult.counted
    item.counted_at = datetime.datetime.utcnow()


def mark_missing(item: StocktakeItem, spool: Spool | None) -> None:
    if spool is not None:
        if item.result == StocktakeResult.counted:
            apply_remaining(spool, item.expected_g, WEIGHT_SOURCE)
        item.expected_g = spool.remaining_weight_g
    item.counted_g = None
    item.result = StocktakeResult.missing
    item.counted_at = datetime.datetime.utcnow()


def reset_item(item: StocktakeItem, spool: Spool | None) -> None:
    """Back to not counted; a counted weight is rolled back to the book weight."""
    if spool is not None and item.result == StocktakeResult.counted:
        apply_remaining(spool, item.expected_g, WEIGHT_SOURCE)
    item.counted_g = None
    item.counted_at = None
    item.result = StocktakeResult.pending


def complete_stocktake(stocktake: Stocktake, archive_missing: bool) -> None:
    """Freeze prices and book weights; optionally archive spools that were not found.

    Items must be loaded with item_options().
    """
    for item in stocktake.items:
        spool = item.spool
        if spool is None:
            continue
        if item.result == StocktakeResult.pending:
            item.expected_g = spool.remaining_weight_g
        price = spool_price(spool)
        item.price_per_kg, item.currency = price["price_per_kg"], price["currency"]
        if archive_missing and item.result == StocktakeResult.missing:
            spool.status = SpoolStatus.archived
    stocktake.status = StocktakeStatus.completed
    stocktake.completed_at = datetime.datetime.utcnow()


def live_item_price(item: StocktakeItem) -> tuple[float | None, str | None]:
    """Frozen price of a completed stocktake, otherwise the spool's current price."""
    if not item.stocktake.is_open or item.spool is None:
        return item.price_per_kg, item.currency
    price = spool_price(item.spool)
    return price["price_per_kg"], price["currency"]


def summarize(stocktake: Stocktake) -> dict:
    """Counts, weights and values (per currency and per material) for the overview and the report."""
    counts = {r.value: 0 for r in StocktakeResult}
    totals = {"expected_g": 0.0, "actual_g": 0.0, "extra": 0}
    values: dict[str, float] = {}
    materials: dict[str, dict] = {}
    for item in stocktake.items:
        counts[item.result.value] += 1
        totals["extra"] += 1 if item.found_extra else 0
        expected = item.spool.remaining_weight_g if (
            stocktake.is_open and item.result == StocktakeResult.pending and item.spool is not None
        ) else item.expected_g
        actual = expected if item.result == StocktakeResult.pending else item.actual_g
        totals["expected_g"] += expected
        totals["actual_g"] += actual
        per_kg, currency = live_item_price(item)
        mat = materials.setdefault(item.material or "?", {"spools": 0, "actual_g": 0.0, "values": {}})
        mat["spools"] += 0 if item.result == StocktakeResult.missing else 1
        mat["actual_g"] += actual
        if per_kg is not None:
            value = actual * per_kg / 1000
            values[currency] = values.get(currency, 0.0) + value
            mat["values"][currency] = mat["values"].get(currency, 0.0) + value
    return {
        "counts": counts,
        "total": len(stocktake.items),
        "done": counts["counted"] + counts["missing"],
        "expected_g": round(totals["expected_g"], 1),
        "actual_g": round(totals["actual_g"], 1),
        "difference_g": round(totals["actual_g"] - totals["expected_g"], 1),
        "extra": totals["extra"],
        "values": {cur: round(v, 2) for cur, v in sorted(values.items())},
        "materials": {
            name: {**m, "actual_g": round(m["actual_g"], 1),
                   "values": {cur: round(v, 2) for cur, v in sorted(m["values"].items())}}
            for name, m in sorted(materials.items())
        },
    }
