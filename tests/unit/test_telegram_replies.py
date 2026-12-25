"""Textos del bot de Telegram (specs/005-bot-telegram/spec.md, escenarios 5, 6 y 14)."""

import datetime
import re
from typing import Any

import pytest

from app.models.catalog import QuotableItem
from app.models.quote import AiOutcome, LineStatus, Quote, QuoteLine, QuoteOrigin, ReviewReason
from app.services.quotes import quote_total
from app.services.telegram_replies import (
    NO_ORDER_TEXT,
    REVIEW_TEXT,
    TELEGRAM_MAX_LENGTH,
    ai_failed,
    catalog_summary_text,
    catalog_text,
    owner_notice,
    pesos,
    quote_reply,
    split_messages,
    start_text,
)
from tests.banco_mensajes import CATALOGOS

REPOSTERIA = CATALOGOS["reposteria"]
# Un comando de Telegram: una barra seguida de una palabra (FR-001 de PED-118).
COMMAND = re.compile(r"/\w+")


def _line_with(text: str, label: str) -> str:
    (line,) = [line for line in text.splitlines() if label in line]
    return line


def _block_with(text: str, fragment: str) -> str:
    """El bloque, separado por líneas en blanco, que contiene `fragment`."""
    (block,) = [block for block in text.split("\n\n") if fragment in block]
    return block


PRODUCTS = sorted(
    {item.label.partition(" — ")[0] for item in REPOSTERIA},
    key=lambda name: [item.label for item in REPOSTERIA].index(
        next(i.label for i in REPOSTERIA if i.label.startswith(name))
    ),
)


def test_cada_producto_va_en_su_propio_bloque_con_sus_variantes_debajo() -> None:
    # Decisión de producto del 25/11: el precio no debe confundirse con el nombre.
    text = catalog_text(REPOSTERIA)

    torta = _block_with(text, "Torta de chocolate")
    name, *variants = torta.splitlines()
    assert name.strip() == "Torta de chocolate"  # el nombre, solo
    assert [line for line in variants if "Mediana" in line] == [
        line for line in variants if "$ 45.000" in line
    ]
    for size in ("Pequeña", "Mediana", "Grande"):
        (line,) = [line for line in variants if size in line]
        assert "Torta de chocolate" not in line  # la variante se lee como variante
    assert "zanahoria" not in torta.lower()  # cada producto en su bloque


def test_un_producto_sin_variantes_lleva_el_precio_en_su_propia_linea() -> None:
    alfajor = _block_with(catalog_text(REPOSTERIA), "Alfajor")

    name, *rest = alfajor.splitlines()
    assert name.strip() == "Alfajor"
    assert "$" not in name
    assert any("$ 2.500" in line for line in rest)


def test_ningun_nombre_de_producto_comparte_linea_con_un_precio() -> None:
    text = catalog_text(REPOSTERIA)

    for product in PRODUCTS:
        (line,) = [line for line in text.splitlines() if line.strip() == product]
        assert "$" not in line


def test_el_catalogo_conserva_el_orden_de_list_quotable_items() -> None:
    text = catalog_text(REPOSTERIA)

    positions = [text.index(f"\n{product}\n") for product in PRODUCTS]
    assert positions == sorted(positions)


def test_sin_catalogo_dice_que_no_hay_productos() -> None:
    assert catalog_text([]) == "Todavía no hay productos disponibles."


def test_el_saludo_explica_que_escribir_y_menciona_el_catalogo() -> None:
    # PED-118, FR-001 (cambio aprobado por el autor el 2026-12-23): el saludo ofrece el botón
    # «Ver catálogo» y ya no exige conocer un comando.
    text = start_text(has_catalog=True)

    assert COMMAND.search(text) is None
    assert "Ver catálogo" in text
    assert "$" not in text  # el saludo no trae precios


