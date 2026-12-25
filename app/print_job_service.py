import datetime
from collections import defaultdict

from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError

from app.code_template import generate_code, PRINT_DEFAULT_TEMPLATE
from app.models.print_job import PrintJob, PrintJobStatus
from app.settings_service import get_all as get_settings
from app.spool_service import apply_remaining

_MAX_CODE_ATTEMPTS = 5


async def create_print_job(session, **job_kwargs) -> PrintJob:
    """Create and flush a PrintJob with a unique job_code.

    Sequence is derived from MAX(id)+1 (monotonic even after deletes, unlike a
    row COUNT) and retried in a SAVEPOINT on a unique-constraint collision so a
    concurrent request never aborts the whole enclosing transaction.
    """
    settings = await get_settings(session)
    template = settings.get("print.code_template", PRINT_DEFAULT_TEMPLATE)

    for attempt in range(_MAX_CODE_ATTEMPTS):
        max_id = await session.scalar(select(func.max(PrintJob.id))) or 0
        code = generate_code(template, product_id=0, line_id=0, seq=max_id + 1 + attempt)
        job = PrintJob(job_code=code, **job_kwargs)
        session.add(job)
        try:
            async with session.begin_nested():
                await session.flush()
        except IntegrityError:
            session.expunge(job)
            continue
        return job
    raise RuntimeError("Could not generate a unique print job code")


def deduct_filament(job: PrintJob, source: str = "print-log") -> None:
    for line in job.lines:
        spool = line.spool
        if not spool:
            continue
        apply_remaining(spool, spool.remaining_weight_g - line.used_g, source)


def restore_filament(job: PrintJob) -> None:
    for line in job.lines:
        spool = line.spool
        if not spool:
            continue
        apply_remaining(spool, spool.remaining_weight_g + line.used_g, "print-log-reversal")


def find_insufficient_lines(job: PrintJob) -> list[str]:
    """Return spool codes that no longer have enough remaining weight for their
    line's used_g — checked again at the done-transition since multiple planned
    jobs can overbook the same spool between creation and completion."""
    insufficient = []
    for line in job.lines:
        spool = line.spool
        if spool and line.used_g > spool.remaining_weight_g:
            insufficient.append(spool.spool_code)
    return insufficient


def job_date(job: PrintJob) -> datetime.datetime:
    """Completion date for done jobs, otherwise the creation date."""
    if job.status == PrintJobStatus.done and job.completed_at:
        return job.completed_at
    return job.created_at


def filament_shortages(jobs) -> dict[int, list[str]]:
    """Spool codes per open job whose spool cannot cover all open jobs together.

    Lines must be loaded with their spool. Planned and printing jobs reserve filament
    until they are done, so two jobs can overbook a spool that covers each one alone.
    """
    open_jobs = [j for j in jobs if j.status != PrintJobStatus.done]
    reserved: dict[int, float] = defaultdict(float)
    for job in open_jobs:
        for line in job.lines:
            if line.spool_id:
                reserved[line.spool_id] += line.used_g
    shortages = {}
    for job in open_jobs:
        codes = sorted({
            line.spool_code for line in job.lines
            if line.spool and reserved[line.spool_id] > line.spool.remaining_weight_g + 1e-6
        })
        if codes:
            shortages[job.id] = codes
    return shortages


def board_stats(jobs, now: datetime.datetime) -> dict:
    """Open work and this month's completed prints for the overview tiles."""
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    stats = {"planned": 0, "printing": 0, "open_g": 0.0, "done_month": 0, "done_month_g": 0.0}
    costs: dict[str, float] = {}
    for job in jobs:
        if job.status == PrintJobStatus.done:
            if job.completed_at and job.completed_at >= month_start:
                stats["done_month"] += 1
                stats["done_month_g"] += job.total_used_g
                for line in job.lines:
                    if line.cost is not None:
                        costs[line.currency] = costs.get(line.currency, 0.0) + line.cost
        else:
            stats[job.status.value] += 1
            stats["open_g"] += job.total_used_g
    stats["cost_month"] = {cur: round(v, 2) for cur, v in sorted(costs.items())}
    return stats
