"""Consultas y persistencia de los enlaces del catálogo (PED-118, research R1)."""

import datetime

from sqlalchemy import delete, update
from sqlmodel import Session, col, select

from app.models.catalog_link import MAX_QUOTES_PER_LINK, CatalogLink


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


def claim_quote_slot(session: Session, link_id: int, *, now: datetime.datetime) -> bool:
    """Suma una cotización al enlace si le queda cupo y sigue vigente (FR-012, research R1).

    Una sola instrucción atómica, como `next_quote_number`: en PostgreSQL el UPDATE bloquea la
    fila hasta el commit, así que dos pedidos simultáneos se serializan y nunca pasan de 5. No
    confirma: lo hace quien guarda la cotización, en la misma transacción.
    """
    statement = (
        update(CatalogLink)
        .where(
            col(CatalogLink.id) == link_id,
            col(CatalogLink.quote_count) < MAX_QUOTES_PER_LINK,
            col(CatalogLink.expires_at) > now,
        )
        .values(quote_count=col(CatalogLink.quote_count) + 1)
        .returning(col(CatalogLink.quote_count))
    )
    return session.connection().execute(statement).first() is not None
