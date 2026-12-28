"""La foto de un producto, ya reducida (PED-118, parte C; ADR 0008, research R14).

Vive en su propia tabla, sin relación con `Product`, para que listar el catálogo nunca cargue el
contenido: el catálogo solo lee `product_id` y `photo_key`. Es de un negocio (principio VIII) y la
llave compuesta `(product_id, business_id)` impide la foto de un producto de otro negocio. Una foto
por producto (FR-016); `photo_key` es aleatoria y cambia con cada foto (escenario 2).
"""

import datetime

from sqlalchemy import Column, DateTime, ForeignKeyConstraint, LargeBinary, UniqueConstraint
from sqlmodel import Field, SQLModel

PHOTO_KEY_MAX_LENGTH = 32
PHOTO_MEDIA_TYPE_MAX_LENGTH = 16


class ProductPhoto(SQLModel, table=True):
    """La foto de un producto, en WebP de 150 KB como máximo y sin metadatos (FR-017)."""

    __tablename__ = "product_photo"
    __table_args__ = (
        # RESTRICT: borrar los datos de un negocio debe ser deliberado (data-model.md).
        ForeignKeyConstraint(
            ["business_id"], ["business.id"], name="fk_product_photo_business", ondelete="RESTRICT"
        ),
        # Solo la foto de un producto del mismo negocio: lo impone la base (FR-021).
        ForeignKeyConstraint(
            ["product_id", "business_id"],
            ["product.id", "product.business_id"],
            name="fk_product_photo_product",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("product_id", "business_id", name="uq_product_photo_product"),
        UniqueConstraint("photo_key", name="uq_product_photo_key"),
    )

    id: int | None = Field(default=None, primary_key=True)
    business_id: int
    product_id: int
    photo_key: str = Field(max_length=PHOTO_KEY_MAX_LENGTH)
    media_type: str = Field(max_length=PHOTO_MEDIA_TYPE_MAX_LENGTH)
    content: bytes = Field(sa_column=Column(LargeBinary, nullable=False))
    updated_at: datetime.datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False))
