"""Modelos de datos de Stocky."""

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from .database import Base


class Store(Base):
    __tablename__ = "stores"

    id = Column(Integer, primary_key=True, index=True)
    phone_number = Column(String(20), unique=True, index=True, nullable=False)
    name = Column(String(255))
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    products = relationship("Product", back_populates="store")
    movements = relationship("StockMovement", back_populates="store")


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (
        UniqueConstraint("store_id", "name_normalized", name="uq_products_store_name"),
    )

    id = Column(Integer, primary_key=True, index=True)
    store_id = Column(
        Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    name = Column(String(255), nullable=False)
    # Nombre normalizado (minusculas, sin espacios extra) para evitar duplicados
    # del tipo "Corona" vs "corona".
    name_normalized = Column(String(255), nullable=False, index=True)
    stock_quantity = Column(Integer, default=0, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(
        DateTime(timezone=True), onupdate=func.now(), server_default=func.now()
    )

    store = relationship("Store", back_populates="products")
    movements = relationship("StockMovement", back_populates="product")


class StockMovement(Base):
    """Historial de cada entrada/salida de stock."""

    __tablename__ = "stock_movements"

    id = Column(Integer, primary_key=True, index=True)
    store_id = Column(
        Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    product_id = Column(
        Integer, ForeignKey("products.id", ondelete="CASCADE"), nullable=False
    )
    quantity_change = Column(Integer, nullable=False)
    movement_type = Column(String(50), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    store = relationship("Store", back_populates="movements")
    product = relationship("Product", back_populates="movements")


class ProcessedMessage(Base):
    """Registro de mensajes ya procesados para evitar duplicados por reintentos."""

    __tablename__ = "processed_messages"

    id = Column(Integer, primary_key=True, index=True)
    message_sid = Column(String(64), unique=True, index=True, nullable=False)
    phone_number = Column(String(20))
    store_id = Column(
        Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=True
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now())
