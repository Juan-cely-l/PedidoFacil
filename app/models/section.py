"""Secciones del catálogo: cómo agrupa el dueño sus productos (PED-118, parte B, research R13).

Cada sección es de un negocio (principio VIII, FR-021). El nombre es único dentro del negocio sin
contar mayúsculas ni tildes, porque la base compara `name_key` (escenario 6). `UNIQUE (id,
business_id)` es el destino de la llave compuesta de `product.section_id`: un producto solo puede
estar en una sección de su mismo negocio.
"""

from sqlalchemy import ForeignKeyConstraint, UniqueConstraint
from sqlmodel import Field, SQLModel

SECTION_NAME_MAX_LENGTH = 50  # FR-019


class CatalogSection(SQLModel, table=True):
    """Una sección del catálogo de un negocio, con su lugar en el orden que eligió el dueño."""

    __tablename__ = "catalog_section"
    __table_args__ = (
        # RESTRICT: borrar los datos de un negocio debe ser deliberado (data-model.md).
        ForeignKeyConstraint(
            ["business_id"],
            ["business.id"],
            name="fk_catalog_section_business",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("business_id", "name_key", name="uq_catalog_section_name"),
        UniqueConstraint("id", "business_id", name="uq_catalog_section_id_business"),
    )

    id: int | None = Field(default=None, primary_key=True)
    business_id: int
    name: str = Field(max_length=SECTION_NAME_MAX_LENGTH)
    name_key: str = Field(max_length=SECTION_NAME_MAX_LENGTH)
    position: int