def _items(count: int) -> list[QuotableItem]:
    return [
        QuotableItem(
            product_id=n, variant_id=None, label=f"Producto número {n:04d}", unit_price=1000
        )
        for n in range(1, count + 1)
    ]


def test_un_catalogo_largo_se_parte_sin_cortar_ninguna_linea() -> None:
    text = catalog_text(_items(300))
    assert len(text) > TELEGRAM_MAX_LENGTH

    parts = split_messages(text)

    assert len(parts) > 1
    assert all(len(part) <= TELEGRAM_MAX_LENGTH for part in parts)
    # Juntar las partes devuelve el texto completo, línea por línea.
    assert "\n".join(parts).splitlines() == text.splitlines()


def test_un_texto_corto_queda_en_un_solo_mensaje() -> None:
    assert split_messages("hola\nmundo") == ["hola\nmundo"]


@pytest.mark.parametrize("limit", [10, 25])
def test_partir_respeta_cualquier_limite(limit: int) -> None:
    text = "\n".join(f"línea {n}" for n in range(30))

    parts = split_messages(text, limit=limit)

    assert all(len(part) <= limit for part in parts)
    assert "\n".join(parts).splitlines() == text.splitlines()


def test_una_linea_mas_larga_que_el_limite_se_corta_sin_perder_texto() -> None:
    text = "x" * 25

    parts = split_messages(text, limit=10)

    assert parts == ["x" * 10, "x" * 10, "x" * 5]


# Fase 3: la respuesta a una cotización (escenarios 7 a 10) y el aviso al dueño (D7)

QUOTE_ID = 4242  # un número que no aparece en ningún precio ni cantidad
BASE_URL = "https://pedidofacil.example"
LINK = f"{BASE_URL}/cotizaciones/{QUOTE_ID}"
# PED-101 (26/11): cierto porque el dueño recibe aviso de toda cotización, con el @usuario.
DONE = "El negocio ya recibió tu cotización y te escribirá para confirmarla."
REVIEW = "Recibimos tu mensaje; el dueño lo revisará."  # el inicio de REVIEW_TEXT
# FR-03: nada interno en un mensaje al cliente.
INTERNAL = (str(QUOTE_ID), "gemini", "timeout", "provider_error", "invalid_output", "Error", "503")


def _line(**fields: Any) -> QuoteLine:
    return QuoteLine(**fields)


def _ready(
    label: str, price: int, quantity: int, product_id: int, variant_id: int | None
) -> QuoteLine:
    return _line(
        position=1,
        status=LineStatus.LISTA,
        product_id=product_id,
        variant_id=variant_id,
        label=label,
        unit_price=price,
        quantity=quantity,
        customer_text="texto del cliente",
    )


def _pending(text: str, reason: ReviewReason, product_id: int | None = None) -> QuoteLine:
    return _line(
        position=1,
        status=LineStatus.POR_REVISAR,
        review_reason=reason,
        customer_text=text,
        product_id=product_id,
    )


def _quote(*lines: QuoteLine, outcome: AiOutcome = AiOutcome.OK) -> Quote:
    return Quote(
        id=QUOTE_ID,
        business_id=1,
        number=QUOTE_ID,
        customer_message="mensaje del cliente",
        created_at=datetime.datetime(2026, 11, 24, 15, tzinfo=datetime.UTC),
        ai_outcome=outcome,
        lines=list(lines),
    )


TORTA_MEDIANA = ("Torta de chocolate — Tamaño: Mediana", 45000, 2, 1, 102)
ALFAJORES = ("Alfajor", 2500, 12, 5, None)


def test_una_cotizacion_reconocida_trae_cada_linea_el_total_y_el_cierre() -> None:
    text = quote_reply(_quote(_ready(*TORTA_MEDIANA), _ready(*ALFAJORES)), REPOSTERIA)

    lines = text.splitlines()
    torta = lines.index(_line_with(text, "Torta de chocolate — Tamaño: Mediana"))
    assert "2" in lines[torta + 1]
    assert "$ 90.000" in lines[torta + 1]  # 45.000 por 2, debajo de su producto
    alfajores = lines.index(_line_with(text, "Alfajor"))
    assert "12" in lines[alfajores + 1]
    assert "$ 30.000" in lines[alfajores + 1]
    assert "$ 120.000" in _line_with(text, "Total")
    assert text.rstrip().endswith(DONE)


