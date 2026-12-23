"""Servicio de cotización: `quote_message`, totales y lista (contracts/quote-service.md).

El modelo es siempre un `FunctionModel` (constitución II). Los precios esperados salen del
catálogo de referencia, nunca de la extracción simulada, que no puede traerlos (principio V).
"""

import asyncio
import datetime
import logging
import time
from collections.abc import Callable
from typing import Any

import pytest
from pydantic import ValidationError
from pydantic_ai import Agent
from pydantic_ai.exceptions import (
    ContentFilterError,
    ModelAPIError,
    ModelHTTPError,
    ModelRequestTimeout,
    ModelTimeoutError,
    UnexpectedModelBehavior,
    UsageLimitExceeded,
)
from pydantic_ai.models.fallback import FallbackModel
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.models.business import Business
from app.models.catalog import Product, ProductInput, ProductVariant
from app.models.quote import (
    AiOutcome,
    DeliveryInput,
    LineInput,
    LineStatus,
    Quote,
    QuoteStatus,
    ReviewReason,
)
from app.repositories import quotes as quotes_repository
from app.services import catalog, quotes
from app.services.greetings import GREETING_PHRASES
from app.services.quote_ai import QuoteExtraction
from tests.banco_mensajes import MENSAJES
from tests.doubles import (
    BOTH_WAYS,
    EMPTY_EXTRACTION,
    BusinessFixture,
    ReferenceCatalog,
    ScriptedModel,
    TwoBusinesses,
    add_business,
    extraction_model,
    failing_model,
    line_payload,
    quote_agent,
    raising_model,
    seed_reference_catalog,
    slow_model,
    take_quote_number,
)

TODAY = datetime.date(2026, 11, 18)  # miércoles
NOW = datetime.datetime(2026, 11, 18, 20, 0, tzinfo=datetime.UTC)


@pytest.fixture
def ref(session: Session) -> ReferenceCatalog:
    return seed_reference_catalog(session)


def _quote(
    session: Session,
    message: str,
    model: ScriptedModel,
    *,
    now: datetime.datetime = NOW,
    business_id: int = 1,
) -> Quote:
    return asyncio.run(
        quotes.quote_message(
            session,
            message,
            extractor=quote_agent(model),
            timeout_seconds=10,
            today=TODAY,
            now=now,
            business_id=business_id,
        )
    )


def _model(*lines: dict[str, object], **delivery: object) -> ScriptedModel:
    return extraction_model({**EMPTY_EXTRACTION, **delivery, "lines": list(lines)})


def _two_products(ref: ReferenceCatalog) -> ScriptedModel:
    return _model(
        line_payload(ref.torta_id, ref.mediana_id, 2, "dos tortas medianas"),
        line_payload(ref.cafe_id, None, 1, "un cafe"),
    )


def _naive(value: datetime.datetime) -> datetime.datetime:
    # SQLite no guarda la zona horaria; PostgreSQL sí. Se compara el instante en UTC.
    if value.tzinfo is None:
        return value
    return value.astimezone(datetime.UTC).replace(tzinfo=None)


# Camino feliz


def test_un_mensaje_con_dos_productos_queda_guardado_como_borrador(
    session: Session, ref: ReferenceCatalog
) -> None:
    quote = _quote(session, "  dos tortas medianas y un cafe  ", _two_products(ref))

    assert quote.id is not None
    assert quote.status == QuoteStatus.BORRADOR
    assert quote.ai_outcome == AiOutcome.OK
    assert quote.ai_duration_ms is not None
    assert quote.ai_duration_ms >= 0
    assert quote.customer_message == "dos tortas medianas y un cafe"
    assert _naive(quote.created_at) == NOW.replace(tzinfo=None)
    assert [line.position for line in quote.lines] == [1, 2]
    assert all(line.status == LineStatus.LISTA for line in quote.lines)
    assert quotes.pending_count(quote) == 0


def test_la_cotizacion_guardada_se_puede_volver_a_leer(
    session: Session, ref: ReferenceCatalog
) -> None:
    quote = _quote(session, "dos tortas medianas y un cafe", _two_products(ref))
    assert quote.id is not None

    stored = quotes.get_quote(session, quote.number, business_id=1)

    assert [line.label for line in stored.lines] == [
        "Torta de chocolate — Tamaño: Mediana",
        "Café",
    ]


def test_una_cotizacion_inexistente_no_se_encuentra(session: Session) -> None:
    with pytest.raises(quotes.QuoteNotFoundError):
        quotes.get_quote(session, 999, business_id=1)


# Precios y totales (SC-003): del catálogo y en enteros


def test_los_precios_salen_del_catalogo_y_el_total_es_un_entero(
    session: Session, ref: ReferenceCatalog
) -> None:
    quote = _quote(session, "dos tortas medianas y un cafe", _two_products(ref))

    assert [line.unit_price for line in quote.lines] == [45000, 3500]
    total = quotes.quote_total(quote)
    assert total == 45000 * 2 + 3500 * 1 == 93500
    assert type(total) is int


def test_r10_el_precio_del_mensaje_no_llega_a_la_linea_ni_el_del_catalogo_a_la_ia(
    session: Session, ref: ReferenceCatalog
) -> None:
    caso = next(caso for caso in MENSAJES if caso.id == "R10")  # «estaba en 40 mil»
    model = _model(line_payload(ref.torta_id, ref.mediana_id, 1, caso.texto))

    quote = _quote(session, caso.texto, model)

    (line,) = quote.lines
    assert line.unit_price == 45000
    assert quotes.quote_total(quote) == 45000
    # La IA ve el mensaje tal cual, pero nunca los precios del catálogo.
    assert "40 mil" in model.user_prompt
    assert "45000" not in model.user_prompt
    assert "45.000" not in model.user_prompt


def test_la_ia_recibe_el_catalogo_vigente_con_sus_ids(
    session: Session, ref: ReferenceCatalog
) -> None:
    model = _two_products(ref)

    _quote(session, "dos tortas medianas y un cafe", model)

    prompt = model.user_prompt
    for identifier in (ref.torta_id, ref.mediana_id, ref.grande_id, ref.cafe_id):
        assert str(identifier) in prompt
    assert "Torta de chocolate" in prompt
    assert "Café" in prompt


# Entrega


def test_la_entrega_se_extrae_y_la_fecha_y_la_hora_las_convierte_el_codigo(
    session: Session, ref: ReferenceCatalog
) -> None:
    model = _model(
        line_payload(ref.cafe_id, None, 1),
        delivery_date={"kind": "weekday", "weekday": 5},
        delivery_time="a las 3 de la tarde",
        delivery_mode="recoger",
    )

    quote = _quote(session, "un cafe para recoger el sabado a las 3 de la tarde", model)

    assert quote.delivery_date == datetime.date(2026, 11, 21)
    assert quote.delivery_date_needs_review is False
    assert quote.delivery_time == datetime.time(15, 0)
    assert quote.delivery_time_needs_review is False
    assert quote.delivery_mode == "recoger"


def test_una_hora_sin_manana_ni_tarde_se_toma_como_tarde_y_se_marca(
    session: Session, ref: ReferenceCatalog
) -> None:
    model = _model(line_payload(ref.cafe_id, None, 1), delivery_time="a las 3")

    quote = _quote(session, "un cafe a las 3", model)

    assert quote.delivery_time == datetime.time(15, 0)
    assert quote.delivery_time_needs_review is True


def test_una_hora_mal_escrita_no_manda_la_cotizacion_al_camino_manual(
    session: Session, ref: ReferenceCatalog
) -> None:
    model = _model(line_payload(ref.cafe_id, None, 1), delivery_time="9:00")

    quote = _quote(session, "un cafe a las 9:00", model)

    assert quote.ai_outcome == AiOutcome.OK
    assert len(quote.lines) == 1
    assert quote.delivery_time == datetime.time(9, 0)


