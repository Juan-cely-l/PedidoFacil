"""Canales de mensajería (PED-118, ciclo A5; research R2 y R3).

La Bot API se simula con `httpx2.MockTransport`: ninguna prueba llama a Telegram. Requisitos de
`web_app`: solo en chats privados y con una URL HTTPS (https://core.telegram.org/bots/api,
consultado el 2026-12-23).
"""

import asyncio
import json
from typing import Any

import httpx2
import pytest

from app.services.channels import CATALOG_BUTTON_TEXT, TelegramSender
from app.services.telegram import TelegramBot

TOKEN = "123456:token-de-prueba"  # noqa: S105  (valor falso de prueba)
HTTPS_URL = "https://pedidofacil.example/pedir/TOKEN"
HTTP_URL = "http://localhost:8000/pedir/TOKEN"


def _bot(sent: list[dict[str, Any]]) -> TelegramBot:
    def handle(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        return httpx2.Response(200, json={"ok": True, "result": {}})

    return TelegramBot(TOKEN, transport=httpx2.MockTransport(handle))


def test_send_message_con_teclado_lo_envia_en_reply_markup() -> None:
    sent: list[dict[str, Any]] = []
    markup: dict[str, object] = {"inline_keyboard": [[{"text": "Ver catálogo", "url": HTTPS_URL}]]}

    asyncio.run(_bot(sent).send_message(555, "hola", reply_markup=markup))

    assert sent == [{"chat_id": 555, "text": "hola", "reply_markup": markup}]


def test_send_message_sin_teclado_no_envia_reply_markup() -> None:
    """Pasa sin código nuevo. Sensibilidad verificada por mutación el 2026-12-24: enviando
    siempre `reply_markup`, falla con `AssertionError: assert [{'chat_id': ...arkup': None}] ==
    [{'chat_id': ...ext': 'hola'}]`.
    """
    sent: list[dict[str, Any]] = []

    asyncio.run(_bot(sent).send_message(555, "hola"))

    assert sent == [{"chat_id": 555, "text": "hola"}]


def test_el_texto_del_boton_es_ver_catalogo() -> None:
    """Pasa sin código nuevo. Sensibilidad verificada por mutación el 2026-12-24: con
    `CATALOG_BUTTON_TEXT = "Catálogo"`, falla con `AssertionError: assert 'Catálogo' == 'Ver
    catálogo'`.
    """
    assert CATALOG_BUTTON_TEXT == "Ver catálogo"


def test_en_un_chat_privado_con_https_el_boton_abre_la_mini_app() -> None:
    sent: list[dict[str, Any]] = []

    asyncio.run(
        TelegramSender(_bot(sent)).send_with_catalog_button("555", "hola", HTTPS_URL, private=True)
    )

    (message,) = sent
    assert message["chat_id"] == 555
    assert message["text"] == "hola"
    assert message["reply_markup"] == {
        "inline_keyboard": [[{"text": "Ver catálogo", "web_app": {"url": HTTPS_URL}}]]
    }


@pytest.mark.parametrize(
    ("url", "private"),
    [
        pytest.param(HTTPS_URL, False, id="grupo"),
        pytest.param(HTTP_URL, True, id="http"),
    ],
)
def test_en_un_grupo_o_con_http_el_boton_es_un_enlace(url: str, *, private: bool) -> None:
    sent: list[dict[str, Any]] = []

    asyncio.run(
        TelegramSender(_bot(sent)).send_with_catalog_button("555", "hola", url, private=private)
    )

    (message,) = sent
    assert message["reply_markup"] == {"inline_keyboard": [[{"text": "Ver catálogo", "url": url}]]}


def test_send_text_envia_el_texto_al_chat() -> None:
    sent: list[dict[str, Any]] = []

    asyncio.run(TelegramSender(_bot(sent)).send_text("555", "tu resumen"))

    assert sent == [{"chat_id": 555, "text": "tu resumen"}]
