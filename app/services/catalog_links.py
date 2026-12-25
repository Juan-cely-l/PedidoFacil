"""Enlaces del catálogo: emitir, resolver y borrar los vencidos (PED-118, research R1).

Contrato: specs/007-catalogo-con-fotos/contracts/catalog-links.md. Solo se guarda el SHA-256 del
token, nunca el token. Un enlace vencido, inexistente o con un formato inválido es indistinguible
(None), y al vencer se borra la fila entera, con el chat y el @usuario (FR-005), sin cron: en cada
emisión y en cada apertura, que es cuando hay uso real. Nunca al arrancar: la base debe poder
suspenderse sin uso (especificación 001, SC-008).

No importa FastAPI, Starlette, Jinja2, `app.config` ni `app.db`: el bot, la página y un canal
futuro lo llaman igual (ADR 0006). Nunca registra el token, el hash, el chat ni el usuario.
"""

import datetime
import hashlib
import re
import secrets

from sqlmodel import Session

from app.models.catalog_link import MAX_QUOTES_PER_LINK, CatalogLink, Channel
from app.repositories import catalog_links as repository

LINK_LIFETIME = datetime.timedelta(hours=23)  # FR-004: cabe en la ventana de 24 h de WhatsApp
LINK_MAX_QUOTES = MAX_QUOTES_PER_LINK  # FR-012
_TOKEN_BYTES = 32  # 256 bits: no se puede adivinar (FR-003)
# Lo que produce token_urlsafe(32): 43 caracteres de base64 URL-safe, sin relleno.
_TOKEN_FORMAT = re.compile(r"[A-Za-z0-9_-]{43}")


def hash_token(token: str) -> str:
    """El SHA-256 del token en hexadecimal: lo único que se guarda."""
    return hashlib.sha256(token.encode()).hexdigest()


def issue_link(  # noqa: PLR0913  (todo por nombre: negocio, canal, chat, usuario y reloj)
    session: Session,
    *,
    business_id: int,
    channel: Channel,
    chat_ref: str,
    customer_username: str | None,
    now: datetime.datetime,
) -> str:
    """Borra los vencidos, crea un enlace que vence en 23 horas y devuelve su token.

    El token no se puede volver a obtener: solo queda su hash.
    """
    now = now.astimezone(datetime.UTC)
    repository.delete_expired(session, now=now)
    token = secrets.token_urlsafe(_TOKEN_BYTES)
    repository.save_link(
        session,
        CatalogLink(
            business_id=business_id,
            token_hash=hash_token(token),
            channel=channel,
            chat_ref=chat_ref,
            customer_username=customer_username,
            created_at=now,
            expires_at=now + LINK_LIFETIME,
        ),
    )
    return token


def resolve_link(session: Session, token: str, *, now: datetime.datetime) -> CatalogLink | None:
    """Borra los vencidos y devuelve el enlace vigente del token, o None.

    Un token vencido, inexistente o con un formato inválido devuelve lo mismo, y el borrado ocurre
    en los tres casos: no se distinguen por lo que hacen.
    """
    now = now.astimezone(datetime.UTC)
    repository.delete_expired(session, now=now)
    session.commit()
    if not _TOKEN_FORMAT.fullmatch(token):
        return None
    return repository.find_valid_link(session, hash_token(token), now=now)


def purge_expired_links(session: Session, *, now: datetime.datetime) -> int:
    """Borra los enlaces vencidos de todos los negocios y devuelve cuántos borró."""
    deleted = repository.delete_expired(session, now=now.astimezone(datetime.UTC))
    session.commit()
    return deleted
