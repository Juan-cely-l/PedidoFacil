"""Consultas y persistencia de las secciones del catálogo (PED-118, parte B, research R13)."""

from sqlmodel import Session

from app.models.section import CatalogSection


def save_section(session: Session, section: CatalogSection) -> CatalogSection:
    """Guarda la sección y confirma la transacción."""
    raise NotImplementedError
