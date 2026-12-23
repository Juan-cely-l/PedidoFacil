"""Servicio de cotización: del mensaje del cliente a un borrador con precios del catálogo.

La IA interpreta y el código calcula (principio V): los precios salen solo de
`list_quotable_items`. No importa FastAPI, Starlette, Jinja2, `app.config` ni `app.db`, para que
la ruta web y el webhook de Telegram (HU-20) llamen a las mismas funciones (RD-1, research R8).
"""

import asyncio
import datetime
import logging
import time
from dataclasses import dataclass
from typing import NamedTuple

from pydantic import BaseModel, ValidationError
from pydantic_ai import Agent
from pydantic_ai.exceptions import AgentRunError, FallbackExceptionGroup, ModelAPIError
from sqlmodel import Session

from app.models.catalog import QuotableItem
from app.models.quote import (
    MAX_QUANTITY,
    MESSAGE_MAX_LENGTH,
    AiOutcome,
    DeliveryInput,
    DeliveryMode,
    LineInput,
    LineStatus,
    Quote,
    QuoteLine,
    QuoteStatus,
    ReviewReason,
)
from app.repositories import quotes as repository
from app.services.catalog import list_quotable_items
from app.services.greetings import is_greeting
from app.services.quote_ai import (
    ExtractedLine,
    QuoteExtraction,
    render_catalog_prompt,
    resolve_delivery_date,
    resolve_delivery_time,
)

logger = logging.getLogger("pedidofacil.quotes")

# Solo la frontera con el proveedor (research.md R4): un error de programación sigue siendo un
# error. FallbackExceptionGroup va aparte porque no es un AgentRunError.
_AI_FAILURES = (TimeoutError, AgentRunError, FallbackExceptionGroup, ValidationError)


class LineDraft(BaseModel):
    """Una línea calculada por el código a partir de la extracción, antes de guardarse.

    `label` y `unit_price` salen del `QuotableItem` del catálogo; son `None` si la línea está
    «Por revisar» (data-model.md).
    """

    customer_text: str | None
    product_id: int | None
    variant_id: int | None
    quantity: int | None
    quantity_assumed: bool
    status: LineStatus
    review_reason: ReviewReason | None
    label: str | None
    unit_price: int | None


class EmptyMessageError(Exception):
    """El mensaje está vacío o solo tiene espacios: no se llama a la IA."""


class MessageTooLongError(Exception):
    """El mensaje supera el máximo de caracteres: no se llama a la IA."""


class NothingToQuoteError(Exception):
    """No hay nada cotizable en el catálogo: no se llama a la IA."""


class QuoteNotFoundError(Exception):
    """La cotización no existe."""


class ItemNotQuotableError(Exception):
    """El ítem elegido no es cotizable hoy."""


class QuoteLineNotFoundError(Exception):
    """La línea no existe o es de otra cotización."""


# Resultado del servicio del canal (PED-117, FR-008; research R1). Solo `QuoteSaved` lleva
# cotización: un saludo o un mensaje sin pedido no son errores ni guardan nada.


@dataclass(frozen=True)
class QuoteSaved:
    """El mensaje se guardó como cotización (escenarios 3 a 6)."""

    quote: Quote


@dataclass(frozen=True)
class GreetingOnly:
    """Solo un saludo: no se consultó la IA, no se guardó nada ni se pidió número (escenario 1)."""


@dataclass(frozen=True)
class NoOrder:
    """La IA respondió bien sin productos ni datos de entrega: no se guardó nada (escenario 2)."""


ChannelResult = QuoteSaved | GreetingOnly | NoOrder


def build_lines(extraction: QuoteExtraction, items: list[QuotableItem]) -> list[LineDraft]:
    """Convierte la extracción en líneas, con precios del catálogo (research.md R5).

    El precio y la etiqueta salen solo del `QuotableItem`: la extracción no tiene precios.
    """
    catalog: dict[tuple[int | None, int | None], QuotableItem] = {
        (item.product_id, item.variant_id): item for item in items
    }
    products_with_variants = {item.product_id for item in items if item.variant_id is not None}
    return [_line_from(line, catalog, products_with_variants) for line in extraction.lines]