def test_la_direccion_a_domicilio_se_guarda(session: Session, ref: ReferenceCatalog) -> None:
    model = _model(
        line_payload(ref.cafe_id, None, 1),
        delivery_mode="domicilio",
        delivery_address="Calle 10 # 5-20",
    )

    quote = _quote(session, "un cafe a domicilio en la calle 10 # 5-20", model)

    assert quote.delivery_mode == "domicilio"
    assert quote.delivery_address == "Calle 10 # 5-20"
    assert quote.delivery_mode_needs_review is False


def test_sin_datos_de_entrega_todo_queda_vacio_y_sin_marcas(
    session: Session, ref: ReferenceCatalog
) -> None:
    quote = _quote(session, "un cafe", _model(line_payload(ref.cafe_id, None, 1)))

    assert quote.delivery_date is None
    assert quote.delivery_time is None
    assert quote.delivery_mode is None
    assert quote.delivery_address is None
    assert not quote.delivery_date_needs_review
    assert not quote.delivery_time_needs_review
    assert not quote.delivery_mode_needs_review


# Errores de dominio: se lanzan antes de llamar a la IA


@pytest.mark.parametrize("message", ["", "   ", "\n\t"])
def test_un_mensaje_vacio_se_rechaza_sin_llamar_a_la_ia(
    session: Session, ref: ReferenceCatalog, message: str
) -> None:
    model = _two_products(ref)

    with pytest.raises(quotes.EmptyMessageError):
        _quote(session, message, model)

    assert model.calls == 0


def test_un_mensaje_de_mas_de_2000_caracteres_se_rechaza_sin_llamar_a_la_ia(
    session: Session, ref: ReferenceCatalog
) -> None:
    model = _two_products(ref)

    with pytest.raises(quotes.MessageTooLongError):
        _quote(session, "x" * 2001, model)

    assert model.calls == 0


def test_un_mensaje_de_2000_caracteres_se_cotiza(session: Session, ref: ReferenceCatalog) -> None:
    model = _two_products(ref)

    _quote(session, "x" * 2000, model)

    assert model.calls == 1


def test_sin_nada_cotizable_se_rechaza_sin_llamar_a_la_ia(session: Session) -> None:
    model = _model()

    with pytest.raises(quotes.NothingToQuoteError):
        _quote(session, "una torta", model)

    assert model.calls == 0


# Lista


def test_la_lista_va_de_la_cotizacion_mas_reciente_a_la_mas_antigua(
    session: Session, ref: ReferenceCatalog
) -> None:
    first = _quote(session, "un cafe", _model(line_payload(ref.cafe_id, None, 1)))
    second = _quote(
        session,
        "otro cafe",
        _model(line_payload(ref.cafe_id, None, 1)),
        now=NOW + datetime.timedelta(minutes=5),
    )

    assert [quote.id for quote in quotes.list_quotes(session, business_id=1)] == [
        second.id,
        first.id,
    ]


# Historia 2: lo que queda por revisar


def test_un_valido_un_inexistente_y_uno_sin_variante_solo_suma_el_valido(
    session: Session, ref: ReferenceCatalog
) -> None:
    model = _model(
        line_payload(ref.cafe_id, None, 2, "dos cafes"),
        line_payload(9999, None, 12, "una docena de empanadas"),
        line_payload(ref.torta_id, None, 1, "una torta de chocolate"),
    )

    quote = _quote(session, "dos cafes, una docena de empanadas y una torta de chocolate", model)

    assert [
        (line.customer_text, line.status, line.review_reason, line.product_id, line.unit_price)
        for line in quote.lines
    ] == [
        ("dos cafes", LineStatus.LISTA, None, ref.cafe_id, 3500),
        ("una docena de empanadas", "por_revisar", ReviewReason.NO_RECONOCIDO, None, None),
        ("una torta de chocolate", "por_revisar", ReviewReason.FALTA_VARIANTE, ref.torta_id, None),
    ]
    assert quote.ai_outcome == AiOutcome.OK
    assert quotes.pending_count(quote) == 2
    assert quotes.quote_total(quote) == 7000


def test_lo_guardado_por_revisar_no_viola_llaves_foraneas(
    session: Session, ref: ReferenceCatalog
) -> None:
    model = _model(
        line_payload(9999, None, 1, "algo inventado"),
        line_payload(ref.torta_id, 9999, 1, "una variante inventada"),
    )

    quote = _quote(session, "algo inventado", model)

    assert quotes.pending_count(quote) == 2
    # SQLite no aplica las FK al guardar y PostgreSQL sí: se le pide a SQLite que las revise.
    assert session.connection().exec_driver_sql("PRAGMA foreign_key_check").all() == []


def test_si_no_se_reconoce_nada_se_guarda_el_borrador_con_total_0(
    session: Session, ref: ReferenceCatalog
) -> None:
    model = _model(
        line_payload(None, None, 15, "gorras bordadas"),
        line_payload(None, None, None, "una empanada"),
    )

    quote = _quote(session, "gorras bordadas y una empanada", model)

    assert quote.id is not None
    assert quote.status == QuoteStatus.BORRADOR
    assert all(line.status == LineStatus.POR_REVISAR for line in quote.lines)
    assert quotes.pending_count(quote) == 2
    assert quotes.quote_total(quote) == 0


def test_un_producto_y_una_variante_desactivados_no_reciben_precio(
    session: Session, ref: ReferenceCatalog
) -> None:
    cafe = session.get(Product, ref.cafe_id)
    grande = session.get(ProductVariant, ref.grande_id)
    assert cafe is not None
    assert grande is not None
    cafe.is_active = grande.is_active = False
    session.add_all([cafe, grande])
    session.commit()
    model = _model(
        line_payload(ref.cafe_id, None, 1, "un cafe"),
        line_payload(ref.torta_id, ref.grande_id, 1, "una torta grande"),
    )

    quote = _quote(session, "un cafe y una torta grande", model)

    assert [(line.review_reason, line.product_id, line.unit_price) for line in quote.lines] == [
        (ReviewReason.NO_RECONOCIDO, None, None),
        (ReviewReason.NO_RECONOCIDO, None, None),
    ]


@pytest.mark.parametrize("quantity", [0, 1000])
def test_una_cantidad_fuera_de_rango_se_guarda_por_revisar_sin_fallar(
    session: Session, ref: ReferenceCatalog, quantity: int
) -> None:
    quote = _quote(session, "muchos cafes", _model(line_payload(ref.cafe_id, None, quantity)))

    (line,) = quote.lines
    assert (line.review_reason, line.quantity) == (ReviewReason.CANTIDAD_INVALIDA, None)
    assert quotes.quote_total(quote) == 0


def test_r09_un_mensaje_que_no_es_un_pedido_se_guarda_sin_lineas_ni_pendientes(
    session: Session, ref: ReferenceCatalog
) -> None:
    caso = next(caso for caso in MENSAJES if caso.id == "R09")

    quote = _quote(session, caso.texto, _model())

    assert quote.ai_outcome == AiOutcome.OK
    assert quote.lines == []
    assert quotes.pending_count(quote) == 0
    assert quotes.quote_total(quote) == 0


def test_una_fecha_que_no_se_puede_resolver_queda_vacia_y_marcada(
    session: Session, ref: ReferenceCatalog
) -> None:
    message = "un cafe a fin de mes, si se puede"
    model = _model(line_payload(ref.cafe_id, None, 1), delivery_date={"kind": "unknown"})

    quote = _quote(session, message, model)

    assert quote.delivery_date is None
    assert quote.delivery_date_needs_review is True
    assert quote.customer_message == message


def test_una_direccion_sin_modalidad_asume_domicilio_y_lo_marca(
    session: Session, ref: ReferenceCatalog
) -> None:
    model = _model(line_payload(ref.cafe_id, None, 1), delivery_address="Calle 10 # 5-20")

    quote = _quote(session, "un cafe para la calle 10 # 5-20", model)

    assert quote.delivery_mode == "domicilio"
    assert quote.delivery_mode_needs_review is True


