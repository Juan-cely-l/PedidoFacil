"""Modelos de dominio y de entrada (SQLModel).

Importar este paquete registra todas las tablas en `SQLModel.metadata` (lo usa Alembic).
"""

from app.models.business import Business
from app.models.catalog import (
    Product,
    ProductInput,
    ProductVariant,
    QuotableItem,
    VariantInput,
    VariantKind,
)
from app.models.catalog_link import CatalogLink, Channel
from app.models.photo import ProductPhoto
from app.models.quote import (
    AiOutcome,
    DeliveryMode,
    LineStatus,
    Quote,
    QuoteLine,
    QuoteOrigin,
    QuoteStatus,
    ReviewReason,
)
from app.models.section import CatalogSection

__all__ = [
    "AiOutcome",
    "Business",
    "CatalogLink",
    "CatalogSection",
    "Channel",
    "DeliveryMode",
    "LineStatus",
    "Product",
    "ProductInput",
    "ProductPhoto",
    "ProductVariant",
    "QuotableItem",
    "Quote",
    "QuoteLine",
    "QuoteOrigin",
    "QuoteStatus",
    "ReviewReason",
    "VariantInput",
    "VariantKind",
]