def _line_from(
    line: ExtractedLine,
    catalog: dict[tuple[int | None, int | None], QuotableItem],
    products_with_variants: set[int],
) -> LineDraft:
    item = catalog.get((line.product_id, line.variant_id))
    if item is None:
        if line.variant_id is None and line.product_id in products_with_variants:
            return _pending_line(line, ReviewReason.FALTA_VARIANTE, product_id=line.product_id)
        # Sin ids: uno inventado violaría la llave foránea al guardar en PostgreSQL.
        return _pending_line(line, ReviewReason.NO_RECONOCIDO)
    if line.quantity is not None and not _is_valid_quantity(line.quantity):
        return _pending_line(
            line,
            ReviewReason.CANTIDAD_INVALIDA,
            product_id=item.product_id,
            variant_id=item.variant_id,
        )
    return LineDraft(
        customer_text=line.customer_text,
        product_id=item.product_id,
        variant_id=item.variant_id,
        quantity=line.quantity or 1,
        quantity_assumed=line.quantity is None,
        status=LineStatus.LISTA,
        review_reason=None,
        label=item.label,
        unit_price=item.unit_price,
    )


def _pending_line(
    line: ExtractedLine,
    reason: ReviewReason,
    *,
    product_id: int | None = None,
    variant_id: int | None = None,
) -> LineDraft:
    """Línea «Por revisar»: el texto del cliente, su motivo y nunca un precio (research.md R5)."""
    valid_quantity = line.quantity is not None and _is_valid_quantity(line.quantity)
    return LineDraft(
        customer_text=line.customer_text,
        product_id=product_id,
        variant_id=variant_id,
        quantity=line.quantity if valid_quantity else None,
        quantity_assumed=False,
        status=LineStatus.POR_REVISAR,
        review_reason=reason,
        label=None,
        unit_price=None,
    )


def _is_valid_quantity(quantity: int) -> bool:
    return 1 <= quantity <= MAX_QUANTITY


async def quote_message(  # noqa: PLR0913  (contrato: today y now se inyectan para las pruebas)
    session: Session,
    message: str,
    *,
    business_id: int,
    extractor: Agent[None, QuoteExtraction] | None,
    timeout_seconds: float,
    today: datetime.date,
    now: datetime.datetime,
) -> Quote:
    """Cotiza el mensaje y guarda el borrador (contracts/quote-service.md).

    Las validaciones van **antes** de llamar a la IA: un mensaje vacío, demasiado largo o un
    catálogo sin nada cotizable no gastan ninguna petición del proveedor (HU-20).

    Si la IA está desactivada, tarda o falla, guarda igual el borrador, sin líneas (research R4).
    Es la entrada de la web: guarda siempre, aunque el mensaje sea un saludo (PED-117, FR-006).
    """
    text, items = _prepare(session, message, business_id=business_id)
    answer = await _ask_ai(extractor, items, text, timeout_seconds)
    return _save_quote(session, text, items, answer, business_id=business_id, today=today, now=now)


async def quote_channel_message(  # noqa: PLR0913  (misma firma que quote_message)
    session: Session,
    message: str,
    *,
    business_id: int,
    extractor: Agent[None, QuoteExtraction] | None,
    timeout_seconds: float,
    today: datetime.date,
    now: datetime.datetime,
) -> ChannelResult:
    """Cotiza un mensaje que llegó por un canal y descarta los que no son pedidos (PED-117).

    Telegram hoy y WhatsApp después: la regla vive aquí y no en el adaptador (FR-005). El orden
    es el de research R4: vacío o largo, catálogo, saludo, IA, decisión y, solo si se guarda,
    el número (FR-003). Un saludo no consulta la IA (FR-002); con la IA caída se guarda (FR-004).
    """
    text, items = _prepare(session, message, business_id=business_id)
    if is_greeting(text):
        _log_discard("saludo")
        return GreetingOnly()
    answer = await _ask_ai(extractor, items, text, timeout_seconds)
    extraction = answer.extraction
    if answer.outcome is AiOutcome.OK and not extraction.lines and not _found_delivery(extraction):
        _log_discard("sin_pedido")
        return NoOrder()
    return QuoteSaved(
        _save_quote(session, text, items, answer, business_id=business_id, today=today, now=now)
    )