def test_una_direccion_vacia_no_asume_domicilio(session: Session, ref: ReferenceCatalog) -> None:
    model = _model(line_payload(ref.cafe_id, None, 1), delivery_address="")

    quote = _quote(session, "un cafe", model)

    assert quote.delivery_mode is None
    assert quote.delivery_mode_needs_review is False


def test_una_direccion_con_recoger_respeta_lo_que_dijo_el_cliente(
    session: Session, ref: ReferenceCatalog
) -> None:
    model = _model(
        line_payload(ref.cafe_id, None, 1),
        delivery_mode="recoger",
        delivery_address="Calle 10 # 5-20",
    )

    quote = _quote(session, "un cafe, lo recojo", model)

    assert quote.delivery_mode == "recoger"
    assert quote.delivery_mode_needs_review is False


# Historia 3: el camino manual (research R3 y R4, SC-002)

MESSAGE = "un cafe pa mañana"


def _cotizar(
    session: Session, extractor: Agent[None, QuoteExtraction] | None, timeout: float = 10
) -> Quote:
    return asyncio.run(
        quotes.quote_message(
            session,
            MESSAGE,
            extractor=extractor,
            timeout_seconds=timeout,
            today=TODAY,
            now=NOW,
            business_id=1,
        )
    )


def _assert_manual_draft(quote: Quote, outcome: AiOutcome) -> None:
    assert quote.id is not None
    assert quote.status == QuoteStatus.BORRADOR
    assert quote.ai_outcome == outcome
    assert quote.customer_message == MESSAGE
    assert quote.lines == []
    assert quotes.quote_total(quote) == 0
    assert quote.delivery_date is None
    assert quote.delivery_time is None
    assert quote.delivery_mode is None
    assert quote.delivery_address is None


def test_si_la_ia_tarda_se_corta_a_tiempo_y_queda_el_borrador_manual(
    session: Session, ref: ReferenceCatalog
) -> None:
    started = time.monotonic()

    quote = _cotizar(session, quote_agent(slow_model(1)), timeout=0.05)

    assert time.monotonic() - started < 0.5
    _assert_manual_draft(quote, AiOutcome.TIMEOUT)
    assert quote.ai_duration_ms is not None


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(ModelHTTPError(503, "modelo-falso"), id="503_saturado"),
        pytest.param(ModelHTTPError(429, "modelo-falso"), id="429_cuota"),
        pytest.param(ModelHTTPError(401, "modelo-falso"), id="401_clave"),
        pytest.param(ModelAPIError("modelo-falso", "sin red"), id="red"),
        pytest.param(ModelTimeoutError("modelo-falso", "lectura"), id="lectura_http"),
        pytest.param(ModelRequestTimeout("modelo-falso", 10), id="request_timeout"),
    ],
)
def test_un_error_del_proveedor_deja_el_borrador_manual(
    session: Session, ref: ReferenceCatalog, error: Exception
) -> None:
    quote = _cotizar(session, quote_agent(raising_model(error)))

    _assert_manual_draft(quote, AiOutcome.PROVIDER_ERROR)
    assert quote.ai_duration_ms is not None


def _validation_error() -> ValidationError:
    with pytest.raises(ValidationError) as caught:
        QuoteExtraction.model_validate({"lines": "no es una lista"})
    return caught.value


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(UnexpectedModelBehavior("respuesta rara"), id="inesperada"),
        pytest.param(ContentFilterError("filtrada"), id="filtro_de_contenido"),
        pytest.param(UsageLimitExceeded("limite"), id="otro_agent_run_error"),
        pytest.param(_validation_error(), id="validation_error"),
    ],
)
def test_una_respuesta_inutilizable_deja_el_borrador_manual(
    session: Session, ref: ReferenceCatalog, error: Exception
) -> None:
    quote = _cotizar(session, quote_agent(raising_model(error)))

    _assert_manual_draft(quote, AiOutcome.INVALID_OUTPUT)


@pytest.mark.parametrize(
    "invalid",
    [
        pytest.param({"price": 0}, id="precio_cero"),
        pytest.param({"unit_price": 1000}, id="precio_unitario"),
        pytest.param({"quantity": "muchas"}, id="tipo_invalido"),
    ],
)
def test_una_salida_invalida_no_deja_precios_ni_lineas_parciales(
    session: Session, ref: ReferenceCatalog, invalid: dict[str, object]
) -> None:
    valid_line = line_payload(ref.cafe_id, None, 1)
    model = _model(valid_line, {**line_payload(ref.torta_id, ref.mediana_id, 1), **invalid})

    quote = _cotizar(session, quote_agent(model))

    _assert_manual_draft(quote, AiOutcome.INVALID_OUTPUT)  # la línea válida tampoco se rescata
    assert model.calls == 2  # un solo reintento de validación


def test_si_el_principal_falla_responde_el_respaldo(
    session: Session, ref: ReferenceCatalog
) -> None:
    backup = _model(line_payload(ref.cafe_id, None, 1))
    agent = quote_agent(_model())

    chain = FallbackModel(failing_model(503), backup, fallback_on=(ModelHTTPError,))
    with agent.override(model=chain):
        quote = _cotizar(session, agent)

    assert quote.ai_outcome == AiOutcome.OK
    assert [line.unit_price for line in quote.lines] == [3500]


def test_si_fallan_el_principal_y_el_respaldo_queda_el_borrador_manual(
    session: Session, ref: ReferenceCatalog
) -> None:
    # pydantic-ai lanza un FallbackExceptionGroup, que no es un AgentRunError: con solo las
    # excepciones de research R4, justo la congestión daría un 500 en producción.
    agent = quote_agent(_model())

    chain = FallbackModel(failing_model(503), failing_model(429), fallback_on=(ModelHTTPError,))
    with agent.override(model=chain):
        quote = _cotizar(session, agent)

    _assert_manual_draft(quote, AiOutcome.PROVIDER_ERROR)


def test_el_respaldo_comparte_el_reloj_del_principal(
    session: Session, ref: ReferenceCatalog
) -> None:
    agent = quote_agent(_model())

    chain = FallbackModel(failing_model(503), slow_model(1), fallback_on=(ModelHTTPError,))
    with agent.override(model=chain):
        quote = _cotizar(session, agent, timeout=0.2)

    _assert_manual_draft(quote, AiOutcome.TIMEOUT)


def test_con_la_ia_desactivada_queda_el_borrador_manual_sin_duracion(
    session: Session, ref: ReferenceCatalog
) -> None:
    quote = _cotizar(session, None)

    _assert_manual_draft(quote, AiOutcome.DISABLED)
    assert quote.ai_duration_ms is None


@pytest.mark.parametrize("error", [TypeError("bug"), KeyError("bug"), RuntimeError("bug")])
def test_un_error_de_programacion_no_se_disfraza_de_falla_de_la_ia(
    session: Session, ref: ReferenceCatalog, error: Exception
) -> None:
    # RuntimeError importa: es la base de AgentRunError y lo que lanza el bloqueo de red.
    with pytest.raises(type(error)):
        _cotizar(session, quote_agent(raising_model(error)))

    assert quotes.list_quotes(session, business_id=1) == []


