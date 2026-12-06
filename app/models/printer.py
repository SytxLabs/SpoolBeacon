from datetime import datetime

from sqlalchemy import Column, Integer, String, Boolean, DateTime, ForeignKey, UniqueConstraint
from sqlalchemy.orm import relationship

from app.database import Base


class Printer(Base):
    __tablename__ = "printers"

    id = Column(Integer, primary_key=True)
    name = Column(String(100), unique=True, nullable=False)
    model = Column(String(100), nullable=True)
    # When off, usage reports for this printer are acknowledged but not deducted.
    auto_deduct = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    slots = relationship(
        "PrinterSlot", back_populates="printer", cascade="all, delete-orphan",
        order_by="PrinterSlot.slot_key",
    )

    def __repr__(self) -> str:
        return f"<Printer {self.name}>"


class PrinterSlot(Base):
    __tablename__ = "printer_slots"
    __table_args__ = (UniqueConstraint("printer_id", "slot_key", name="uq_printer_slot_key"),)

    id = Column(Integer, primary_key=True)
    printer_id = Column(Integer, ForeignKey("printers.id", ondelete="CASCADE"), nullable=False, index=True)
    # Stable key used by usage reports, e.g. "ams1-1" or "ext-left".
    slot_key = Column(String(32), nullable=False)
    label = Column(String(100), nullable=True)
    spool_id = Column(Integer, ForeignKey("spools.id", ondelete="SET NULL"), nullable=True, index=True)

    printer = relationship("Printer", back_populates="slots")
    spool = relationship("Spool")

    @property
    def display_label(self) -> str:
        return self.label or self.slot_key

    def __repr__(self) -> str:
        return f"<PrinterSlot {self.slot_key} spool={self.spool_id}>"