class _AiAnswer(NamedTuple):
    """Lo que dejó la consulta a la IA: el resultado, la extracción y la duración."""

    outcome: AiOutcome
    extraction: QuoteExtraction
    duration_ms: int | None


def _prepare(session: Session, message: str, *, business_id: int) -> tuple[str, list[QuotableItem]]:
    """Valida el mensaje y lee el catálogo, antes de llamar a la IA (HU-20)."""
    text = message.strip()
    if not text:
        raise EmptyMessageError
    if len(text) > MESSAGE_MAX_LENGTH:
        raise MessageTooLongError
    # Una sola lectura del catálogo: la misma lista arma el mensaje a la IA y valida su salida.
    items = list_quotable_items(session, business_id=business_id)
    if not items:
        raise NothingToQuoteError
    return text, items


async def _ask_ai(
    extractor: Agent[None, QuoteExtraction] | None,
    items: list[QuotableItem],
    text: str,
    timeout_seconds: float,
) -> _AiAnswer:
    """Consulta la IA; sin extractor, la IA está desactivada (research R12)."""
    if extractor is None:
        return _AiAnswer(AiOutcome.DISABLED, QuoteExtraction(), None)
    prompt = render_catalog_prompt(items, text)
    return _AiAnswer(*await _consult_ai(extractor, prompt, timeout_seconds))


def _found_delivery(extraction: QuoteExtraction) -> bool:
    """`True` si la IA encontró fecha, hora, modalidad o dirección, aunque no se pueda
    interpretar (FR-007, research R5)."""
    return (
        extraction.delivery_date is not None
        or bool((extraction.delivery_time or "").strip())
        or extraction.delivery_mode is not None
        or bool((extraction.delivery_address or "").strip())
    )


def _log_discard(reason: str) -> None:
    # Solo el motivo: nunca el mensaje, el chat ni el usuario (principio VI, research R6).
    logger.info("Mensaje descartado: motivo=%s", reason)


def _save_quote(  # noqa: PLR0913  (el negocio y el reloj van por nombre)
    session: Session,
    text: str,
    items: list[QuotableItem],
    answer: _AiAnswer,
    *,
    business_id: int,
    today: datetime.date,
    now: datetime.datetime,
) -> Quote:
    """Arma y guarda la cotización. Es el único lugar que pide el número (FR-003)."""
    outcome, extraction, duration_ms = answer
    delivery_date, date_needs_review = resolve_delivery_date(extraction.delivery_date, today)
    delivery_time, time_needs_review = resolve_delivery_time(extraction.delivery_time)
    delivery_address = (extraction.delivery_address or "").strip() or None
    delivery_mode: str | None = extraction.delivery_mode
    # Una dirección sin modalidad: se supone domicilio y el dueño lo confirma (data-model.md).
    mode_needs_review = delivery_address is not None and delivery_mode is None
    if mode_needs_review:
        delivery_mode = DeliveryMode.DOMICILIO
    quote = Quote(
        business_id=business_id,
        # En la misma transacción que guarda la cotización: si guardar falla, el rollback
        # deshace también el incremento del contador (research R4).
        number=repository.next_quote_number(session, business_id=business_id),
        status=QuoteStatus.BORRADOR,
        customer_message=text,
        created_at=now,
        ai_outcome=outcome,
        ai_duration_ms=duration_ms,
        delivery_date=delivery_date,
        delivery_date_needs_review=date_needs_review,
        delivery_time=delivery_time,
        delivery_time_needs_review=time_needs_review,
        delivery_mode=delivery_mode,
        delivery_mode_needs_review=mode_needs_review,
        delivery_address=delivery_address,
        lines=[
            QuoteLine(business_id=business_id, position=position, **draft.model_dump())
            for position, draft in enumerate(build_lines(extraction, items), start=1)
        ],
    )
    saved = repository.save_quote(session, quote)
    if outcome is AiOutcome.OK:
        # Solo conteos: nunca el mensaje, la dirección ni lo que respondió la IA (R11).
        logger.info(
            "Cotización guardada: cotización=%s resultado=%s duración=%s ms líneas=%s "
            "por revisar=%s",
            saved.id,
            outcome.value,
            duration_ms,
            len(saved.lines),
            pending_count(saved),
        )
    return saved


