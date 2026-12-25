import datetime
from functools import wraps

from quart import Blueprint, render_template, request, redirect, url_for, abort, flash
from quart_auth import login_required, current_user
from sqlalchemy import delete as sql_delete, select, func
from sqlalchemy.orm import selectinload

from app.database import get_db
from app.i18n import t
from app.models.spool import Spool, SpoolStatus
from app.models.stocktake import Stocktake, StocktakeItem, StocktakeResult
from app.models.user import User, UserRole
from app.stocktake_service import (
    complete_stocktake, count_item, find_spool, item_options, live_item_price, mark_missing, new_item,
    open_stocktake_id, reset_item, start_stocktake, summarize, untracked_spools, weight_from_input,
)

stocktake_bp = Blueprint("stocktake", __name__, url_prefix="/stocktake")

_FILTERS = ("all", "pending", "counted", "missing", "differences")
_NO_LOCATION = "__none__"


def write_required(f):
    """Blocks viewer-role users from state-changing routes. Stack after @login_required."""
    @wraps(f)
    async def wrapper(*args, **kwargs):
        async with get_db() as session:
            user = await session.get(User, int(current_user.auth_id))
        if not user or user.role == UserRole.viewer:
            abort(403)
        return await f(*args, **kwargs)
    return wrapper


async def _load(session, stocktake_id: int) -> Stocktake:
    stocktake = (await session.execute(
        select(Stocktake)
        .options(selectinload(Stocktake.items).options(*item_options()))
        .where(Stocktake.id == stocktake_id)
    )).scalar_one_or_none()
    if not stocktake:
        abort(404)
    return stocktake


async def _load_open_item(session, stocktake_id: int, item_id: int) -> StocktakeItem:
    item = (await session.execute(
        select(StocktakeItem)
        .options(selectinload(StocktakeItem.stocktake), *item_options())
        .where(StocktakeItem.id == item_id, StocktakeItem.stocktake_id == stocktake_id)
    )).scalar_one_or_none()
    if not item:
        abort(404)
    if not item.stocktake.is_open:
        abort(409)
    return item


def _back(stocktake_id: int, item_id: int | None = None):
    url = url_for("stocktake.detail", stocktake_id=stocktake_id,
                  filter=request.args.get("filter") or None, location=request.args.get("location") or None)
    return redirect(f"{url}#item-{item_id}" if item_id else url)


def _location_arg() -> str | None:
    """None shows all locations; "__none__" selects spools without a location."""
    raw = request.args.get("location") or None
    return "" if raw == _NO_LOCATION else raw


def _matches(item: StocktakeItem, flt: str, location: str | None) -> bool:
    if location is not None and (item.storage_location or "") != location:
        return False
    if flt == "differences":
        return item.result == StocktakeResult.missing or bool(item.difference_g) or item.found_extra
    return flt in ("all", item.result.value)


def _sort_key(item: StocktakeItem):
    return (item.storage_location or "~", item.spool_code)


@stocktake_bp.get("/")
@login_required
async def index():
    async with get_db() as session:
        rows = (await session.execute(
            select(Stocktake, func.count(StocktakeItem.id))
            .outerjoin(StocktakeItem)
            .group_by(Stocktake.id)
            .order_by(Stocktake.created_at.desc())
        )).all()
        in_stock = await session.scalar(select(func.count(Spool.id)).where(
            Spool.status.notin_((SpoolStatus.archived, SpoolStatus.empty))
        ))
    has_open = any(st.is_open for st, _ in rows)
    return await render_template(
        "stocktake/index.html", stocktakes=rows, has_open=has_open, in_stock=in_stock,
        default_name=t("stocktake.index.default_name", year=datetime.date.today().year),
    )


@stocktake_bp.post("/new")
@login_required
@write_required
async def new():
    form = await request.form
    name = form.get("name", "").strip()
    if not name or len(name) > 100:
        await flash(t("stocktake.flash.name_required"), "error")
        return redirect(url_for("stocktake.index"))
    async with get_db() as session:
        if (open_id := await open_stocktake_id(session)) is not None:
            await flash(t("stocktake.flash.already_open"), "error")
            return redirect(url_for("stocktake.detail", stocktake_id=open_id))
        stocktake = await start_stocktake(session, name, form.get("notes", "").strip() or None)
        stocktake_id, spool_count = stocktake.id, len(stocktake.items)
    await flash(t("stocktake.flash.started", count=spool_count), "success")
    return redirect(url_for("stocktake.detail", stocktake_id=stocktake_id))


@stocktake_bp.get("/<int:stocktake_id>")
@login_required
async def detail(stocktake_id: int):
    flt = request.args.get("filter", "all")
    flt = flt if flt in _FILTERS else "all"
    location = _location_arg()
    async with get_db() as session:
        stocktake = await _load(session, stocktake_id)
        summary = summarize(stocktake)
        items = sorted((i for i in stocktake.items if _matches(i, flt, location)), key=_sort_key)
        prices = {item.id: live_item_price(item) for item in items}
        untracked = await untracked_spools(session, stocktake_id) if stocktake.is_open else []
    locations = sorted({i.storage_location or "" for i in stocktake.items})
    return await render_template(
        "stocktake/detail.html", stocktake=stocktake, summary=summary, items=items, prices=prices,
        flt=flt, filters=_FILTERS, location=location, locations=locations,
        focus=request.args.get("focus", type=int), untracked=untracked,
    )


