"""Consultas y persistencia de los enlaces del catálogo (PED-118, research R1)."""

import datetime

from sqlalchemy import delete
from sqlmodel import Session, col, select

from app.models.catalog_link import CatalogLink


def save_link(session: Session, link: CatalogLink) -> CatalogLink:
    """Guarda el enlace y confirma la transacción, que incluye el borrado de los vencidos."""
    session.add(link)
    session.commit()
    session.refresh(link)
    return link


def find_valid_link(
    session: Session, token_hash: str, *, now: datetime.datetime
) -> CatalogLink | None:
    """El enlace vigente con ese hash, o None si no existe o ya venció."""
    statement = select(CatalogLink).where(
        col(CatalogLink.token_hash) == token_hash, col(CatalogLink.expires_at) > now
    )
    return session.exec(statement).first()


def delete_expired(session: Session, *, now: datetime.datetime) -> int:
    """Borra los enlaces vencidos de todos los negocios. No confirma: lo hace quien llama."""
    result = session.connection().execute(
        delete(CatalogLink).where(col(CatalogLink.expires_at) <= now)
    )
    return result.rowcount