def test_las_lineas_el_total_y_lo_pendiente_van_en_bloques_separados() -> None:
    # Decisión de producto del 25/11: los tres bloques se leían como uno solo.
    quote = _quote(_ready(*TORTA_MEDIANA), _pending("unas empanadas", ReviewReason.NO_RECONOCIDO))

    text = quote_reply(quote, REPOSTERIA)

    lines_block = _block_with(text, "Torta de chocolate — Tamaño: Mediana")
    total_block = _block_with(text, "Total")
    pending_block = _block_with(text, "unas empanadas")
    assert len({lines_block, total_block, pending_block}) == 3
    assert "Total" not in lines_block
    assert pending_block.splitlines()[0] == "Por revisar:"
    order = [text.index(b) for b in (lines_block, total_block, pending_block)]
    assert order == sorted(order)


def test_las_pendientes_citan_al_cliente_y_el_total_solo_suma_las_reconocidas() -> None:
    quote = _quote(
        _ready(*TORTA_MEDIANA),
        _pending("una docena de empanadas", ReviewReason.NO_RECONOCIDO),
        _pending("una torta de zanahoria", ReviewReason.FALTA_VARIANTE, product_id=2),
        _pending("cero alfajores", ReviewReason.CANTIDAD_INVALIDA, product_id=5),
    )

    text = quote_reply(quote, REPOSTERIA)

    assert "$ 90.000" in _line_with(text, "Total")
    assert "no lo encontré" in _line_with(text, "una docena de empanadas")
    assert "la cantidad no es válida" in _line_with(text, "cero alfajores")
    presentation = text.partition("una torta de zanahoria")[2]
    assert "¿qué presentación?" in presentation.splitlines()[0]
    # Las presentaciones de ese producto, y no las de otro.
    assert "Mediana" in presentation
    assert "Grande" in presentation
    assert "Pequeña" not in presentation  # solo la torta de chocolate la tiene
    assert DONE in text


def test_si_nada_se_reconocio_envia_el_catalogo_sin_total() -> None:
    quote = _quote(
        _pending("unas empanadas", ReviewReason.NO_RECONOCIDO),
        _pending("un tamal", ReviewReason.NO_RECONOCIDO),
    )

    text = quote_reply(quote, REPOSTERIA)

    assert "no lo encontré" in _line_with(text, "unas empanadas")
    assert catalog_text(REPOSTERIA) in text
    assert "Total" not in text


def test_un_mensaje_sin_pedido_explica_como_pedir() -> None:
    # PED-118, FR-001 (cambio aprobado por el autor el 2026-12-23): sin comandos.
    text = quote_reply(_quote(), REPOSTERIA)

    assert COMMAND.search(text) is None
    assert "Ver catálogo" in text
    assert "Total" not in text
    assert "$" not in text


@pytest.mark.parametrize(
    "outcome",
    [AiOutcome.TIMEOUT, AiOutcome.PROVIDER_ERROR, AiOutcome.INVALID_OUTPUT, AiOutcome.DISABLED],
    ids=lambda outcome: outcome.value,
)
def test_si_la_ia_no_respondio_bien_el_duenio_lo_revisara(outcome: AiOutcome) -> None:
    text = quote_reply(_quote(outcome=outcome), REPOSTERIA)

    assert text == REVIEW_TEXT
    assert text.startswith(REVIEW)


