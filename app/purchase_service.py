import datetime

from sqlalchemy import select, func

from app.code_template import generate_code, SPOOL_DEFAULT_TEMPLATE
from app.models.purchase import PurchaseLine
from app.models.spool import Spool, SpoolStatus, StorageStatus
from app.settings_service import get_all as get_settings


async def stock_spools(session, product_id: int, line_id: int | None = None) -> list[Spool]:
    """Spools of a product that a purchase line can take over: not archived and without a purchase
    (plus the spools already on line_id, so an edit form can show them)."""
    cond = Spool.purchase_line_id.is_(None)
    if line_id is not None:
        cond = cond | (Spool.purchase_line_id == line_id)
    return list((await session.execute(
        select(Spool)
        .where(Spool.filament_product_id == product_id, Spool.status != SpoolStatus.archived, cond)
        .order_by(Spool.created_at, Spool.id)
    )).scalars().all())


async def resolve_link_ids(session, product_id: int, spool_ids, line_id: int | None = None) -> list[Spool] | None:
    """Spools for the given ids, or None if any id is not a linkable spool of the product."""
    ids = {int(i) for i in spool_ids}
    if not ids:
        return []
    candidates = {s.id: s for s in await stock_spools(session, product_id, line_id)}
    if not ids <= candidates.keys():
        return None
    return [candidates[i] for i in sorted(ids)]


async def create_line_spools(session, line: PurchaseLine, count: int) -> list[Spool]:
    """Create count new spools for a purchase line, numbered after the product's existing spools."""
    if count <= 0:
        return []
    settings = await get_settings(session)
    template = settings.get("spool.code_template", SPOOL_DEFAULT_TEMPLATE)
    now = datetime.datetime.utcnow()
    existing = await session.scalar(
        select(func.count(Spool.id)).where(Spool.filament_product_id == line.filament_product_id)
    ) or 0
    created = []
    for i in range(count):
        spool = Spool(
            filament_product_id=line.filament_product_id,
            purchase_line_id=line.id,
            spool_code=generate_code(
                template, product_id=line.filament_product_id, line_id=line.id, seq=existing + i + 1, now=now,
            ),
            status=SpoolStatus.new,
            initial_weight_g=float(line.spool_weight_g),
            remaining_weight_g=float(line.spool_weight_g),
            storage_status=StorageStatus.unknown,
        )
        session.add(spool)
        created.append(spool)
    await session.flush()
    return created


async def line_spool_count(session, line_id: int) -> int:
    return await session.scalar(select(func.count(Spool.id)).where(Spool.purchase_line_id == line_id)) or 0
