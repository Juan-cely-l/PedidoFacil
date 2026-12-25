"""Secciones del catálogo: crear, renombrar, ordenar, eliminar y asignar (PED-118, parte B).

Contrato en specs/007-catalogo-con-fotos/research.md (R13). Todo es por negocio (principio VIII,
FR-021): una sección o un producto de otro negocio responde como inexistente. El nombre repetido
lo detecta la base (`UNIQUE (business_id, name_key)`, escenario 6), no una consulta previa.

No importa FastAPI, Starlette, Jinja2, `app.config` ni `app.db`.
"""

from typing import Literal

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from app.models.catalog import Product
from app.models.section import MAX_SECTIONS_PER_BUSINESS, CatalogSection, SectionInput
from app.repositories import sections as repository
from app.services import catalog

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
    return repository.list_sections(session, business_id=business_id)


def get_section(session: Session, section_id: int, *, business_id: int) -> CatalogSection:
    """La sección del negocio; una de otro negocio o inexistente da SectionNotFoundError."""
    section = repository.get_section(session, section_id, business_id=business_id)
    if section is None:
        raise SectionNotFoundError(section_id)
    return section


def create_section(session: Session, data: SectionInput, *, business_id: int) -> CatalogSection:
    """Crea la sección al final del orden.

    El límite de 20 se cuenta antes de guardar (FR-019); dos creaciones simultáneas podrían dejar
    21, un riesgo aceptado con un solo dueño por negocio (research R13).
    """
    count = repository.count_sections(session, business_id=business_id)
    if count >= MAX_SECTIONS_PER_BUSINESS:
        raise SectionLimitError(SECTION_LIMIT_MESSAGE)
    section = CatalogSection(
        business_id=business_id, name=data.name, name_key=data.name_key, position=count + 1
    )
    return _save(session, section, data.name_key, business_id=business_id)


def rename_section(
    session: Session, section_id: int, data: SectionInput, *, business_id: int
) -> CatalogSection:
    """Cambia el nombre; al mismo nombre con otras mayúsculas o tildes se permite."""
    section = get_section(session, section_id, business_id=business_id)
    section.name, section.name_key = data.name, data.name_key
    return _save(session, section, data.name_key, business_id=business_id)


def _save(
    session: Session, section: CatalogSection, name_key: str, *, business_id: int
) -> CatalogSection:
    """Guarda; el nombre repetido lo detecta la base (escenario 6), no una consulta previa.

    Solo se traduce el `IntegrityError` si otra sección del negocio tiene esa clave; cualquier
    otro se vuelve a lanzar, como en `catalog_orders`.
    """
    section_id = section.id
    try:
        return repository.save_section(session, section)
    except IntegrityError:
        session.rollback()
        existing = repository.find_by_name_key(session, name_key, business_id=business_id)
        if existing is None or existing.id == section_id:
            raise
        raise DuplicateSectionError(name_key) from None


def move_section(
    session: Session, section_id: int, direction: Direction, *, business_id: int
) -> None:
    """Sube o baja la sección un lugar; en la primera o la última no cambia nada."""
    section = get_section(session, section_id, business_id=business_id)
    ordered = repository.list_sections(session, business_id=business_id)
    index = ordered.index(section)
    target = index - 1 if direction == "subir" else index + 1
    if 0 <= target < len(ordered):
        ordered[index], ordered[target] = ordered[target], ordered[index]
    _renumber(session, ordered)


def count_products(session: Session, section_id: int, *, business_id: int) -> int:
    """Cuántos productos del negocio están en la sección (para confirmar al eliminar)."""
    get_section(session, section_id, business_id=business_id)
    return repository.count_products(session, section_id, business_id=business_id)


def delete_section(session: Session, section_id: int, *, business_id: int) -> int:
    """Deja sin sección a sus productos y la borra, en una transacción; devuelve cuántos eran.

    Por código y no con `ON DELETE SET NULL`, que pondría en NULL también `business_id` en la
    llave compuesta (research R13).
    """
    section = get_section(session, section_id, business_id=business_id)
    cleared = repository.clear_section(session, section_id, business_id=business_id)
    session.delete(section)
    session.flush()
    _renumber(session, repository.list_sections(session, business_id=business_id))
    return cleared


def _renumber(session: Session, ordered: list[CatalogSection]) -> None:
    """Deja las posiciones en 1…n, en el orden dado, y confirma la transacción."""
    for position, section in enumerate(ordered, start=1):
        section.position = position
        session.add(section)
    session.commit()


def assign_section(
    session: Session, product_id: int, section_id: int | None, *, business_id: int
) -> Product:
    """Pone el producto en la sección, o sin sección con `None`."""
    product = catalog.get_product(session, product_id, business_id=business_id)
    if section_id is not None:
        get_section(session, section_id, business_id=business_id)
    product.section_id = section_id
    session.add(product)
    session.commit()
    session.refresh(product)
    return product
