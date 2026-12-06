from sqlalchemy import Column, Integer, String, Float, Text, ForeignKey
from sqlalchemy.orm import relationship

from app.database import Base


class Manufacturer(Base):
    __tablename__ = "manufacturers"

    id = Column(Integer, primary_key=True)
    name = Column(String(128), unique=True, nullable=False, index=True)
    website = Column(String(256), nullable=True)
    # Default empty-spool (tare) weight for all products of this manufacturer.
    empty_spool_weight_g = Column(Float, nullable=True)
    notes = Column(Text, nullable=True)

    products = relationship("FilamentProduct", back_populates="manufacturer")

    def __repr__(self) -> str:
        return f"<Manufacturer {self.name}>"


class FilamentProduct(Base):
    __tablename__ = "filament_products"

    id = Column(Integer, primary_key=True)
    manufacturer_id = Column(Integer, ForeignKey("manufacturers.id"), nullable=False)
    name = Column(String(128), nullable=False)
    material = Column(String(64), nullable=False, index=True)
    color_name = Column(String(64), nullable=False)
    color_hex = Column(String(7), nullable=True)
    # Second color for dual-color / co-extruded filaments — both optional, independent of color_name/color_hex.
    color_name_2 = Column(String(64), nullable=True)
    color_hex_2 = Column(String(7), nullable=True)
    diameter_mm = Column(Float, nullable=False, default=1.75)
    nominal_weight_g = Column(Integer, nullable=False, default=1000)
    # Vendor filament code reported by RFID tags, e.g. Bambu Lab "GFA00" (PLA Basic).
    filament_code = Column(String(32), nullable=True, index=True)
    # Overrides the manufacturer's empty-spool weight for this product.
    empty_spool_weight_g = Column(Float, nullable=True)
    notes = Column(Text, nullable=True)

    manufacturer = relationship("Manufacturer", back_populates="products")
    purchase_lines = relationship("PurchaseLine", back_populates="filament_product")
    spools = relationship("Spool", back_populates="filament_product")
    shop_links = relationship("ShopLink", back_populates="filament_product")

    @property
    def display_name(self) -> str:
        manufacturer_name = self.manufacturer.name if self.manufacturer else ""
        return f"{manufacturer_name} {self.name} – {self.color_name}".strip()

    def __repr__(self) -> str:
        return f"<FilamentProduct {self.name}>"