def test_si_la_ia_falla_la_respuesta_invita_al_catalogo_sin_comandos() -> None:
    # PED-118, decisión del autor del 2026-12-24 (research R10): el catálogo funciona sin la IA
    # (SC-003), así que el canal adjunta el botón y el texto lo ofrece para una cotización exacta.
    assert "Ver catálogo" in REVIEW_TEXT
    assert "cotización exacta" in REVIEW_TEXT
    assert COMMAND.search(REVIEW_TEXT) is None


CASES = {
    "reconocida": _quote(_ready(*TORTA_MEDIANA)),
    "pendientes": _quote(_ready(*TORTA_MEDIANA), _pending("empanadas", ReviewReason.NO_RECONOCIDO)),
    "nada_reconocido": _quote(_pending("empanadas", ReviewReason.NO_RECONOCIDO)),
    "sin_pedido": _quote(),
    "ia_caida": _quote(outcome=AiOutcome.PROVIDER_ERROR),
}


@pytest.mark.parametrize("quote", CASES.values(), ids=CASES.keys())
def test_ningun_mensaje_al_cliente_lleva_informacion_interna(quote: Quote) -> None:
    text = quote_reply(quote, REPOSTERIA)

    for internal in INTERNAL:
        assert internal not in text


@pytest.mark.parametrize(
    "quote",
    [CASES["reconocida"], CASES["pendientes"], CASES["nada_reconocido"], CASES["ia_caida"]],
    ids=["reconocida", "pendientes", "nada_reconocido", "ia_caida"],
)
def test_el_duenio_recibe_aviso_con_el_numero_y_el_enlace(quote: Quote) -> None:
    notice = owner_notice(quote, BASE_URL, customer_username="ana_reposteria")

    assert notice is not None
    assert f"n.º {QUOTE_ID}" in notice
    assert LINK in notice


def test_una_cotizacion_completa_tambien_avisa_al_duenio_sin_motivo() -> None:
    # PED-101: el dueño recibe toda cotización para confirmarla con el cliente.
    notice = owner_notice(CASES["reconocida"], BASE_URL, customer_username="ana_reposteria")

    assert notice is not None
    assert notice.splitlines()[0] == f"Cotización n.º {QUOTE_ID} por Telegram."
    assert "@ana_reposteria" in notice
    assert LINK in notice


def test_un_mensaje_sin_pedido_no_avisa_al_duenio() -> None:
    # Escenario 9: cero líneas no es una cotización que confirmar.
    assert owner_notice(CASES["sin_pedido"], BASE_URL, customer_username="ana_reposteria") is None


# Decisión de producto del 25/11: el aviso dice cómo contactar al cliente.


def test_el_aviso_lleva_el_usuario_de_telegram_del_cliente() -> None:
    notice = owner_notice(CASES["pendientes"], BASE_URL, customer_username="ana_reposteria")

    assert notice is not None
    assert "@ana_reposteria" in notice


def test_sin_usuario_el_aviso_lo_dice_en_vez_de_omitirlo() -> None:
    notice = owner_notice(CASES["pendientes"], BASE_URL, customer_username=None)

    assert notice is not None
    assert "El cliente no tiene usuario de Telegram" in notice
    assert "@" not in notice


# PED-112, ciclo 3 (T052): el aviso al dueño lleva el número por negocio, nunca el id.


def test_el_aviso_al_duenio_usa_el_numero_y_no_el_id() -> None:
    quote = _quote(_pending("empanadas", ReviewReason.NO_RECONOCIDO))
    quote.id, quote.number = 3, 1

    notice = owner_notice(quote, BASE_URL, customer_username="ana_reposteria")

    assert notice is not None
    assert notice.splitlines()[0].startswith("Cotización n.º 1 por Telegram")
    assert notice.splitlines()[-1] == f"Revísala: {BASE_URL}/cotizaciones/1"
    assert "n.º 3" not in notice
    assert "/cotizaciones/3" not in notice


# PED-117, escenario 5 (FR-007): sin productos, pero con datos de entrega, sí se avisa.


