"""Consultas y persistencia de las secciones del catálogo (PED-118, parte B, research R13).

Todas filtran por negocio (principio VIII). Solo `save_section` confirma la transacción; las
demás escrituras las confirma el servicio, que agrupa los pasos de una misma operación.
"""

from sqlalchemy import func, update
from sqlmodel import Session, col, select

from app.models.catalog import Product
from app.models.section import CatalogSection


def save_section(session: Session, section: CatalogSection) -> CatalogSection:
    """Guarda la sección y confirma la transacción."""
    session.add(section)
    session.commit()
    session.refresh(section)
    return section


def list_sections(session: Session, *, business_id: int) -> list[CatalogSection]:
    """Las secciones del negocio por su posición y, a igualdad, por id."""
    statement = (
        select(CatalogSection)
        .where(col(CatalogSection.business_id) == business_id)
        .order_by(col(CatalogSection.position), col(CatalogSection.id))
    )
    return list(session.exec(statement).all())


def get_section(session: Session, section_id: int, *, business_id: int) -> CatalogSection | None:
    """La sección del negocio con ese id, o None si no existe o es de otro negocio."""
    statement = select(CatalogSection).where(
        col(CatalogSection.id) == section_id, col(CatalogSection.business_id) == business_id
    )
    return session.exec(statement).first()


def find_by_name_key(session: Session, name_key: str, *, business_id: int) -> CatalogSection | None:
    """La sección del negocio con esa clave de nombre, o None."""
    statement = select(CatalogSection).where(
        col(CatalogSection.business_id) == business_id, col(CatalogSection.name_key) == name_key
    )
    return session.exec(statement).first()


def count_sections(session: Session, *, business_id: int) -> int:
    """Cuántas secciones tiene el negocio."""
    statement = (
        select(func.count())
        .select_from(CatalogSection)
        .where(col(CatalogSection.business_id) == business_id)
    )
    return session.exec(statement).one()


def count_products(session: Session, section_id: int, *, business_id: int) -> int:
    """Cuántos productos del negocio están en la sección."""
    statement = (
        select(func.count())
        .select_from(Product)
        .where(col(Product.business_id) == business_id, col(Product.section_id) == section_id)
    )
    return session.exec(statement).one()


def clear_section(session: Session, section_id: int, *, business_id: int) -> int:
    """Deja sin sección a los productos de la sección (escenario 5). No confirma."""
    statement = (
        update(Product)
        .where(col(Product.business_id) == business_id, col(Product.section_id) == section_id)
        .values(section_id=None)
    )
    return session.connection().execute(statement).rowcount


def product_sections(session: Session, *, business_id: int) -> dict[int, int]:
    """La sección de cada producto del negocio que tiene una: `{product_id: section_id}`."""
    statement = select(Product.id, Product.section_id).where(
        col(Product.business_id) == business_id, col(Product.section_id).is_not(None)
    )
    return {
        product_id: section_id
        for product_id, section_id in session.exec(statement).all()
        if product_id is not None and section_id is not None
    }
