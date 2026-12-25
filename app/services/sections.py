"""Secciones del catálogo: crear, renombrar, ordenar, eliminar y asignar (PED-118, parte B).

Contrato en specs/007-catalogo-con-fotos/research.md (R13). Todo es por negocio (principio VIII,
FR-021): una sección o un producto de otro negocio responde como inexistente. El nombre repetido
lo detecta la base (`UNIQUE (business_id, name_key)`, escenario 6), no una consulta previa.

No importa FastAPI, Starlette, Jinja2, `app.config` ni `app.db`.
"""

from typing import Literal

from sqlmodel import Session

from app.models.catalog import Product
from app.models.section import MAX_SECTIONS_PER_BUSINESS, CatalogSection, SectionInput

SECTION_LIMIT_MESSAGE = (
    f"Ya tienes {MAX_SECTIONS_PER_BUSINESS} secciones, el máximo. "
    "Elimina una que no uses para crear otra."
)
DUPLICATE_SECTION_MESSAGE = "Ya tienes una sección con ese nombre"

Direction = Literal["subir", "bajar"]


class SectionNotFoundError(Exception):
    """La sección no existe en el negocio."""


class DuplicateSectionError(Exception):
    """El negocio ya tiene una sección con ese nombre, sin contar mayúsculas ni tildes."""


class SectionLimitError(Exception):
    """El negocio ya tiene el máximo de secciones (FR-019)."""


def list_sections(session: Session, *, business_id: int) -> list[CatalogSection]:
    """Las secciones del negocio en el orden que eligió el dueño."""
    raise NotImplementedError


def get_section(session: Session, section_id: int, *, business_id: int) -> CatalogSection:
    """La sección del negocio; una de otro negocio o inexistente da SectionNotFoundError."""
    raise NotImplementedError


def create_section(session: Session, data: SectionInput, *, business_id: int) -> CatalogSection:
    """Crea la sección al final del orden."""
    raise NotImplementedError


def rename_section(
    session: Session, section_id: int, data: SectionInput, *, business_id: int
) -> CatalogSection:
    """Cambia el nombre; al mismo nombre con otras mayúsculas o tildes se permite."""
    raise NotImplementedError


def move_section(
    session: Session, section_id: int, direction: Direction, *, business_id: int
) -> None:
    """Sube o baja la sección un lugar; en la primera o la última no cambia nada."""
    raise NotImplementedError


def count_products(session: Session, section_id: int, *, business_id: int) -> int:
    """Cuántos productos del negocio están en la sección (para confirmar al eliminar)."""
    raise NotImplementedError


def delete_section(session: Session, section_id: int, *, business_id: int) -> int:
    """Deja sin sección a sus productos y la borra, en una transacción; devuelve cuántos eran."""
    raise NotImplementedError


def assign_section(
    session: Session, product_id: int, section_id: int | None, *, business_id: int
) -> Product:
    """Pone el producto en la sección, o sin sección con `None`."""
    raise NotImplementedError
