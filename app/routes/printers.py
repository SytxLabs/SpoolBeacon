import re
from functools import wraps

from quart import Blueprint, render_template, request, redirect, url_for, abort, flash
from quart_auth import login_required, current_user
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from app.database import get_db
from app.i18n import t
from app.models.filament import FilamentProduct
from app.models.printer import Printer, PrinterSlot
from app.models.spool import Spool, SpoolStatus
from app.models.user import User, UserRole

printers_bp = Blueprint("printers", __name__, url_prefix="/printers")

_SLOT_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")

_MAX_UNITS = 8
_MAX_SLOTS_PER_UNIT = 16


def build_slot_layout(unit_name: str, units: int, slots_per_unit: int, externals: int) -> list[tuple[str, str]]:
    """Generic slot layout: N feeder units (AMS, MMU, ...) with M slots each, plus 0-2 external holders.

    Keys are what usage reports reference, e.g. "ams1-1" or "ext-left".
    """
    unit_name = unit_name.strip() or "AMS"
    prefix = re.sub(r"[^a-z0-9]", "", unit_name.lower())[:8] or "unit"
    layout = [
        (f"{prefix}{u}-{s}", f"{unit_name} {u} · Slot {s}")
        for u in range(1, units + 1)
        for s in range(1, slots_per_unit + 1)
    ]
    if externals == 1:
        layout.append(("ext", "External spool"))
    elif externals >= 2:
        layout += [("ext-left", "External · Left"), ("ext-right", "External · Right")]
    return layout


def _int_field(form, name: str, default: int, low: int, high: int) -> int:
    try:
        return min(high, max(low, int(form.get(name, default))))
    except (TypeError, ValueError):
        return default


def _layout_from_form(form) -> list[tuple[str, str]]:
    return build_slot_layout(
        form.get("unit_name", "AMS")[:20],
        _int_field(form, "units", 1, 0, _MAX_UNITS),
        _int_field(form, "slots_per_unit", 4, 1, _MAX_SLOTS_PER_UNIT),
        _int_field(form, "externals", 1, 0, 2),
    )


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


async def _load_printer(session, printer_id: int) -> Printer:
    printer = (await session.execute(
        select(Printer).options(selectinload(Printer.slots)).where(Printer.id == printer_id)
    )).scalar_one_or_none()
    if not printer:
        abort(404)
    return printer


@printers_bp.get("/")
@login_required
async def index():
    async with get_db() as session:
        printers = (await session.execute(
            select(Printer)
            .options(selectinload(Printer.slots).selectinload(PrinterSlot.spool))
            .order_by(Printer.name)
        )).scalars().all()
        spools = (await session.execute(
            select(Spool)
            .options(selectinload(Spool.filament_product).selectinload(FilamentProduct.manufacturer))
            .where(Spool.status.notin_([SpoolStatus.archived, SpoolStatus.empty]))
            .order_by(Spool.spool_code)
        )).scalars().all()
    return await render_template(
        "printers/index.html", printers=printers, spools=spools,
        max_units=_MAX_UNITS, max_slots_per_unit=_MAX_SLOTS_PER_UNIT,
    )


@printers_bp.post("/new")
@login_required
@write_required
async def new():
    form = await request.form
    name = form.get("name", "").strip()
    if not name or len(name) > 100:
        await flash(t("printers.flash.name_required"), "error")
        return redirect(url_for("printers.index"))
    async with get_db() as session:
        if await session.scalar(select(Printer.id).where(Printer.name == name)):
            await flash(t("printers.flash.duplicate", name=name), "error")
            return redirect(url_for("printers.index"))
        printer = Printer(name=name, model=form.get("model", "").strip()[:100] or None, auto_deduct=True)
        for key, label in _layout_from_form(form):
            printer.slots.append(PrinterSlot(slot_key=key, label=label))
        session.add(printer)
    await flash(t("printers.flash.created", name=name), "success")
    return redirect(url_for("printers.index"))


