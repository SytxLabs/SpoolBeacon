import enum
from datetime import datetime

from sqlalchemy import (
    Boolean, Column, DateTime, Enum as SAEnum, Float, ForeignKey, Integer, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.database import Base


class StocktakeStatus(enum.Enum):
    open = "open"
    completed = "completed"


class StocktakeResult(enum.Enum):
    pending = "pending"
    counted = "counted"
    missing = "missing"


class Stocktake(Base):
    """A physical inventory count, e.g. at the end of the year."""
    __tablename__ = "stocktakes"

    id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False)
    status = Column(SAEnum(StocktakeStatus), nullable=False, default=StocktakeStatus.open, index=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    completed_at = Column(DateTime, nullable=True)

    items = relationship(
        "StocktakeItem", back_populates="stocktake", cascade="all, delete-orphan",
        order_by="StocktakeItem.id",
    )

    @property
    def is_open(self) -> bool:
        return self.status == StocktakeStatus.open

    def __repr__(self) -> str:
        return f"<Stocktake {self.name}>"


class StocktakeItem(Base):
    """One spool in a stocktake. Spool fields are copied so the report survives spool deletion."""
    __tablename__ = "stocktake_items"
    __table_args__ = (UniqueConstraint("stocktake_id", "spool_id", name="uq_stocktake_spool"),)

    id = Column(Integer, primary_key=True)
    stocktake_id = Column(Integer, ForeignKey("stocktakes.id", ondelete="CASCADE"), nullable=False, index=True)
    spool_id = Column(Integer, ForeignKey("spools.id", ondelete="SET NULL"), nullable=True, index=True)
    spool_code = Column(String(64), nullable=False)
    product_name = Column(String(300), nullable=True)
    material = Column(String(64), nullable=True)
    storage_location = Column(String(128), nullable=True)
    # Book weight: when the stocktake started, updated to the live value when the spool is counted.
    expected_g = Column(Float, nullable=False, default=0)
    counted_g = Column(Float, nullable=True)
    result = Column(SAEnum(StocktakeResult), nullable=False, default=StocktakeResult.pending, index=True)
    counted_at = Column(DateTime, nullable=True)
    # True for spools that were not in the snapshot but turned up during the count.
    found_extra = Column(Boolean, nullable=False, default=False)
    # Price frozen when the stocktake is completed.
    price_per_kg = Column(Float, nullable=True)
    currency = Column(String(8), nullable=True)

    stocktake = relationship("Stocktake", back_populates="items")
    spool = relationship("Spool")

    @property
    def actual_g(self) -> float:
        """Weight used for the report: counted, 0 when missing, book weight when not counted."""
        if self.result == StocktakeResult.counted:
            return self.counted_g or 0.0
        if self.result == StocktakeResult.missing:
            return 0.0
        return self.expected_g

    @property
    def difference_g(self) -> float | None:
        if self.result == StocktakeResult.pending:
            return None
        return round(self.actual_g - self.expected_g, 1)

    @property
    def value(self) -> float | None:
        if self.price_per_kg is None:
            return None
        return round(self.actual_g * self.price_per_kg / 1000, 2)

    def __repr__(self) -> str:
        return f"<StocktakeItem {self.spool_code} {self.result.value}>"