async def _consult_ai(
    extractor: Agent[None, QuoteExtraction], prompt: str, timeout_seconds: float
) -> tuple[AiOutcome, QuoteExtraction, int]:
    """Consulta la IA con un solo reloj y traduce sus fallas a un resultado (R3 y R4)."""
    started = time.monotonic()
    try:
        async with asyncio.timeout(timeout_seconds):
            result = await extractor.run(prompt)
    except _AI_FAILURES as error:
        outcome, duration_ms = _failure_outcome(error), _elapsed_ms(started)
        # El tipo y nada más: str(error) y la traza pueden repetir el mensaje del cliente (R11).
        logger.warning(
            "Falla de la IA: resultado=%s error=%s duración=%s ms",
            outcome.value,
            type(error).__name__,
            duration_ms,
        )
        return outcome, QuoteExtraction(), duration_ms
    return AiOutcome.OK, result.output, _elapsed_ms(started)


def _failure_outcome(error: BaseException) -> AiOutcome:
    if isinstance(error, TimeoutError):
        return AiOutcome.TIMEOUT
    # El grupo del respaldo solo junta errores HTTP: es lo único que activa el respaldo (R3).
    if isinstance(error, ModelAPIError | FallbackExceptionGroup):
        return AiOutcome.PROVIDER_ERROR
    return AiOutcome.INVALID_OUTPUT


def _elapsed_ms(started: float) -> int:
    return round((time.monotonic() - started) * 1000)


def get_quote(session: Session, quote_number: int, *, business_id: int) -> Quote:
    """Devuelve la cotización n.º `quote_number` del negocio, con sus líneas.

    Una cotización de otro negocio responde igual que una inexistente (FR-013).
    """
    quote = repository.get_quote_by_number(session, quote_number, business_id=business_id)
    if quote is None:
        raise QuoteNotFoundError
    return quote


def list_quotes(session: Session, *, business_id: int) -> list[Quote]:
    """Cotizaciones del negocio, de la más reciente a la más antigua."""
    return repository.list_quotes(session, business_id=business_id)


def line_subtotal(line: QuoteLine) -> int | None:
    """Precio unitario por cantidad, en pesos enteros; `None` si la línea no tiene precio."""
    if line.status != LineStatus.LISTA or line.unit_price is None or line.quantity is None:
        return None
    return line.unit_price * line.quantity


def quote_total(quote: Quote) -> int:
    """Suma, en pesos enteros, los subtotales de las líneas listas.

    Las líneas «Por revisar» no tienen precio y no suman (FR-010).
    """
    return sum(subtotal for line in quote.lines if (subtotal := line_subtotal(line)) is not None)


def has_delivery_data(quote: Quote) -> bool:
    """`True` si la cotización guardada tiene algún dato de entrega, aunque sea por revisar
    (FR-007).

    Cuentan las marcas de fecha y hora: un valor que no se pudo interpretar se guarda como `None`
    con su marca (research R5).
    """
    return (
        quote.delivery_date is not None
        or quote.delivery_time is not None
        or quote.delivery_mode is not None
        or quote.delivery_address is not None
        or quote.delivery_date_needs_review
        or quote.delivery_time_needs_review
    )


def pending_count(quote: Quote) -> int:
    """Número de líneas «Por revisar»."""
    return sum(1 for line in quote.lines if line.status == LineStatus.POR_REVISAR)