@stocktake_bp.get("/<int:stocktake_id>/report")
@login_required
async def report(stocktake_id: int):
    async with get_db() as session:
        stocktake = await _load(session, stocktake_id)
        summary = summarize(stocktake)
        items = sorted(stocktake.items, key=_sort_key)
        prices = {item.id: live_item_price(item) for item in items}
    return await render_template(
        "stocktake/report.html", stocktake=stocktake, summary=summary, items=items, prices=prices,
        printed_at=datetime.datetime.now(),
    )


@stocktake_bp.post("/<int:stocktake_id>/scan")
@login_required
@write_required
async def scan(stocktake_id: int):
    """Find a spool by code or RFID tag; with a weight it is counted right away."""
    form = await request.form
    query = form.get("code", "").strip()
    async with get_db() as session:
        stocktake = await session.get(Stocktake, stocktake_id)
        if not stocktake:
            abort(404)
        if not stocktake.is_open:
            abort(409)
        spool = await find_spool(session, query)
        if spool is None:
            await flash(t("stocktake.flash.not_found", code=query), "error")
            return _back(stocktake_id)
        item = (await session.execute(
            select(StocktakeItem).where(
                StocktakeItem.stocktake_id == stocktake_id, StocktakeItem.spool_id == spool.id
            )
        )).scalar_one_or_none()
        if item is None:
            item = new_item(spool, found_extra=True)
            item.stocktake_id = stocktake_id
            session.add(item)
            await flash(t("stocktake.flash.added_extra", code=spool.spool_code), "success")
        net, error = weight_from_input(spool, form.get("weight_g", ""), form.get("mode", "net"))
        if error:
            await session.flush()
            await flash(t(error, code=spool.spool_code), "error")
            return redirect(url_for("stocktake.detail", stocktake_id=stocktake_id, focus=item.id) + f"#item-{item.id}")
        count_item(item, spool, net)
        await session.flush()
        item_id = item.id
    await flash(t("stocktake.flash.counted", code=spool.spool_code, weight=round(net)), "success")
    return _back(stocktake_id, item_id)


@stocktake_bp.post("/<int:stocktake_id>/add-untracked")
@login_required
@write_required
async def add_untracked(stocktake_id: int):
    """Put spools created after the start on the list as not counted."""
    async with get_db() as session:
        stocktake = await session.get(Stocktake, stocktake_id)
        if not stocktake:
            abort(404)
        if not stocktake.is_open:
            abort(409)
        spools = await untracked_spools(session, stocktake_id)
        for spool in spools:
            item = new_item(spool)
            item.stocktake_id = stocktake_id
            session.add(item)
    await flash(t("stocktake.flash.untracked_added", count=len(spools)), "success")
    return _back(stocktake_id)


@stocktake_bp.post("/<int:stocktake_id>/items/<int:item_id>/count")
@login_required
@write_required
async def count(stocktake_id: int, item_id: int):
    form = await request.form
    async with get_db() as session:
        item = await _load_open_item(session, stocktake_id, item_id)
        if item.spool is None:
            await flash(t("stocktake.flash.spool_deleted"), "error")
            return _back(stocktake_id, item_id)
        net, error = weight_from_input(item.spool, form.get("weight_g", ""), form.get("mode", "net"))
        if error:
            await flash(t(error, code=item.spool_code), "error")
            return _back(stocktake_id, item_id)
        count_item(item, item.spool, net)
    return _back(stocktake_id, item_id)


@stocktake_bp.post("/<int:stocktake_id>/items/<int:item_id>/missing")
@login_required
@write_required
async def missing(stocktake_id: int, item_id: int):
    async with get_db() as session:
        item = await _load_open_item(session, stocktake_id, item_id)
        mark_missing(item, item.spool)
    return _back(stocktake_id, item_id)


@stocktake_bp.post("/<int:stocktake_id>/items/<int:item_id>/reset")
@login_required
@write_required
async def reset(stocktake_id: int, item_id: int):
    async with get_db() as session:
        item = await _load_open_item(session, stocktake_id, item_id)
        reset_item(item, item.spool)
        if item.found_extra:
            await session.delete(item)
            return _back(stocktake_id)
    return _back(stocktake_id, item_id)


@stocktake_bp.post("/<int:stocktake_id>/complete")
@login_required
@write_required
async def complete(stocktake_id: int):
    form = await request.form
    async with get_db() as session:
        stocktake = await _load(session, stocktake_id)
        if not stocktake.is_open:
            abort(409)
        complete_stocktake(stocktake, archive_missing="1" in form.getlist("archive_missing"))
    await flash(t("stocktake.flash.completed"), "success")
    return redirect(url_for("stocktake.detail", stocktake_id=stocktake_id))


@stocktake_bp.post("/<int:stocktake_id>/delete")
@login_required
@write_required
async def delete(stocktake_id: int):
    async with get_db() as session:
        if not await session.get(Stocktake, stocktake_id):
            abort(404)
        # Items go with the stocktake through the foreign key's ON DELETE CASCADE.
        await session.execute(sql_delete(Stocktake).where(Stocktake.id == stocktake_id))
    await flash(t("stocktake.flash.deleted"), "success")
    return redirect(url_for("stocktake.index"))
