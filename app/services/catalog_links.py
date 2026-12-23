"""Enlaces del catálogo: emitir, resolver y borrar los vencidos (PED-118, research R1).

Contrato: specs/007-catalogo-con-fotos/contracts/catalog-links.md. Solo se guarda el SHA-256 del
token, nunca el token. Un enlace vencido, inexistente o con un formato inválido es indistinguible
(None), y al vencer se borra la fila entera, con el chat y el @usuario (FR-005), sin cron: en cada
emisión, en cada apertura y al arrancar la aplicación.

No importa FastAPI, Starlette, Jinja2, `app.config` ni `app.db`: el bot, la página y un canal
futuro lo llaman igual (ADR 0006). Nunca registra el token, el hash, el chat ni el usuario.
"""

import datetime

from sqlmodel import Session

from app.models.catalog_link import MAX_QUOTES_PER_LINK, CatalogLink, Channel

LINK_LIFETIME = datetime.timedelta(hours=23)  # FR-004: cabe en la ventana de 24 h de WhatsApp
LINK_MAX_QUOTES = MAX_QUOTES_PER_LINK  # FR-012


def hash_token(token: str) -> str:
    """El SHA-256 del token en hexadecimal: lo único que se guarda."""
    raise NotImplementedError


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
    raise NotImplementedError


def resolve_link(session: Session, token: str, *, now: datetime.datetime) -> CatalogLink | None:
    """Borra los vencidos y devuelve el enlace vigente del token, o None."""
    raise NotImplementedError


def purge_expired_links(session: Session, *, now: datetime.datetime) -> int:
    """Borra los enlaces vencidos de todos los negocios y devuelve cuántos borró."""
    raise NotImplementedError
