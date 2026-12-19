"""Spool prices derived from purchases.

A spool linked to a purchase line costs that line's unit price. A spool without a
purchase (created via API, RFID sync or by hand) falls back to the product's average
price per kg over all its purchase lines. Shipping is not included.
"""
from sqlalchemy.orm import selectinload

from app.models.filament import FilamentProduct
from app.models.spool import Spool


def spool_price_options() -> tuple:
    """Loader options needed by spool_price(); add them to every spool query that reports prices."""
    return (
        selectinload(Spool.purchase_line),
        selectinload(Spool.filament_product).selectinload(FilamentProduct.purchase_lines),
    )


def _loaded(obj, name: str):
    # Never trigger a lazy load: it fails inside the async session.
    return obj.__dict__.get(name) if obj is not None else None


def product_price_per_kg(product: FilamentProduct) -> tuple[float | None, str | None]:
    """Quantity-weighted average price per kg of a product's purchases in the latest purchase's currency."""
    lines = [ln for ln in (_loaded(product, "purchase_lines") or []) if ln.spool_weight_g]
    if not lines:
        return None, None
    currency = max(lines, key=lambda ln: ln.id).currency
    lines = [ln for ln in lines if ln.currency == currency]
    grams = sum(ln.spool_weight_g * ln.quantity for ln in lines)
    if not grams:
        return None, None
    return round(sum(ln.unit_price * ln.quantity for ln in lines) / grams * 1000, 2), currency


def spool_price(spool: Spool) -> dict:
    """Price fields for a spool; all None when nothing is known."""
    line = _loaded(spool, "purchase_line")
    if line is not None and line.spool_weight_g:
        per_kg = line.unit_price / line.spool_weight_g * 1000
        purchase_price, currency, source = line.unit_price, line.currency, "purchase"
    else:
        per_kg, currency = product_price_per_kg(_loaded(spool, "filament_product"))
        purchase_price, source = None, "product_average" if per_kg is not None else None
    if per_kg is None:
        return {"purchase_price": None, "price_per_kg": None, "currency": None,
                "price_source": None, "remaining_value": None}
    return {
        "purchase_price": purchase_price,
        "price_per_kg": round(per_kg, 2),
        "currency": currency,
        "price_source": source,
        "remaining_value": round(spool.remaining_weight_g * per_kg / 1000, 2),
    }


def usage_cost(spool: Spool | None, used_g: float) -> tuple[float | None, str | None]:
    """Cost of used_g grams from a spool at its price per kg."""
    price = spool_price(spool) if spool is not None else None
    if not price or price["price_per_kg"] is None:
        return None, None
    return round(used_g * price["price_per_kg"] / 1000, 2), price["currency"]