@printers_bp.post("/<int:printer_id>/edit")
@login_required
@write_required
async def edit(printer_id: int):
    form = await request.form
    name = form.get("name", "").strip()
    if not name or len(name) > 100:
        await flash(t("printers.flash.name_required"), "error")
        return redirect(url_for("printers.index"))
    async with get_db() as session:
        printer = await _load_printer(session, printer_id)
        dup = await session.scalar(select(Printer.id).where(Printer.name == name, Printer.id != printer_id))
        if dup:
            await flash(t("printers.flash.duplicate", name=name), "error")
            return redirect(url_for("printers.index"))
        printer.name = name
        printer.model = form.get("model", "").strip()[:100] or None
        printer.auto_deduct = "1" in form.getlist("auto_deduct")
    await flash(t("printers.flash.saved"), "success")
    return redirect(url_for("printers.index"))


@printers_bp.post("/<int:printer_id>/delete")
@login_required
@write_required
async def delete(printer_id: int):
    async with get_db() as session:
        printer = await _load_printer(session, printer_id)
        await session.delete(printer)
    await flash(t("printers.flash.deleted"), "success")
    return redirect(url_for("printers.index"))


@printers_bp.post("/<int:printer_id>/slots")
@login_required
@write_required
async def assign_slots(printer_id: int):
    form = await request.form
    async with get_db() as session:
        printer = await _load_printer(session, printer_id)
        wanted: dict[int, int | None] = {}
        for slot in printer.slots:
            raw = form.get(f"slot_{slot.id}", "").strip()
            wanted[slot.id] = int(raw) if raw.isdigit() else None

        assigned = [sid for sid in wanted.values() if sid is not None]
        if len(assigned) != len(set(assigned)):
            await flash(t("printers.flash.spool_twice"), "error")
            return redirect(url_for("printers.index"))

        # A spool can only sit in one slot: clear it from slots of other printers.
        if assigned:
            others = (await session.execute(
                select(PrinterSlot).where(
                    PrinterSlot.spool_id.in_(assigned), PrinterSlot.printer_id != printer_id
                )
            )).scalars().all()
            for other in others:
                other.spool_id = None
        for slot in printer.slots:
            slot.spool_id = wanted[slot.id]
    await flash(t("printers.flash.slots_saved"), "success")
    return redirect(url_for("printers.index"))


@printers_bp.post("/<int:printer_id>/slots/generate")
@login_required
@write_required
async def slots_generate(printer_id: int):
    """Add a generated layout (e.g. a second AMS) to an existing printer; existing keys are kept."""
    form = await request.form
    async with get_db() as session:
        printer = await _load_printer(session, printer_id)
        existing = {sl.slot_key for sl in printer.slots}
        added = 0
        for key, label in _layout_from_form(form):
            if key not in existing:
                printer.slots.append(PrinterSlot(slot_key=key, label=label))
                added += 1
    await flash(t("printers.flash.slots_added", count=added), "success")
    return redirect(url_for("printers.index"))


@printers_bp.post("/<int:printer_id>/slots/new")
@login_required
@write_required
async def slot_new(printer_id: int):
    form = await request.form
    key = form.get("slot_key", "").strip().lower()
    if not _SLOT_KEY_RE.match(key):
        await flash(t("printers.flash.slot_key_invalid"), "error")
        return redirect(url_for("printers.index"))
    async with get_db() as session:
        printer = await _load_printer(session, printer_id)
        printer.slots.append(PrinterSlot(slot_key=key, label=form.get("label", "").strip()[:100] or None))
        try:
            await session.flush()
        except IntegrityError:
            await session.rollback()
            await flash(t("printers.flash.slot_duplicate", slot_key=key), "error")
            return redirect(url_for("printers.index"))
    return redirect(url_for("printers.index"))


@printers_bp.post("/<int:printer_id>/slots/<int:slot_id>/delete")
@login_required
@write_required
async def slot_delete(printer_id: int, slot_id: int):
    async with get_db() as session:
        slot = await session.get(PrinterSlot, slot_id)
        if not slot or slot.printer_id != printer_id:
            abort(404)
        await session.delete(slot)
    return redirect(url_for("printers.index"))