@pytest.mark.parametrize(
    "delivery",
    [
        pytest.param({"delivery_date": datetime.date(2026, 11, 28)}, id="fecha"),
        pytest.param({"delivery_time": datetime.time(15, 0)}, id="hora"),
        pytest.param({"delivery_mode": "recoger"}, id="modalidad"),
        pytest.param({"delivery_address": "Calle 10 # 5-20"}, id="direccion"),
        pytest.param({"delivery_date_needs_review": True}, id="fecha_por_revisar"),
        pytest.param({"delivery_time_needs_review": True}, id="hora_por_revisar"),
    ],
)
def test_solo_datos_de_entrega_avisa_al_duenio_con_el_motivo(delivery: dict[str, Any]) -> None:
    quote = _quote()
    for field, value in delivery.items():
        setattr(quote, field, value)

    notice = owner_notice(quote, BASE_URL, customer_username="ana_reposteria")

    assert notice is not None
    assert notice.splitlines()[0] == (
        f"Cotización n.º {QUOTE_ID} por Telegram: sin productos, solo datos de entrega."
    )
    assert LINK in notice


# PED-118, ciclo A5: textos sin comandos, resumen del catálogo y aviso al dueño (FR-001, R7)


def test_el_saludo_con_catalogo_ofrece_el_boton_sin_comandos() -> None:
    text = start_text(has_catalog=True)

    assert COMMAND.search(text) is None
    assert "Ver catálogo" in text


def test_la_guia_ofrece_el_boton_sin_comandos() -> None:
    assert COMMAND.search(NO_ORDER_TEXT) is None
    assert "Ver catálogo" in NO_ORDER_TEXT


def test_sin_catalogo_el_saludo_no_ofrece_el_boton() -> None:
    text = start_text(has_catalog=False)

    assert "Ver catálogo" not in text
    assert COMMAND.search(text) is None


def _catalog_quote() -> Quote:
    quote = _quote(_ready(*TORTA_MEDIANA), _ready(*ALFAJORES), outcome=AiOutcome.NOT_USED)
    quote.origin = QuoteOrigin.CATALOGO
    return quote


def test_el_resumen_del_catalogo_trae_cada_linea_y_el_total_de_la_cotizacion() -> None:
    quote = _catalog_quote()

    text = catalog_summary_text(quote)

    assert "Torta de chocolate — Tamaño: Mediana" in text
    assert "2 x $ 45.000 = $ 90.000" in text
    assert "Alfajor" in text
    assert "12 x $ 2.500 = $ 30.000" in text
    assert f"Total: {pesos(quote_total(quote))}" in text  # SC-004: el mismo total que ve el dueño
    assert "cotizaciones/" not in text
    assert "http" not in text
    assert COMMAND.search(text) is None


def test_el_aviso_de_un_pedido_del_catalogo_no_dice_que_la_ia_fallo() -> None:
    notice = owner_notice(
        _catalog_quote(), BASE_URL, customer_username="ana_reposteria", channel_label="WhatsApp"
    )

    assert notice is not None
    assert "la IA no pudo procesarla" not in notice
    assert notice.splitlines()[0] == f"Cotización n.º {QUOTE_ID} por WhatsApp."
    assert LINK in notice


@pytest.mark.parametrize(
    ("outcome", "failed"),
    [
        (AiOutcome.OK, False),
        (AiOutcome.NOT_USED, False),
        (AiOutcome.TIMEOUT, True),
        (AiOutcome.PROVIDER_ERROR, True),
        (AiOutcome.INVALID_OUTPUT, True),
        (AiOutcome.DISABLED, True),
    ],
)
def test_ai_failed_solo_es_verdadero_si_la_ia_se_consulto_y_no_respondio(
    outcome: AiOutcome, failed: bool
) -> None:
    assert ai_failed(_quote(outcome=outcome)) is failed


def test_una_cotizacion_del_catalogo_nunca_responde_que_el_duenio_revisara() -> None:
    assert not quote_reply(_catalog_quote(), REPOSTERIA).startswith(REVIEW)
