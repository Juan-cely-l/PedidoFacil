"""Secciones del catálogo: cómo agrupa el dueño sus productos (PED-118, parte B, research R13).

Cada sección es de un negocio (principio VIII, FR-021). El nombre es único dentro del negocio sin
contar mayúsculas ni tildes, porque la base compara `name_key` (escenario 6). `UNIQUE (id,
business_id)` es el destino de la llave compuesta de `product.section_id`: un producto solo puede
estar en una sección de su mismo negocio.
"""

from pydantic import BaseModel, field_validator
from pydantic_core import PydanticCustomError
from sqlalchemy import ForeignKeyConstraint, UniqueConstraint
from sqlmodel import Field, SQLModel

from app.models.catalog import clean_text, normalize_key

SECTION_NAME_MAX_LENGTH = 50  # FR-019
MAX_SECTIONS_PER_BUSINESS = 20  # FR-019, aprobado por el autor el 2026-12-25
SECTION_NAME_REQUIRED_MESSAGE = "El nombre es obligatorio"
SECTION_NAME_TOO_LONG_MESSAGE = f"El nombre admite máximo {SECTION_NAME_MAX_LENGTH} caracteres"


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


class SectionInput(BaseModel):
    """El nombre de una sección, ya validado: sin espacios sobrantes, obligatorio y de hasta 50
    caracteres, también en su clave (`casefold()` puede alargarla: «ß» → «ss»; research R13)."""

    name: str

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        name = clean_text(value)
        if not name:
            raise PydanticCustomError("name_required", SECTION_NAME_REQUIRED_MESSAGE)
        # La clave también debe caber en su columna: casefold() puede alargarla.
        too_long = max(len(name), len(normalize_key(name))) > SECTION_NAME_MAX_LENGTH
        if too_long:
            raise PydanticCustomError("name_too_long", SECTION_NAME_TOO_LONG_MESSAGE)
        return name

    @property
    def name_key(self) -> str:
        """La clave que compara la base: sin mayúsculas, tildes ni espacios sobrantes."""
        return normalize_key(self.name)