def add_line(
    session: Session, quote_number: int, data: LineInput, *, business_id: int
) -> QuoteLine:
    """Agrega a mano una línea lista, con la etiqueta y el precio vigentes del catálogo del
    negocio."""
    quote = get_quote(session, quote_number, business_id=business_id)
    item = _quotable(session, data.item, business_id=business_id)
    line = QuoteLine(
        business_id=business_id,
        quote_id=_saved_id(quote.id),
        position=max((line.position for line in quote.lines), default=0) + 1,
        status=LineStatus.LISTA,
        product_id=item.product_id,
        variant_id=item.variant_id,
        label=item.label,
        unit_price=item.unit_price,
        quantity=data.quantity,
    )
    return repository.save_line(session, line)


def item_key(item: QuotableItem) -> str:
    """Referencia de un ítem en `LineInput.item`: «producto» o «producto:variante»."""
    return (
        f"{item.product_id}" if item.variant_id is None else f"{item.product_id}:{item.variant_id}"
    )


def update_line(
    session: Session, quote_number: int, line_id: int, data: LineInput, *, business_id: int
) -> QuoteLine:
    """Cambia el ítem o la cantidad de una línea; el precio sale del catálogo (R9).

    Con el mismo ítem, solo cambia la cantidad y la línea conserva su precio (FR-015), aunque el
    catálogo haya cambiado o el ítem ya no se venda. Con otro ítem, o al resolver una línea
    «Por revisar», copia la etiqueta y el precio vigentes. Guardar confirma la cantidad.
    """
    line = _line_of(get_quote(session, quote_number, business_id=business_id), line_id)
    same_item = line.status == LineStatus.LISTA and data.item == _line_key(line)
    if not same_item:
        item = _quotable(session, data.item, business_id=business_id)
        line.status = LineStatus.LISTA
        line.review_reason = None
        line.product_id, line.variant_id = item.product_id, item.variant_id
        line.label, line.unit_price = item.label, item.unit_price
    line.quantity = data.quantity
    line.quantity_assumed = False
    return repository.save_line(session, line)


def remove_line(session: Session, quote_number: int, line_id: int, *, business_id: int) -> None:
    """Quita una línea de la cotización. Las demás conservan su posición."""
    quote = get_quote(session, quote_number, business_id=business_id)
    repository.delete_line(session, _line_of(quote, line_id))


def update_delivery(
    session: Session, quote_number: int, data: DeliveryInput, *, business_id: int
) -> Quote:
    """Guarda la entrega que corrigió el dueño y quita las tres marcas «por confirmar»."""
    quote = get_quote(session, quote_number, business_id=business_id)
    quote.delivery_date, quote.delivery_time = data.parsed_date, data.parsed_time
    quote.delivery_mode, quote.delivery_address = data.parsed_mode, data.parsed_address
    quote.delivery_date_needs_review = False
    quote.delivery_time_needs_review = False
    quote.delivery_mode_needs_review = False
    return repository.save_quote(session, quote)


def _saved_id(value: int | None) -> int:
    """Id de un registro leído de la base (siempre lo tiene)."""
    if value is None:  # pragma: no cover - imposible en una cotización guardada
        raise ValueError("registro sin id")
    return value


def _line_of(quote: Quote, line_id: int) -> QuoteLine:
    line = next((line for line in quote.lines if line.id == line_id), None)
    if line is None:
        raise QuoteLineNotFoundError
    return line


def _quotable(session: Session, key: str, *, business_id: int) -> QuotableItem:
    """Ítem cotizable del negocio; uno de otro negocio no es cotizable (FR-014)."""
    items = list_quotable_items(session, business_id=business_id)
    item = next((i for i in items if item_key(i) == key), None)
    if item is None:
        raise ItemNotQuotableError
    return item


def _line_key(line: QuoteLine) -> str:
    """La referencia del ítem de una línea lista, que siempre tiene producto (CHECK de la tabla)."""
    if line.variant_id is None:
        return f"{line.product_id}"
    return f"{line.product_id}:{line.variant_id}"