def test_un_error_al_armar_las_lineas_no_se_disfraza_de_falla_de_la_ia(
    session: Session, ref: ReferenceCatalog, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Un ValidationError de nuestro código no es una salida inválida de la IA.
    error = _validation_error()

    def broken(*_args: object) -> None:
        raise error

    monkeypatch.setattr(quotes, "build_lines", broken)

    with pytest.raises(ValidationError):
        _cotizar(session, quote_agent(_model()))


# Agregar una línea a mano (T036)


@pytest.fixture
def draft_number(session: Session, ref: ReferenceCatalog) -> int:
    """Número (dentro del negocio 1) de un borrador sin líneas."""
    return _cotizar(session, quote_agent(_model())).number


def test_agregar_una_linea_toma_la_etiqueta_y_el_precio_del_catalogo(
    session: Session, ref: ReferenceCatalog, draft_number: int
) -> None:
    data = LineInput(item=f"{ref.torta_id}:{ref.mediana_id}", quantity=2)

    line = quotes.add_line(session, draft_number, data, business_id=1)

    assert line.id is not None
    assert (line.status, line.review_reason) == (LineStatus.LISTA, None)
    assert (line.product_id, line.variant_id) == (ref.torta_id, ref.mediana_id)
    assert line.label == "Torta de chocolate — Tamaño: Mediana"
    assert (line.unit_price, line.quantity, line.quantity_assumed) == (45000, 2, False)
    assert line.customer_text is None
    assert line.position == 1
    assert quotes.quote_total(quotes.get_quote(session, draft_number, business_id=1)) == 90000


def test_agregar_una_linea_usa_el_precio_vigente(
    session: Session, ref: ReferenceCatalog, draft_number: int
) -> None:
    cafe = session.get(Product, ref.cafe_id)
    assert cafe is not None
    cafe.price = 4000
    session.add(cafe)
    session.commit()

    line = quotes.add_line(
        session, draft_number, LineInput(item=str(ref.cafe_id), quantity=1), business_id=1
    )

    assert (line.variant_id, line.unit_price) == (None, 4000)


def test_una_linea_agregada_queda_al_final_aunque_se_haya_quitado_otra(
    session: Session, ref: ReferenceCatalog
) -> None:
    quote = _cotizar(
        session,
        quote_agent(_model(line_payload(ref.cafe_id, None, 1), line_payload(None, None, 1))),
    )
    assert quote.id is not None
    session.delete(quote.lines[0])  # queda solo la posición 2
    session.commit()
    session.refresh(quote)

    line = quotes.add_line(
        session, quote.number, LineInput(item=str(ref.cafe_id), quantity=1), business_id=1
    )

    assert line.position == 3


@pytest.mark.parametrize(
    "choice",
    ["inexistente", "sin_variante", "variante_de_otro", "producto_inactivo", "variante_inactiva"],
)
def test_no_se_agrega_un_item_que_no_es_cotizable(
    session: Session, ref: ReferenceCatalog, draft_number: int, choice: str
) -> None:
    cafe = session.get(Product, ref.cafe_id)
    grande = session.get(ProductVariant, ref.grande_id)
    assert cafe is not None
    assert grande is not None
    cafe.is_active = grande.is_active = False
    session.add_all([cafe, grande])
    session.commit()
    item = {
        "inexistente": "9999",
        "sin_variante": str(ref.torta_id),
        "variante_de_otro": f"{ref.cafe_id}:{ref.mediana_id}",
        "producto_inactivo": str(ref.cafe_id),
        "variante_inactiva": f"{ref.torta_id}:{ref.grande_id}",
    }[choice]

    with pytest.raises(quotes.ItemNotQuotableError):
        quotes.add_line(session, draft_number, LineInput(item=item, quantity=1), business_id=1)

    assert quotes.get_quote(session, draft_number, business_id=1).lines == []


def test_no_se_agrega_una_linea_a_una_cotizacion_inexistente(
    session: Session, ref: ReferenceCatalog
) -> None:
    with pytest.raises(quotes.QuoteNotFoundError):
        quotes.add_line(session, 999, LineInput(item=str(ref.cafe_id), quantity=1), business_id=1)


@pytest.mark.parametrize("quantity", ["0", "-1", "1000", "2.5", "muchas", ""])
def test_la_linea_manual_rechaza_una_cantidad_fuera_de_1_a_999(quantity: str) -> None:
    with pytest.raises(ValidationError):
        LineInput.model_validate({"item": "1", "quantity": quantity})


@pytest.mark.parametrize("item", ["", "cafe", "1:", ":2", "1:2:3", "-1", "1:dos", "1.5"])
def test_la_linea_manual_rechaza_un_item_con_otro_formato(item: str) -> None:
    with pytest.raises(ValidationError):
        LineInput.model_validate({"item": item, "quantity": "1"})


@pytest.mark.parametrize(("item", "quantity"), [("1", "1"), ("1:102", "999")])
def test_la_linea_manual_acepta_los_dos_formatos_de_item(item: str, quantity: str) -> None:
    data = LineInput.model_validate({"item": item, "quantity": quantity})

    assert (data.item, data.quantity) == (item, int(quantity))


# Historia 4: corregir el borrador (data-model.md, «Transiciones de una línea»)


@pytest.fixture
def draft(session: Session, ref: ReferenceCatalog) -> Quote:
    """Una lista (2 tortas medianas), dos por revisar y un café con cantidad supuesta."""
    model = _model(
        line_payload(ref.torta_id, ref.mediana_id, 2, "dos tortas medianas"),
        line_payload(None, None, 12, "una docena de empanadas"),
        line_payload(ref.torta_id, None, 1, "una torta de chocolate"),
        line_payload(ref.cafe_id, None, None, "un cafe"),
        delivery_date={"kind": "unknown"},
        delivery_time="a las 3",
        delivery_address="Calle 10 # 5-20",
    )
    quote = _cotizar(session, quote_agent(model))
    assert quotes.quote_total(quote) == 93500
    return quote


def _line_id(quote: Quote, position: int) -> int:
    line_id = quote.lines[position - 1].id
    assert line_id is not None
    return line_id


def _quote_number(quote: Quote) -> int:
    return quote.number


def _reread(session: Session, quote: Quote) -> Quote:
    session.expire_all()
    return quotes.get_quote(session, _quote_number(quote), business_id=1)


def test_cambiar_solo_la_cantidad_conserva_el_precio_y_recalcula_el_total(
    session: Session, ref: ReferenceCatalog, draft: Quote
) -> None:
    data = LineInput(item=f"{ref.torta_id}:{ref.mediana_id}", quantity=3)

    line = quotes.update_line(
        session, _quote_number(draft), _line_id(draft, 1), data, business_id=1
    )

    assert (line.quantity, line.unit_price) == (3, 45000)
    assert quotes.quote_total(_reread(session, draft)) == 45000 * 3 + 3500


def test_cambiar_la_cantidad_no_toma_el_precio_nuevo_del_catalogo(
    session: Session, ref: ReferenceCatalog, draft: Quote
) -> None:
    # FR-015: la línea conserva el precio con que se cotizó.
    torta = session.get(Product, ref.torta_id)
    assert torta is not None
    torta.price = 50000  # la Mediana no tiene precio propio: hereda este
    session.add(torta)
    session.commit()
    data = LineInput(item=f"{ref.torta_id}:{ref.mediana_id}", quantity=3)

    line = quotes.update_line(
        session, _quote_number(draft), _line_id(draft, 1), data, business_id=1
    )

    assert line.unit_price == 45000


def test_cambiar_la_cantidad_de_algo_ya_desactivado_conserva_la_linea(
    session: Session, ref: ReferenceCatalog, draft: Quote
) -> None:
    cafe = session.get(Product, ref.cafe_id)
    assert cafe is not None
    cafe.is_active = False
    session.add(cafe)
    session.commit()

    line = quotes.update_line(
        session,
        _quote_number(draft),
        _line_id(draft, 4),
        LineInput(item=str(ref.cafe_id), quantity=2),
        business_id=1,
    )

    assert (line.status, line.quantity, line.unit_price) == (LineStatus.LISTA, 2, 3500)


def test_confirmar_la_cantidad_quita_la_marca_de_cantidad_supuesta(
    session: Session, ref: ReferenceCatalog, draft: Quote
) -> None:
    assert draft.lines[3].quantity_assumed is True

    line = quotes.update_line(
        session,
        _quote_number(draft),
        _line_id(draft, 4),
        LineInput(item=str(ref.cafe_id), quantity=1),
        business_id=1,
    )

    assert (line.quantity, line.quantity_assumed) == (1, False)


def test_cambiar_la_variante_copia_la_etiqueta_y_el_precio_vigentes(
    session: Session, ref: ReferenceCatalog, draft: Quote
) -> None:
    grande = session.get(ProductVariant, ref.grande_id)
    assert grande is not None
    grande.price = 65000  # cambió después de cotizar: al editar el ítem, vale el nuevo
    session.add(grande)
    session.commit()
    data = LineInput(item=f"{ref.torta_id}:{ref.grande_id}", quantity=2)

    line = quotes.update_line(
        session, _quote_number(draft), _line_id(draft, 1), data, business_id=1
    )

    assert (line.variant_id, line.unit_price) == (ref.grande_id, 65000)
    assert line.label == "Torta de chocolate — Tamaño: Grande"


@pytest.mark.parametrize("position", [2, 3], ids=["no_reconocido", "falta_variante"])
def test_elegir_un_item_resuelve_una_linea_por_revisar(
    session: Session, ref: ReferenceCatalog, draft: Quote, position: int
) -> None:
    text = draft.lines[position - 1].customer_text
    data = LineInput(item=f"{ref.torta_id}:{ref.mediana_id}", quantity=4)

    line = quotes.update_line(
        session, _quote_number(draft), _line_id(draft, position), data, business_id=1
    )

    assert (line.status, line.review_reason) == (LineStatus.LISTA, None)
    assert (line.product_id, line.variant_id) == (ref.torta_id, ref.mediana_id)
    assert (line.label, line.unit_price, line.quantity) == (
        "Torta de chocolate — Tamaño: Mediana",
        45000,
        4,
    )
    assert line.customer_text == text  # lo que pidió el cliente sigue a la vista
    stored = _reread(session, draft)
    assert quotes.pending_count(stored) == 1
    assert quotes.quote_total(stored) == 93500 + 45000 * 4


@pytest.mark.parametrize("position", [1, 2], ids=["lista", "por_revisar"])
def test_un_item_que_no_es_cotizable_no_cambia_la_linea(
    session: Session, ref: ReferenceCatalog, draft: Quote, position: int
) -> None:
    before = draft.lines[position - 1].model_dump()

    with pytest.raises(quotes.ItemNotQuotableError):
        quotes.update_line(
            session,
            _quote_number(draft),
            _line_id(draft, position),
            LineInput(item="9999", quantity=1),
            business_id=1,
        )

    assert _reread(session, draft).lines[position - 1].model_dump() == before


def test_no_se_edita_ni_se_quita_una_linea_de_otra_cotizacion(
    session: Session, ref: ReferenceCatalog, draft: Quote
) -> None:
    other = _cotizar(session, quote_agent(_model(line_payload(ref.cafe_id, None, 1))))
    foreign = _line_id(other, 1)
    data = LineInput(item=str(ref.cafe_id), quantity=5)

    with pytest.raises(quotes.QuoteLineNotFoundError):
        quotes.update_line(session, _quote_number(draft), foreign, data, business_id=1)
    with pytest.raises(quotes.QuoteLineNotFoundError):
        quotes.remove_line(session, _quote_number(draft), foreign, business_id=1)

    assert [line.quantity for line in _reread(session, other).lines] == [1]


def test_una_linea_o_una_cotizacion_inexistentes_no_se_encuentran(
    session: Session, ref: ReferenceCatalog, draft: Quote
) -> None:
    data = LineInput(item=str(ref.cafe_id), quantity=1)

    with pytest.raises(quotes.QuoteLineNotFoundError):
        quotes.update_line(session, _quote_number(draft), 999, data, business_id=1)
    with pytest.raises(quotes.QuoteLineNotFoundError):
        quotes.remove_line(session, _quote_number(draft), 999, business_id=1)
    with pytest.raises(quotes.QuoteNotFoundError):
        quotes.update_line(session, 999, _line_id(draft, 1), data, business_id=1)
    with pytest.raises(quotes.QuoteNotFoundError):
        quotes.update_delivery(session, 999, DeliveryInput(), business_id=1)


def test_quitar_una_linea_la_borra_y_baja_el_total(
    session: Session, ref: ReferenceCatalog, draft: Quote
) -> None:
    quotes.remove_line(session, _quote_number(draft), _line_id(draft, 1), business_id=1)

    stored = _reread(session, draft)
    assert [line.position for line in stored.lines] == [2, 3, 4]
    assert quotes.quote_total(stored) == 3500


def test_quitar_las_lineas_por_revisar_deja_la_cotizacion_completa(
    session: Session, ref: ReferenceCatalog, draft: Quote
) -> None:
    # Los ids se leen antes de borrar: al quitar una línea, la lista se corre.
    ids = [_line_id(draft, 2), _line_id(draft, 3)]
    for line_id in ids:
        quotes.remove_line(session, _quote_number(draft), line_id, business_id=1)

    assert quotes.pending_count(_reread(session, draft)) == 0


def test_guardar_la_entrega_la_cambia_y_quita_las_tres_marcas(
    session: Session, ref: ReferenceCatalog, draft: Quote
) -> None:
    assert (
        draft.delivery_date_needs_review,
        draft.delivery_time_needs_review,
        draft.delivery_mode_needs_review,
    ) == (True, True, True)
    data = DeliveryInput(date="2026-11-28", time="15:30", mode="recoger", address=" Calle 1 ")

    quotes.update_delivery(session, _quote_number(draft), data, business_id=1)

    stored = _reread(session, draft)
    assert stored.delivery_date == datetime.date(2026, 11, 28)
    assert stored.delivery_time == datetime.time(15, 30)
    assert (stored.delivery_mode, stored.delivery_address) == ("recoger", "Calle 1")
    assert (
        stored.delivery_date_needs_review,
        stored.delivery_time_needs_review,
        stored.delivery_mode_needs_review,
    ) == (False, False, False)


def test_guardar_la_entrega_vacia_la_deja_sin_datos(
    session: Session, ref: ReferenceCatalog, draft: Quote
) -> None:
    quotes.update_delivery(session, _quote_number(draft), DeliveryInput(), business_id=1)

    stored = _reread(session, draft)
    assert (stored.delivery_date, stored.delivery_time) == (None, None)
    assert (stored.delivery_mode, stored.delivery_address) == (None, None)
    assert not stored.delivery_mode_needs_review


@pytest.mark.parametrize(
    "fields",
    [
        pytest.param({"date": "2026-02-30"}, id="fecha_inexistente"),
        pytest.param({"date": "28/11/2026"}, id="fecha_en_otro_formato"),
        pytest.param({"date": "mañana"}, id="fecha_en_palabras"),
        pytest.param({"time": "25:00"}, id="hora_25"),
        pytest.param({"time": "15:60"}, id="minuto_60"),
        pytest.param({"time": "3 pm"}, id="hora_en_palabras"),
        pytest.param({"mode": "envio"}, id="modalidad_desconocida"),
        pytest.param({"address": "x" * 201}, id="direccion_larga"),
    ],
)
def test_la_entrega_rechaza_datos_invalidos(fields: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        DeliveryInput.model_validate(fields)


def test_la_entrega_acepta_la_direccion_de_200_caracteres() -> None:
    assert DeliveryInput(address="x" * 200).address == "x" * 200


# PED-112: la cotización queda en su negocio, con el número siguiente de ese negocio (FR-005).


def test_la_cotizacion_queda_en_su_negocio_con_el_numero_siguiente_de_ese_negocio(
    session: Session,
) -> None:
    business_a = add_business(session, "Negocio A")
    business_b = add_business(session, "Negocio B", last_quote_number=40)
    catalog_a = seed_reference_catalog(session, business_id=business_a)
    catalog_b = seed_reference_catalog(session, business_id=business_b)

    def coffee(catalog: ReferenceCatalog) -> ScriptedModel:
        return _model(line_payload(catalog.cafe_id, None, 1, "un cafe"))

    first_a = _quote(session, "un cafe", coffee(catalog_a), business_id=business_a)
    first_b = _quote(session, "un cafe", coffee(catalog_b), business_id=business_b)
    second_a = _quote(session, "un cafe", coffee(catalog_a), business_id=business_a)

    assert first_a.business_id == business_a
    assert [line.business_id for line in first_a.lines] == [business_a]
    # A empieza en 1 aunque B lleve 40: ningún negocio ve el volumen de otro en su numeración.
    assert (first_a.number, first_b.number, second_a.number) == (1, 41, 2)


def test_take_quote_number_delega_en_la_funcion_de_produccion(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El ayudante que numera las cotizaciones fabricadas a mano llama a producción.

    Si el ayudante tuviera su propia copia de la instrucción, la suite seguiría verde aunque
    producción empezara a duplicar números. Sin rojo natural: se verifica por mutación en el
    verde (plan.md, «Pruebas sin rojo natural»).

    Verificada por mutación el 2026-12-17: `take_quote_number` con su propia copia de la
    instrucción `UPDATE business … RETURNING last_quote_number`, sobre el negocio 1 (el que crea
    la fixture) → falla con `AssertionError: assert 1 == 987`. La copia sobre el negocio 3, que
    no existe, fallaba antes con `NoResultFound`: detectaba la mutación por accidente.
    """
    calls: list[int] = []

    def fake_next_quote_number(_session: Session, *, business_id: int) -> int:
        calls.append(business_id)
        return 987

    monkeypatch.setattr(quotes_repository, "next_quote_number", fake_next_quote_number)

    assert take_quote_number(session, 3) == 987
    assert calls == [3]


# PED-112, ciclo 2 (T034): cada operación de cotización se limita al negocio (FR-012 a FR-014).
# Cada prueba va en los dos sentidos cuando el dato lo permite: A no ve lo de B y B no ve lo de A.


def _stored(session: Session, quote_id: int) -> Quote:
    session.expire_all()
    quote = session.get(Quote, quote_id)
    assert quote is not None
    return quote


def _item(side: BusinessFixture) -> str:
    """La torta mediana del negocio, en el formato de `LineInput.item`."""
    return f"{side.torta_id}:{side.torta_variant_id}"


@BOTH_WAYS
def test_cotizar_en_un_negocio_usa_solo_su_catalogo_y_sus_precios(
    session: Session, two_businesses: TwoBusinesses, viewer: str
) -> None:
    own, other = two_businesses.seen_from(viewer)
    model = _model(
        line_payload(own.torta_id, own.torta_variant_id, 2, "dos tortas"),
        # Una IA que se equivoca y devuelve los ids del otro negocio no le pone su precio.
        line_payload(other.torta_id, other.torta_variant_id, 1, "otra torta"),
    )

    quote = _quote(session, "dos tortas y otra torta", model, business_id=own.business_id)

    assert [(line.status, line.unit_price) for line in quote.lines] == [
        (LineStatus.LISTA, own.torta_price),
        (LineStatus.POR_REVISAR, None),
    ]
    assert (quote.lines[1].review_reason, quote.lines[1].product_id) == (
        ReviewReason.NO_RECONOCIDO,
        None,
    )
    assert quotes.quote_total(quote) == 2 * own.torta_price
    assert other.own_product_name not in model.user_prompt


# Las n.º de cada negocio, de la más reciente a la más antigua (horas de `two_businesses`).
NEWEST_FIRST = {"a": [2, 1], "b": [3, 2, 1]}


@BOTH_WAYS
def test_la_lista_de_un_negocio_solo_trae_sus_cotizaciones(
    session: Session, two_businesses: TwoBusinesses, viewer: str
) -> None:
    own, _other = two_businesses.seen_from(viewer)

    listed = quotes.list_quotes(session, business_id=own.business_id)

    assert [quote.number for quote in listed] == NEWEST_FIRST[viewer]
    assert {quote.business_id for quote in listed} == {own.business_id}


@BOTH_WAYS
def test_una_cotizacion_se_busca_por_su_numero_dentro_del_negocio(
    session: Session, two_businesses: TwoBusinesses, viewer: str
) -> None:
    own, _other = two_businesses.seen_from(viewer)

    found = [
        quotes.get_quote(session, number, business_id=own.business_id)
        for number in own.quote_numbers
    ]

    # La n.º 1 de A tiene un id distinto de 1: buscar por id daría la de B.
    assert [(quote.id, quote.business_id) for quote in found] == [
        (quote_id, own.business_id) for quote_id in own.quote_ids
    ]


def test_un_numero_que_solo_existe_en_otro_negocio_responde_como_inexistente(
    session: Session, two_businesses: TwoBusinesses
) -> None:
    """Desde A, la n.º 3 de B responde igual que una n.º que no existe en ningún negocio.

    Va en un solo sentido: en `two_businesses`, B tiene las n.º 1 a 3 y A las n.º 1 y 2, así
    que no hay un número que exista solo en A para pedirlo desde B. El sentido B→A lo cubren
    las pruebas del número compartido (la n.º 1 existe en los dos).
    """
    a, b = two_businesses.a, two_businesses.b
    assert 3 in b.quote_numbers
    assert 3 not in a.quote_numbers  # la n.º 3 solo existe en B

    with pytest.raises(quotes.QuoteNotFoundError) as foreign:
        quotes.get_quote(session, 3, business_id=a.business_id)
    with pytest.raises(quotes.QuoteNotFoundError) as missing:
        quotes.get_quote(session, 99, business_id=a.business_id)

    # FR-013: ni el tipo ni el mensaje distinguen lo ajeno de lo inexistente.
    assert str(foreign.value) == str(missing.value)


def _add_line(session: Session, two: TwoBusinesses) -> None:
    quotes.add_line(
        session, 3, LineInput(item=_item(two.a), quantity=1), business_id=two.a.business_id
    )


def _update_line(session: Session, two: TwoBusinesses) -> None:
    quotes.update_line(
        session,
        3,
        two.b.quote_line_ids[2],
        LineInput(item=_item(two.a), quantity=5),
        business_id=two.a.business_id,
    )


def _remove_line(session: Session, two: TwoBusinesses) -> None:
    quotes.remove_line(session, 3, two.b.quote_line_ids[2], business_id=two.a.business_id)


def _update_delivery(session: Session, two: TwoBusinesses) -> None:
    quotes.update_delivery(
        session, 3, DeliveryInput(address="Calle 1"), business_id=two.a.business_id
    )


@pytest.mark.parametrize(
    "operation",
    [_add_line, _update_line, _remove_line, _update_delivery],
    ids=["add_line", "update_line", "remove_line", "update_delivery"],
)
def test_no_se_modifica_una_cotizacion_de_otro_negocio(
    session: Session,
    two_businesses: TwoBusinesses,
    operation: Callable[[Session, TwoBusinesses], None],
) -> None:
    """Desde A, la n.º 3 (que solo existe en B) responde como inexistente y B queda igual."""
    b = two_businesses.b

    with pytest.raises(quotes.QuoteNotFoundError):
        operation(session, two_businesses)

    stored = _stored(session, b.quote_ids[2])
    assert [(line.id, line.quantity) for line in stored.lines] == [(b.quote_line_ids[2], 1)]
    assert stored.delivery_address is None


@BOTH_WAYS
def test_una_linea_de_la_cotizacion_con_el_mismo_numero_en_otro_negocio_no_se_toca(
    session: Session, two_businesses: TwoBusinesses, viewer: str
) -> None:
    """La n.º 1 existe en los dos: desde un negocio, la línea de la n.º 1 del otro no existe."""
    own, other = two_businesses.seen_from(viewer)
    foreign_line = other.quote_line_ids[0]

    with pytest.raises(quotes.QuoteLineNotFoundError):
        quotes.update_line(
            session,
            1,
            foreign_line,
            LineInput(item=_item(own), quantity=5),
            business_id=own.business_id,
        )
    with pytest.raises(quotes.QuoteLineNotFoundError):
        quotes.remove_line(session, 1, foreign_line, business_id=own.business_id)

    stored = _stored(session, other.quote_ids[0])
    assert [(line.id, line.quantity) for line in stored.lines] == [(foreign_line, 1)]


@BOTH_WAYS
def test_la_entrega_de_un_numero_compartido_solo_cambia_la_del_propio_negocio(
    session: Session, two_businesses: TwoBusinesses, viewer: str
) -> None:
    own, other = two_businesses.seen_from(viewer)

    updated = quotes.update_delivery(
        session, 1, DeliveryInput(address="Calle 1"), business_id=own.business_id
    )

    assert updated.id == own.quote_ids[0]
    assert _stored(session, own.quote_ids[0]).delivery_address == "Calle 1"
    assert _stored(session, other.quote_ids[0]).delivery_address is None


@BOTH_WAYS
def test_no_se_cotiza_a_mano_un_item_de_otro_negocio(
    session: Session, two_businesses: TwoBusinesses, viewer: str
) -> None:
    own, other = two_businesses.seen_from(viewer)
    foreign_item = LineInput(item=_item(other), quantity=1)

    with pytest.raises(quotes.ItemNotQuotableError):
        quotes.add_line(session, 1, foreign_item, business_id=own.business_id)
    with pytest.raises(quotes.ItemNotQuotableError):
        quotes.update_line(
            session, 1, own.quote_line_ids[0], foreign_item, business_id=own.business_id
        )

    stored = _stored(session, own.quote_ids[0])
    assert [(line.product_id, line.unit_price) for line in stored.lines] == [
        (own.torta_id, own.torta_price)
    ]


# PED-112, ciclo 2 (T037): el número se asigna en la transacción que guarda la cotización.


def test_si_guardar_la_cotizacion_falla_el_contador_del_negocio_no_avanza(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un guardado fallido no consume número: la siguiente cotización recibe el que seguía.

    La prueba de concurrencia (`test_quote_numbering_postgres.py`) demuestra que la función que
    asigna el número es atómica, no que el servicio la llame dentro de la transacción que guarda
    la cotización; esta prueba cubre lo segundo, y sin concurrencia. Las dos hacen falta.

    Sin rojo natural: el ciclo 1 ya asigna el número en la misma transacción. Verificada por
    mutación el 2026-12-22: con `session.commit()` dentro de `next_quote_number`, tras el
    `UPDATE`, la prueba falla con `AssertionError: assert 6 == 5` (el contador avanzó aunque la
    cotización no se guardó).
    """
    business = add_business(session, "Negocio con 5", last_quote_number=5)
    catalog_ref = seed_reference_catalog(session, business_id=business)
    real_save_quote = quotes_repository.save_quote

    def save_breaking_a_check(db_session: Session, quote: Quote) -> Quote:
        # Después de asignar el número: un estado fuera del dominio rompe `ck_quote_status`.
        quote.status = "estado-invalido"
        return real_save_quote(db_session, quote)

    def coffee() -> ScriptedModel:
        return _model(line_payload(catalog_ref.cafe_id, None, 1, "un cafe"))

    monkeypatch.setattr(quotes_repository, "save_quote", save_breaking_a_check)
    with pytest.raises(IntegrityError, match="ck_quote_status"):
        _quote(session, "un cafe", coffee(), business_id=business)
    session.rollback()
    monkeypatch.setattr(quotes_repository, "save_quote", real_save_quote)

    stored = session.get(Business, business)
    assert stored is not None
    assert stored.last_quote_number == 5
    assert _quote(session, "un cafe", coffee(), business_id=business).number == 6


# PED-117: mensajes de un canal (specs/008-mensajes-sin-pedido, research R1 a R6)


def _channel(
    session: Session,
    message: str,
    extractor: Agent[None, QuoteExtraction] | None,
    *,
    timeout: float = 10,
) -> quotes.ChannelResult:
    return asyncio.run(
        quotes.quote_channel_message(
            session,
            message,
            extractor=extractor,
            timeout_seconds=timeout,
            today=TODAY,
            now=NOW,
            business_id=1,
        )
    )


def _counter(session: Session, business_id: int = 1) -> int:
    """El contador de la numeración del negocio, leído de la base y no de la sesión."""
    return session.exec(select(Business.last_quote_number).where(Business.id == business_id)).one()


def _stored_count(session: Session) -> int:
    return len(quotes.list_quotes(session, business_id=1))


def _saved(result: quotes.ChannelResult) -> Quote:
    assert isinstance(result, quotes.QuoteSaved)
    return result.quote


# Modos de la IA: el modelo (si hay) y el tiempo límite. El modelo cuenta sus llamadas.
_AI_MODES: dict[str, Callable[[ReferenceCatalog], tuple[ScriptedModel | None, float]]] = {
    "activa": lambda ref: (_model(line_payload(ref.cafe_id, None, 1)), 10),
    "falla": lambda _ref: (failing_model(503), 10),
    "tarda": lambda _ref: (slow_model(1), 0.05),
    "sin_extractor": lambda _ref: (None, 10),
}


@pytest.mark.parametrize("mode", list(_AI_MODES))
@pytest.mark.parametrize("phrase", GREETING_PHRASES)
def test_un_saludo_no_consulta_la_ia_no_se_guarda_ni_consume_numero(
    session: Session, ref: ReferenceCatalog, phrase: str, mode: str
) -> None:
    # SC-001 y FR-002: con la IA activa, caída o desactivada.
    model, timeout = _AI_MODES[mode](ref)
    before = _counter(session)

    result = _channel(session, phrase, quote_agent(model) if model else None, timeout=timeout)

    assert result == quotes.GreetingOnly()
    if model is not None:
        assert model.calls == 0
    assert _stored_count(session) == 0
    assert _counter(session) == before


def test_con_el_catalogo_vacio_un_saludo_responde_que_no_hay_nada_cotizable(
    session: Session,
) -> None:
    """El catálogo vacío va antes que el saludo (research R4). Sensibilidad verificada por
    mutación el 2026-12-23: con `is_greeting` antes de `_prepare` en `quote_channel_message`,
    falla con `Failed: DID NOT RAISE NothingToQuoteError`.
    """
    model = _model()

    with pytest.raises(quotes.NothingToQuoteError):
        _channel(session, "hola", quote_agent(model))

    assert model.calls == 0


def test_un_saludo_demasiado_largo_se_rechaza_por_largo_sin_llamar_a_la_ia(
    session: Session, ref: ReferenceCatalog
) -> None:
    """Sensibilidad verificada por mutación el 2026-12-23: con `is_greeting` antes de `_prepare`
    en `quote_channel_message`, falla con `Failed: DID NOT RAISE MessageTooLongError`.
    """
    model = _model()

    with pytest.raises(quotes.MessageTooLongError):
        _channel(session, "hola " * 500, quote_agent(model))

    assert model.calls == 0


def test_escenario_2_un_mensaje_sin_pedido_no_se_guarda_ni_consume_numero(
    session: Session, ref: ReferenceCatalog
) -> None:
    model = _model()
    before = _counter(session)

    result = _channel(session, "¿hasta qué hora atienden?", quote_agent(model))

    assert result == quotes.NoOrder()
    assert model.calls == 1
    assert _stored_count(session) == 0
    assert _counter(session) == before


def test_escenario_3_un_saludo_con_pedido_se_cotiza(
    session: Session, ref: ReferenceCatalog
) -> None:
    pan = catalog.create_product(session, ProductInput(name="Pan", price=1500), business_id=1)
    model = _model(line_payload(pan.id, None, 2, "2 panes"))

    quote = _saved(_channel(session, "hola, quiero 2 panes", quote_agent(model)))

    assert model.calls == 1
    assert quote.id is not None
    assert [(line.label, line.quantity, line.status) for line in quote.lines] == [
        ("Pan", 2, LineStatus.LISTA)
    ]


def test_escenario_4_lo_que_no_esta_en_el_catalogo_se_guarda_por_revisar(
    session: Session, ref: ReferenceCatalog
) -> None:
    model = _model(line_payload(None, None, 1, "unas empanadas"))

    quote = _saved(_channel(session, "quiero unas empanadas", quote_agent(model)))

    assert [line.status for line in quote.lines] == [LineStatus.POR_REVISAR]


@pytest.mark.parametrize(
    "delivery",
    [
        pytest.param({"delivery_date": {"kind": "weekday", "weekday": 5}}, id="fecha"),
        pytest.param({"delivery_date": {"kind": "unknown"}}, id="fecha_por_revisar"),
        pytest.param({"delivery_time": "a las 3 de la tarde"}, id="hora"),
        pytest.param({"delivery_time": "cuando puedan"}, id="hora_por_revisar"),
        pytest.param({"delivery_mode": "recoger"}, id="modalidad"),
        pytest.param({"delivery_address": "Calle 10 # 5-20"}, id="direccion"),
    ],
)
def test_escenario_5_solo_datos_de_entrega_se_guarda_sin_lineas(
    session: Session, ref: ReferenceCatalog, delivery: dict[str, object]
) -> None:
    """Sensibilidad verificada por mutación el 2026-12-23: sin `_found_delivery` en la decisión
    (`and True`), fallan los seis casos con `AssertionError: assert False` (`where False =
    isinstance(NoOrder(), QuoteSaved)`).
    """
    quote = _saved(_channel(session, "para el sábado a las 3", quote_agent(_model(**delivery))))

    assert quote.id is not None
    assert quote.ai_outcome == AiOutcome.OK
    assert quote.lines == []
    # Lo que la IA encontró se ve también en la cotización guardada, que es lo que lee el aviso.
    assert quotes.has_delivery_data(quote)


@pytest.mark.parametrize(
    ("mode", "outcome"),
    [
        ("falla", AiOutcome.PROVIDER_ERROR),
        ("tarda", AiOutcome.TIMEOUT),
        ("sin_extractor", AiOutcome.DISABLED),
    ],
)
def test_escenario_6_con_la_ia_caida_un_mensaje_que_no_es_saludo_se_guarda(
    session: Session, ref: ReferenceCatalog, mode: str, outcome: AiOutcome
) -> None:
    model, timeout = _AI_MODES[mode](ref)

    result = _channel(
        session, "hola, quiero pan", quote_agent(model) if model else None, timeout=timeout
    )

    quote = _saved(result)
    assert quote.id is not None
    assert quote.ai_outcome == outcome


def test_un_emoji_solo_se_trata_como_mensaje_normal(
    session: Session, ref: ReferenceCatalog
) -> None:
    model = _model()

    result = _channel(session, "👋", quote_agent(model))

    assert model.calls == 1
    assert result == quotes.NoOrder()


@pytest.mark.parametrize(
    ("message", "discard_model"),
    [
        pytest.param("hola", _model, id="saludo"),
        pytest.param("¿hasta qué hora atienden?", _model, id="sin_pedido"),
    ],
)
def test_un_mensaje_descartado_no_consume_numero(
    session: Session,
    ref: ReferenceCatalog,
    message: str,
    discard_model: Callable[[], ScriptedModel],
) -> None:
    """FR-003: descartado → pedido → pedido.

    Sensibilidad verificada por mutación el 2026-12-23: con `next_quote_number` llamado en
    `quote_channel_message` antes de decidir, fallan los dos casos con `assert 1 == 0` (el
    contador cambió con el descartado); también fallan con lo mismo las 40 pruebas de saludos y
    la del escenario 2.
    """
    start = _counter(session)

    discarded = _channel(session, message, quote_agent(discard_model()))
    after_discard = _counter(session)
    coffee = line_payload(ref.cafe_id, None, 1)
    first = _saved(_channel(session, "un cafe", quote_agent(_model(coffee))))
    second = _saved(_channel(session, "otro cafe", quote_agent(_model(coffee))))

    assert not isinstance(discarded, quotes.QuoteSaved)
    assert after_discard == start
    assert (first.number, second.number) == (start + 1, start + 2)


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        pytest.param("Hola, buenas tardes!", "Mensaje descartado: motivo=saludo", id="saludo"),
        pytest.param(
            "¿hasta qué hora atienden el domingo?",
            "Mensaje descartado: motivo=sin_pedido",
            id="sin_pedido",
        ),
    ],
)
@pytest.mark.usefixtures("ref")
def test_el_log_de_un_descarte_dice_solo_el_motivo(
    session: Session,
    app_log: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    message: str,
    expected: str,
) -> None:
    # Nivel y propagación como los deja create_app, fijados aquí para no depender del orden:
    # sin ellos, corriendo sola, el INFO no se registra o se captura dos veces (por el raíz).
    app_log.set_level(logging.DEBUG)
    app_log.set_level(logging.DEBUG, logger="pedidofacil")
    monkeypatch.setattr(logging.getLogger("pedidofacil"), "propagate", False)

    _channel(session, message, quote_agent(_model()))

    quote_logs = [r.getMessage() for r in app_log.records if r.name == "pedidofacil.quotes"]
    assert quote_logs == [expected]
    assert all(message not in record.getMessage() for record in app_log.records)


def _bare_quote(**fields: Any) -> Quote:
    return Quote(
        business_id=1,
        number=1,
        customer_message="mensaje del cliente",
        created_at=NOW,
        ai_outcome=AiOutcome.OK,
        **fields,
    )


def test_una_cotizacion_sin_datos_de_entrega_no_los_tiene() -> None:
    assert not quotes.has_delivery_data(_bare_quote())


@pytest.mark.parametrize(
    "fields",
    [
        pytest.param({"delivery_date": TODAY}, id="fecha"),
        pytest.param({"delivery_time": datetime.time(15, 0)}, id="hora"),
        pytest.param({"delivery_mode": "recoger"}, id="modalidad"),
        pytest.param({"delivery_address": "Calle 10 # 5-20"}, id="direccion"),
        pytest.param({"delivery_date_needs_review": True}, id="fecha_por_revisar"),
        pytest.param({"delivery_time_needs_review": True}, id="hora_por_revisar"),
    ],
)
def test_cualquier_dato_de_entrega_cuenta_aunque_quede_por_revisar(
    fields: dict[str, Any],
) -> None:
    assert quotes.has_delivery_data(_bare_quote(**fields))


@pytest.mark.parametrize(
    "message", ["hola", "¿hasta qué hora atienden?"], ids=["saludo", "sin_pedido"]
)
def test_en_la_web_un_saludo_o_un_mensaje_sin_pedido_se_guarda(
    session: Session, ref: ReferenceCatalog, message: str
) -> None:
    """FR-006: la web siempre guarda y consulta la IA (regresión: pasa con el código actual).

    Sensibilidad verificada por mutación el 2026-12-23, en el caso del saludo:

    - con el descarte aplicado en `quote_message` (`if is_greeting(text): raise
      EmptyMessageError`), falla con `app.services.quotes.EmptyMessageError`;
    - con el núcleo saltándose la IA si es saludo (`_ask_ai` devuelve `DISABLED`) y
      `quote_message` guardando igual, falla con `assert 0 == 1` (`model.calls`).
    """
    model = _model()

    quote = _quote(session, message, model)

    assert model.calls == 1
    assert quote.id is not None
    assert quote.lines == []
    assert _stored_count(session) == 1
