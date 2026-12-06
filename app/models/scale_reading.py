from datetime import datetime

from sqlalchemy import Column, Integer, Float, DateTime

from app.database import Base


class ScaleReading(Base):
    """Gross weight reported by a scale that does not know which spool is on it.

    The latest unconsumed reading is applied to a spool via /api/v1/scale/assign.
    """
    __tablename__ = "scale_readings"

    id = Column(Integer, primary_key=True)
    gross_g = Column(Float, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    consumed_at = Column(DateTime, nullable=True)

    def __repr__(self) -> str:
        return f"<ScaleReading {self.gross_g}g>"
