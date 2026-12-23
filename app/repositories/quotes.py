"""Consultas y persistencia de cotizaciones."""

from sqlalchemy import update
from sqlmodel import Session, col, select

from app.models.business import Business
from app.models.quote import Quote, QuoteLine


def save_quote(session: Session, quote: Quote) -> Quote:
    """Guarda la cotización con sus líneas en una transacción y la devuelve con su id."""
    session.add(quote)
    session.commit()
    session.refresh(quote)
    return quote


def next_quote_number(session: Session, *, business_id: int) -> int:
    """Siguiente número de cotización del negocio (PED-112, FR-005, research R4).

    Una sola instrucción atómica sobre la fila del negocio, nunca leer y después escribir:
    entre la lectura y la escritura otra transacción podría leer el mismo valor. En PostgreSQL
    el UPDATE bloquea la fila hasta el commit, así que dos cotizaciones simultáneas del mismo
    negocio se serializan.

    No confirma: lo hace `save_quote`, en la misma transacción que guarda la cotización, para
    que un fallo al guardar deshaga también el incremento.
    """
    statement = (
        update(Business)
        .where(col(Business.id) == business_id)
        .values(last_quote_number=col(Business.last_quote_number) + 1)
        .returning(col(Business.last_quote_number))
    )
    number: int = session.connection().execute(statement).scalar_one()
    return number


def get_quote_by_number(session: Session, quote_number: int, *, business_id: int) -> Quote | None:
    """Busca una cotización por su número dentro del negocio (FR-005); sus líneas se cargan en
    orden de posición. Una de otro negocio no se encuentra (FR-013)."""
    statement = select(Quote).where(
        col(Quote.business_id) == business_id, col(Quote.number) == quote_number
    )
    return session.exec(statement).first()


def list_quotes(session: Session, *, business_id: int) -> list[Quote]:
    """Cotizaciones del negocio, de la más reciente a la más antigua."""
    statement = (
        select(Quote)
        .where(col(Quote.business_id) == business_id)
        .order_by(col(Quote.created_at).desc(), col(Quote.id).desc())
    )
    return list(session.exec(statement).all())


def delete_line(session: Session, line: QuoteLine) -> None:
    """Borra una línea en su propia transacción."""
    session.delete(line)
    session.commit()


def save_line(session: Session, line: QuoteLine) -> QuoteLine:
    """Guarda una línea en su propia transacción y la devuelve con su id."""
    session.add(line)
    session.commit()
    session.refresh(line)
    return line


def find_quote_by_order_key(session: Session, order_key: str, *, business_id: int) -> Quote | None:
    """La cotización del catálogo con ese `order_key` en el negocio, con sus líneas (FR-011)."""
    statement = select(Quote).where(
        col(Quote.business_id) == business_id, col(Quote.order_key) == order_key
    )
    quote = session.exec(statement).first()
    if quote is not None:
        _ = quote.lines  # cargadas antes de devolverla
    return quote
