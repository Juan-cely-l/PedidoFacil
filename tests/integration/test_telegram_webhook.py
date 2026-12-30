"""Webhook del bot de Telegram (specs/005-bot-telegram/spec.md, escenarios 1 a 4).

La Bot API se simula con `httpx2.MockTransport` y la IA con un `FunctionModel`: ninguna prueba
llama a Telegram ni a Gemini (constitución, principio II).
"""

import json
import logging
import re
from collections.abc import Iterator

import httpx2
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlmodel import Session, col, select

from app.config import Settings
from app.dependencies import get_quote_extractor
from app.models.catalog import ProductInput
from app.models.catalog_link import CatalogLink
from app.models.quote import AiOutcome, Quote, QuoteOrigin
from app.routers.telegram import SECRET_HEADER, WEBHOOK_PATH, get_telegram_bot
from app.services import catalog
from app.services.catalog_links import hash_token
from app.services.channels import TelegramSender
from app.services.telegram import TelegramBot
from app.services.telegram_replies import (
    EMPTY_CATALOG_TEXT,
    NO_ORDER_TEXT,
    REVIEW_TEXT,
    start_text,
)
from tests.doubles import (
    DEFAULT_TIMEOUT_SECONDS,
    EMPTY_EXTRACTION,
    OTHER_BUSINESS_QUOTES,
    SHORT_TIMEOUT_SECONDS,
    RecordingSender,
    ReferenceCatalog,
    ScriptedModel,
    SentToChannel,
    create_test_schema,
    extraction_model,
    failing_model,
    line_payload,
    occupy_first_quote_ids,
    quote_agent,
    seed_reference_catalog,
    slow_model,
)

SECRET = "secreto-de-prueba"  # noqa: S105  (valor falso de prueba)
TOKEN = "123456:token-de-prueba"  # noqa: S105  (valor falso de prueba)
CUSTOMER_CHAT = 555
# Un comando de Telegram: una barra seguida de una palabra (FR-001 de PED-118).
COMMAND = re.compile(r"/\w+")
OWNER_CHAT = 999


def _update(**message: object) -> dict[str, object]:
    """Una actualización de Telegram con un mensaje privado de un cliente."""
    base: dict[str, object] = {
        "message_id": 1,
        "date": 1_795_000_000,
        "chat": {"id": CUSTOMER_CHAT, "type": "private"},
        "from": {"id": CUSTOMER_CHAT, "is_bot": False, "first_name": "Cliente"},
    }
    return {"update_id": 1000, "message": {**base, **message}}


class BotApi:
    """Bot API simulada: registra cada petición y responde como Telegram."""

    def __init__(self) -> None:
        self.requests: list[httpx2.Request] = []
        self.fail_with: int | None = None  # un código de error simula a Telegram caído

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if self.fail_with is not None:
            return httpx2.Response(self.fail_with, json={"ok": False})
        return httpx2.Response(200, json={"ok": True, "result": {}})


@pytest.fixture
def bot_api() -> BotApi:
    return BotApi()


@pytest.fixture
def model() -> ScriptedModel:
    return extraction_model(EMPTY_EXTRACTION)


def _app(settings: Settings, bot_api: BotApi, model: ScriptedModel) -> FastAPI:
    from app.main import create_app  # noqa: PLC0415  (app.main crea la app al importarse)

    application = create_app(settings)
    create_test_schema(application.state.engine)
    bot = TelegramBot(TOKEN, transport=httpx2.MockTransport(bot_api.handle))
    application.dependency_overrides[get_telegram_bot] = lambda: bot
    # PED-118: el webhook envía por el canal registrado, que envuelve al mismo bot simulado.
    application.state.channel_senders = {"telegram": TelegramSender(bot)}
    agent = quote_agent(model)
    application.dependency_overrides[get_quote_extractor] = lambda: agent
    return application


@pytest.fixture
def telegram(
    test_settings: Settings, bot_api: BotApi, model: ScriptedModel
) -> Iterator[TestClient]:
    """Cliente sin sesión (Telegram no la tiene) sobre una app con el bot configurado."""
    settings = Settings(
        _env_file=None,
        environment="test",
        secret_key=test_settings.secret_key,
        telegram_bot_token=SecretStr(TOKEN),
        telegram_webhook_secret=SecretStr(SECRET),
        owner_telegram_chat_id=OWNER_CHAT,
    )
    with TestClient(_app(settings, bot_api, model)) as client:
        yield client


@pytest.mark.parametrize(
    "headers",
    [pytest.param({}, id="sin_cabecera"), pytest.param({SECRET_HEADER: "otro"}, id="otro_secreto")],
)
def test_sin_el_secreto_correcto_responde_401_y_no_procesa_nada(
    telegram: TestClient,
    bot_api: BotApi,
    model: ScriptedModel,
    headers: dict[str, str],
) -> None:
    response = telegram.post(
        WEBHOOK_PATH, json=_update(text="/catalogo"), headers=headers, follow_redirects=False
    )

    assert response.status_code == 401
    assert bot_api.requests == []
    assert model.calls == 0


def test_con_el_bot_sin_configurar_responde_404(
    test_settings: Settings, bot_api: BotApi, model: ScriptedModel
) -> None:
    with TestClient(_app(test_settings, bot_api, model)) as client:
        response = client.post(
            WEBHOOK_PATH,
            json=_update(text="/catalogo"),
            headers={SECRET_HEADER: SECRET},
            follow_redirects=False,
        )

    # Un 404 propio, no el de una ruta inexistente ({"detail": "Not Found"}).
    assert response.status_code == 404
    assert response.json() == {"detail": "El bot de Telegram no está configurado"}
    assert bot_api.requests == []


@pytest.mark.parametrize(
    "update",
    [
        pytest.param(_update(sticker={"file_id": "x"}), id="sticker"),
        pytest.param(
            {"update_id": 1001, "edited_message": _update(text="otra cosa")["message"]},
            id="mensaje_editado",
        ),
    ],
)
def test_una_actualizacion_sin_texto_responde_200_sin_llamar_a_la_ia(
    telegram: TestClient, model: ScriptedModel, update: dict[str, object]
) -> None:
    _seed(telegram)
    response = telegram.post(
        WEBHOOK_PATH, json=update, headers={SECRET_HEADER: SECRET}, follow_redirects=False
    )

    assert response.status_code == 200
    assert model.calls == 0
    # Contraste: un texto en la misma app sí llega a la IA. Sin esto, la aserción de arriba
    # pasaría con cualquier webhook que no hiciera nada.
    _post(telegram, "dos tortas medianas")
    assert model.calls == 1


# Fase 2: comandos (escenarios 5 y 6). La IA no interviene.


def _sent(bot_api: BotApi) -> list[dict[str, object]]:
    """Los `sendMessage` que recibió la Bot API simulada, en orden."""
    sent = []
    for request in bot_api.requests:
        assert request.url.path == f"/bot{TOKEN}/sendMessage"
        sent.append(json.loads(request.content))
    return sent


def _catalog_button(message: dict[str, object]) -> tuple[str, str]:
    """El único botón del mensaje: «Ver catálogo», con su tipo (`web_app` o `url`) y su URL.

    Falla si el mensaje no trae `reply_markup` o trae otro teclado (PED-118, FR-001, R2).
    """
    assert "reply_markup" in message, "el mensaje no trae el botón «Ver catálogo»"
    markup = message["reply_markup"]
    assert isinstance(markup, dict)
    ((button,),) = markup["inline_keyboard"]
    assert button["text"] == "Ver catálogo"
    (kind,) = set(button) - {"text"}
    if kind == "web_app":
        return kind, str(button["web_app"]["url"])
    assert kind == "url"
    return kind, str(button["url"])


def _links(client: TestClient) -> list[CatalogLink]:
    """Los enlaces del catálogo guardados, en orden de creación."""
    app = client.app
    assert isinstance(app, FastAPI)
    with Session(app.state.engine) as session:
        return list(session.exec(select(CatalogLink).order_by(col(CatalogLink.id))).all())


def _post(client: TestClient, text: str) -> None:
    response = client.post(
        WEBHOOK_PATH,
        json=_update(text=text),
        headers={SECRET_HEADER: SECRET},
        follow_redirects=False,
    )
    assert response.status_code == 200


def test_catalogo_responde_al_chat_con_los_items_y_sus_precios(
    telegram: TestClient, bot_api: BotApi, model: ScriptedModel
) -> None:
    app = telegram.app
    assert isinstance(app, FastAPI)
    with Session(app.state.engine) as session:
        seed_reference_catalog(session)

    _post(telegram, "/catalogo")

    (message,) = _sent(bot_api)
    assert message["chat_id"] == CUSTOMER_CHAT
    text = str(message["text"])
    assert "\nTorta de chocolate\n" in text  # el producto, en su propia línea
    mediana = next(line for line in text.splitlines() if "Mediana" in line)
    assert "$ 45.000" in mediana
    assert "Café" in text
    assert "parse_mode" not in message  # texto plano (D6)
    assert model.calls == 0


def test_catalogo_vacio_responde_que_no_hay_productos(
    telegram: TestClient, bot_api: BotApi, model: ScriptedModel
) -> None:
    _post(telegram, "/catalogo")

    (message,) = _sent(bot_api)
    assert message["text"] == "Todavía no hay productos disponibles."
    assert model.calls == 0


@pytest.mark.parametrize("command", ["/start", "/ayuda", "/loquesea"])
def test_start_y_los_comandos_desconocidos_responden_el_saludo(
    telegram: TestClient, bot_api: BotApi, model: ScriptedModel, command: str
) -> None:
    # Un comando desconocido no se manda a la IA: gastaría cuota en algo que no es un pedido.
    # Con el catálogo vacío no va el botón (FR-001); ese caso lo prueba el ciclo A6 (d).
    _seed(telegram)
    _post(telegram, command)

    (message,) = _sent(bot_api)
    assert message["chat_id"] == CUSTOMER_CHAT
    # PED-118, FR-001 (cambio aprobado por el autor el 2026-12-23): ningún comando en el texto,
    # y el botón «Ver catálogo» en reply_markup.
    assert COMMAND.search(str(message["text"])) is None
    assert message["text"] == start_text(has_catalog=True)
    _catalog_button(message)
    assert model.calls == 0


# Fase 3: cotizar (escenarios 7 a 14)


def _seed(client: TestClient) -> ReferenceCatalog:
    app = client.app
    assert isinstance(app, FastAPI)
    with Session(app.state.engine) as session:
        return seed_reference_catalog(session)


def _use(client: TestClient, model: ScriptedModel | None) -> None:
    """Sustituye el extractor; `None` es la IA desactivada."""
    app = client.app
    assert isinstance(app, FastAPI)
    agent = quote_agent(model) if model is not None else None
    app.dependency_overrides[get_quote_extractor] = lambda: agent


def _model(*lines: dict[str, object]) -> ScriptedModel:
    return extraction_model({**EMPTY_EXTRACTION, "lines": list(lines)})


def _to(bot_api: BotApi, chat_id: int) -> list[str]:
    """Los textos enviados a un chat, en orden."""
    return [str(m["text"]) for m in _sent(bot_api) if m["chat_id"] == chat_id]


def _stored(client: TestClient, message: str) -> Quote:
    """La cotización guardada para ese mensaje, por su contenido y no por su posición."""
    app = client.app
    assert isinstance(app, FastAPI)
    with Session(app.state.engine) as session:
        (quote,) = session.exec(select(Quote).where(Quote.customer_message == message)).all()
        assert quote.id is not None
        _ = quote.lines  # cargadas antes de cerrar la sesión
        return quote


def test_una_cotizacion_reconocida_responde_precios_y_total_y_avisa_al_duenio(
    telegram: TestClient, bot_api: BotApi
) -> None:
    ref = _seed(telegram)
    _use(
        telegram,
        _model(
            line_payload(ref.torta_id, ref.mediana_id, 2, "dos tortas medianas"),
            line_payload(ref.cafe_id, None, 1, "un cafe"),
        ),
    )

    _post(telegram, "dos tortas medianas y un cafe")

    (reply,) = _to(bot_api, CUSTOMER_CHAT)
    assert "$ 90.000" in reply
    assert "$ 3.500" in reply
    assert "$ 93.500" in reply
    assert "El negocio ya recibió tu cotización y te escribirá para confirmarla." in reply
    # PED-101: el dueño recibe aviso de toda cotización, también de la completa.
    (notice,) = _to(bot_api, OWNER_CHAT)
    quote_id = _stored(telegram, "dos tortas medianas y un cafe").id
    assert f"http://testserver/cotizaciones/{quote_id}" in notice
    assert "cotizaciones/" not in reply  # FR-03: el enlace es solo para el dueño


def test_un_precio_distinto_en_el_mensaje_no_cambia_el_del_catalogo(
    telegram: TestClient, bot_api: BotApi
) -> None:
    # Principio V. El mensaje dice 40 mil y el catálogo 45.000: solo con precios distintos se
    # puede saber de dónde salió el de la respuesta.
    ref = _seed(telegram)
    message = "me dijeron que la torta mediana estaba a 40 mil, me llevo una"
    model = _model(line_payload(ref.torta_id, ref.mediana_id, 1, message))
    _use(telegram, model)

    _post(telegram, message)

    (reply,) = _to(bot_api, CUSTOMER_CHAT)
    assert "$ 45.000" in reply
    assert "40.000" not in reply
    assert "40 mil" in model.user_prompt  # la IA sí vio el precio del mensaje
    (line,) = _stored(telegram, message).lines
    assert line.unit_price == 45000


def test_lo_no_reconocido_se_explica_al_cliente_y_se_avisa_al_duenio(
    telegram: TestClient, bot_api: BotApi
) -> None:
    ref = _seed(telegram)
    message = "una docena de empanadas y un cafe"
    _use(
        telegram,
        _model(
            line_payload(None, None, 12, "una docena de empanadas"),
            line_payload(ref.cafe_id, None, 1, "un cafe"),
        ),
    )

    _post(telegram, message)

    (reply,) = _to(bot_api, CUSTOMER_CHAT)
    empanadas = next(line for line in reply.splitlines() if "una docena de empanadas" in line)
    assert "no lo encontré" in empanadas
    assert "$ 3.500" in reply  # el café se cotiza igual
    quote_id = _stored(telegram, message).id
    (notice,) = _to(bot_api, OWNER_CHAT)
    assert f"http://testserver/cotizaciones/{quote_id}" in notice
    assert "cotizaciones/" not in reply  # FR-03: el enlace interno es solo para el dueño


def test_un_mensaje_sin_pedido_explica_como_pedir_sin_avisar_al_duenio(
    telegram: TestClient, bot_api: BotApi
) -> None:
    _seed(telegram)
    _use(telegram, _model())

    _post(telegram, "buenas tardes, estan abiertos hoy?")

    (reply,) = _to(bot_api, CUSTOMER_CHAT)
    # PED-118, FR-001 (cambio aprobado por el autor el 2026-12-23): ningún comando en el texto,
    # y el botón «Ver catálogo» en reply_markup.
    assert COMMAND.search(reply) is None
    (message,) = _sent(bot_api)
    _catalog_button(message)
    assert _to(bot_api, OWNER_CHAT) == []


# PED-118: desde el ciclo A6 invita al catálogo (research R10); se compara con la constante.
REVIEW = REVIEW_TEXT


@pytest.mark.parametrize("case", ["tiempo_agotado", "error_503", "ia_desactivada"])
def test_si_la_ia_falla_el_cliente_sabe_que_el_duenio_revisara_y_se_le_avisa(
    telegram: TestClient, bot_api: BotApi, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    _seed(telegram)
    app = telegram.app
    assert isinstance(app, FastAPI)
    # PED-121: el tiempo corto solo donde se espera que se agote; los demás, sin carrera.
    timeout = SHORT_TIMEOUT_SECONDS if case == "tiempo_agotado" else DEFAULT_TIMEOUT_SECONDS
    settings = app.state.settings.model_copy(update={"ai_timeout_seconds": timeout})
    monkeypatch.setattr(app.state, "settings", settings)
    models = {
        "tiempo_agotado": slow_model(1),
        "error_503": failing_model(503),
        "ia_desactivada": None,
    }
    _use(telegram, models[case])
    message = "dos tortas medianas"

    _post(telegram, message)

    assert _to(bot_api, CUSTOMER_CHAT) == [REVIEW]
    quote_id = _stored(telegram, message).id
    (notice,) = _to(bot_api, OWNER_CHAT)
    assert f"http://testserver/cotizaciones/{quote_id}" in notice


def test_un_mensaje_demasiado_largo_no_llega_a_la_ia(
    telegram: TestClient, bot_api: BotApi, model: ScriptedModel
) -> None:
    _seed(telegram)

    _post(telegram, "torta " * 400)  # 2.400 caracteres

    assert model.calls == 0
    (reply,) = _to(bot_api, CUSTOMER_CHAT)
    assert "más corto" in reply


def test_si_nada_se_reconoce_un_catalogo_largo_llega_partido_en_varios_mensajes(
    telegram: TestClient, bot_api: BotApi
) -> None:
    app = telegram.app
    assert isinstance(app, FastAPI)
    with Session(app.state.engine) as session:
        for n in range(1, 151):
            catalog.create_product(
                session,
                ProductInput(name=f"Producto de prueba número {n:03d}", price=1000),
                business_id=1,
            )
    _use(telegram, _model(line_payload(None, None, 1, "unas empanadas")))

    _post(telegram, "unas empanadas")

    replies = _to(bot_api, CUSTOMER_CHAT)
    assert len(replies) > 1
    assert all(len(reply) <= 4096 for reply in replies)
    joined = "\n".join(replies)
    assert "Producto de prueba número 001" in joined
    assert "Producto de prueba número 150" in joined
    assert len(_to(bot_api, OWNER_CHAT)) == 1


def test_si_telegram_falla_se_registra_solo_el_tipo_y_responde_200(
    telegram: TestClient, bot_api: BotApi, app_log: pytest.LogCaptureFixture
) -> None:
    bot_api.fail_with = 500

    response = telegram.post(
        WEBHOOK_PATH,
        json=_update(text="/catalogo"),
        headers={SECRET_HEADER: SECRET},
        follow_redirects=False,
    )

    assert response.status_code == 200
    (record,) = [r for r in app_log.records if r.levelno >= logging.WARNING]
    assert "HTTPStatusError" in record.getMessage()
    assert record.exc_info is None
    assert TOKEN not in app_log.text  # la URL de la Bot API lleva el token


def test_ningun_log_lleva_el_texto_el_nombre_ni_el_chat_del_cliente(
    telegram: TestClient, bot_api: BotApi, app_log: pytest.LogCaptureFixture
) -> None:
    app_log.set_level(logging.DEBUG)
    ref = _seed(telegram)
    message = "MENSAJE-CENTINELA dos tortas medianas"
    _use(telegram, _model(line_payload(ref.torta_id, ref.mediana_id, 2, message)))
    chat_id = 777000111
    update = _update(text=message)
    update["message"] = {
        **update["message"],  # type: ignore[dict-item]
        "chat": {"id": chat_id, "type": "private"},
        "from": {
            "id": chat_id,
            "is_bot": False,
            "first_name": "NOMBRE-CENTINELA",
            "username": "usuario_centinela",
        },
    }

    response = telegram.post(
        WEBHOOK_PATH, json=update, headers={SECRET_HEADER: SECRET}, follow_redirects=False
    )

    assert response.status_code == 200
    assert len(_to(bot_api, chat_id)) == 1  # el flujo corrió de verdad
    for secret in ("MENSAJE-CENTINELA", "NOMBRE-CENTINELA", "usuario_centinela", str(chat_id)):
        assert secret not in app_log.text


# Huecos decididos el 2026-11-24: sin chat del dueño y sin catálogo


def test_sin_chat_del_duenio_el_aviso_se_omite_y_el_cliente_recibe_su_respuesta(
    test_settings: Settings, bot_api: BotApi, model: ScriptedModel
) -> None:
    settings = Settings(
        _env_file=None,
        environment="test",
        secret_key=test_settings.secret_key,
        telegram_bot_token=SecretStr(TOKEN),
        telegram_webhook_secret=SecretStr(SECRET),
    )
    assert settings.owner_telegram_chat_id is None
    with TestClient(_app(settings, bot_api, model)) as client:
        ref = _seed(client)
        # Un no reconocido: con chat del dueño, este caso sí lo avisaría.
        _use(
            client,
            _model(
                line_payload(None, None, 12, "una docena de empanadas"),
                line_payload(ref.cafe_id, None, 1, "un cafe"),
            ),
        )

        _post(client, "una docena de empanadas y un cafe")

    (reply,) = _to(bot_api, CUSTOMER_CHAT)
    assert "no lo encontré" in reply
    # Ningún mensaje fue a otro chat: el aviso se omitió, no se mandó a ninguna parte.
    assert {m["chat_id"] for m in _sent(bot_api)} == {CUSTOMER_CHAT}


def test_con_el_catalogo_vacio_responde_que_no_hay_productos_sin_avisar_al_duenio(
    telegram: TestClient, bot_api: BotApi, model: ScriptedModel
) -> None:
    # Sin _seed: no hay nada cotizable, así que el servicio lanza NothingToQuoteError.
    _post(telegram, "dos tortas medianas")

    assert _to(bot_api, CUSTOMER_CHAT) == ["Todavía no hay productos disponibles."]
    assert _to(bot_api, OWNER_CHAT) == []
    assert model.calls == 0  # el servicio lo rechaza antes de llamar a la IA


# Decisión de producto del 25/11: el aviso al dueño lleva el @usuario del cliente.


@pytest.mark.parametrize(
    ("sender", "expected"),
    [
        pytest.param(
            {
                "id": CUSTOMER_CHAT,
                "is_bot": False,
                "first_name": "Ana",
                "username": "ana_reposteria",
            },
            "@ana_reposteria",
            id="con_usuario",
        ),
        pytest.param(
            {"id": CUSTOMER_CHAT, "is_bot": False, "first_name": "Ana"},
            "El cliente no tiene usuario de Telegram",
            id="sin_usuario",
        ),
    ],
)
def test_el_aviso_al_duenio_dice_como_contactar_al_cliente(
    telegram: TestClient, bot_api: BotApi, sender: dict[str, object], expected: str
) -> None:
    _seed(telegram)
    _use(telegram, _model(line_payload(None, None, 12, "una docena de empanadas")))
    update = _update(text="una docena de empanadas")
    update["message"] = {**update["message"], "from": sender}  # type: ignore[dict-item]

    response = telegram.post(
        WEBHOOK_PATH, json=update, headers={SECRET_HEADER: SECRET}, follow_redirects=False
    )

    assert response.status_code == 200
    (notice,) = _to(bot_api, OWNER_CHAT)
    assert expected in notice
    # El @usuario es para el dueño: el cliente no lo recibe de vuelta.
    assert all("@" not in reply for reply in _to(bot_api, CUSTOMER_CHAT))


# PED-112, ciclo 3 (T052): el aviso al dueño lleva el número por negocio, nunca el id.


def test_el_aviso_al_duenio_enlaza_el_numero_aunque_el_id_sea_otro(
    telegram: TestClient, bot_api: BotApi
) -> None:
    app = telegram.app
    assert isinstance(app, FastAPI)
    with Session(app.state.engine) as session:
        occupy_first_quote_ids(session)
    ref = _seed(telegram)
    _use(telegram, _model(line_payload(ref.cafe_id, None, 1, "un cafe")))

    _post(telegram, "un cafe")

    stored = _stored(telegram, "un cafe")
    assert (stored.id, stored.number) == (OTHER_BUSINESS_QUOTES + 1, 1)
    (notice,) = _to(bot_api, OWNER_CHAT)
    assert notice.splitlines()[0] == "Cotización n.º 1 por Telegram."
    assert notice.splitlines()[-1] == "Revísala: http://testserver/cotizaciones/1"
    assert f"/cotizaciones/{stored.id}" not in notice
    assert f"n.º {stored.id}" not in notice


# PED-117 (specs/008-mensajes-sin-pedido): un saludo o un mensaje sin pedido no se guarda.

NO_DELIVERY_REASON = "sin productos, solo datos de entrega"


def _quote_count(client: TestClient) -> int:
    app = client.app
    assert isinstance(app, FastAPI)
    with Session(app.state.engine) as session:
        return len(session.exec(select(Quote)).all())


@pytest.mark.parametrize("ai", ["activa", "caida"])
@pytest.mark.parametrize("message", ["hola", "Buenas tardes!!", "hola 👋"])
def test_escenario_1_un_saludo_recibe_la_bienvenida_sin_guardar_ni_avisar(
    telegram: TestClient, bot_api: BotApi, message: str, ai: str
) -> None:
    ref = _seed(telegram)
    model = _model(line_payload(ref.cafe_id, None, 1)) if ai == "activa" else failing_model(503)
    _use(telegram, model)

    _post(telegram, message)

    assert _to(bot_api, CUSTOMER_CHAT) == [start_text()]
    assert _to(bot_api, OWNER_CHAT) == []
    assert _quote_count(telegram) == 0
    assert model.calls == 0


def test_con_el_catalogo_vacio_un_saludo_recibe_que_no_hay_productos(
    telegram: TestClient, bot_api: BotApi, model: ScriptedModel
) -> None:
    """Regresión: pasa con el código actual, porque el catálogo se revisa antes de la IA.

    Sensibilidad verificada por mutación el 2026-12-23: con `is_greeting` antes de `_prepare` en
    `quote_channel_message`, falla con `AssertionError: assert ['¡Hola! Escr...e /catalogo.'] ==
    ['Todavía no ...disponibles.']`.
    """
    _post(telegram, "hola")

    assert _to(bot_api, CUSTOMER_CHAT) == [EMPTY_CATALOG_TEXT]
    assert _to(bot_api, OWNER_CHAT) == []
    assert _quote_count(telegram) == 0
    assert model.calls == 0


def test_escenario_2_un_mensaje_sin_pedido_recibe_la_guia_sin_guardar_ni_avisar(
    telegram: TestClient, bot_api: BotApi
) -> None:
    _seed(telegram)
    model = _model()
    _use(telegram, model)

    _post(telegram, "¿hasta qué hora atienden?")

    assert _to(bot_api, CUSTOMER_CHAT) == [NO_ORDER_TEXT]
    assert _to(bot_api, OWNER_CHAT) == []
    assert _quote_count(telegram) == 0
    assert model.calls == 1


def test_escenario_3_un_saludo_con_pedido_se_cotiza_y_avisa(
    telegram: TestClient, bot_api: BotApi
) -> None:
    """Regresión: pasa con el código actual.

    Sensibilidad verificada por mutación el 2026-12-23: con `_GREETING.match` en lugar de
    `fullmatch` en `is_greeting`, falla con `AssertionError: assert 'Pan' in '¡Hola!
    Escríbeme…'`.
    """
    app = telegram.app
    assert isinstance(app, FastAPI)
    _seed(telegram)
    with Session(app.state.engine) as session:
        pan = catalog.create_product(session, ProductInput(name="Pan", price=1500), business_id=1)
        pan_id = pan.id
    message = "hola, quiero 2 panes"
    _use(telegram, _model(line_payload(pan_id, None, 2, "2 panes")))

    _post(telegram, message)

    (reply,) = _to(bot_api, CUSTOMER_CHAT)
    assert "Pan" in reply
    assert "$ 3.000" in reply
    quote = _stored(telegram, message)
    (notice,) = _to(bot_api, OWNER_CHAT)
    assert f"http://testserver/cotizaciones/{quote.number}" in notice


def test_escenario_5_solo_datos_de_entrega_recibe_la_guia_se_guarda_y_avisa(
    telegram: TestClient, bot_api: BotApi
) -> None:
    """Regresión: pasa con el código actual (el aviso llegó en el ciclo 3).

    Sensibilidad verificada por mutación el 2026-12-23: sin `_found_delivery` en la decisión
    (`and True`), falla con `ValueError: not enough values to unpack (expected 1, got 0)`, porque
    no se guardó ninguna cotización.
    """
    _seed(telegram)
    message = "para el sábado a las 3"
    _use(
        telegram,
        extraction_model(
            {
                **EMPTY_EXTRACTION,
                "delivery_date": {"kind": "weekday", "weekday": 5},
                "delivery_time": "a las 3",
            }
        ),
    )

    _post(telegram, message)

    assert _to(bot_api, CUSTOMER_CHAT) == [NO_ORDER_TEXT]
    quote = _stored(telegram, message)
    assert quote.lines == []
    (notice,) = _to(bot_api, OWNER_CHAT)
    assert NO_DELIVERY_REASON in notice


def test_escenario_6_con_la_ia_caida_un_mensaje_con_pedido_se_guarda_y_avisa(
    telegram: TestClient, bot_api: BotApi
) -> None:
    """Regresión: pasa con el código actual. Sensibilidad verificada por mutación el 2026-12-23:

    - descartando como «sin pedido» también con la IA caída (sin `answer.outcome is
      AiOutcome.OK` en la decisión), falla con `AssertionError: assert ['No encontré...que
      tenemos.'] == ['Recibimos t...lo revisará.']`;
    - con `_GREETING.match` en lugar de `fullmatch`, falla con `AssertionError: assert ['¡Hola!
      Escr...e /catalogo.'] == ['Recibimos t...lo revisará.']`.
    """
    _seed(telegram)
    message = "hola, quiero pan"
    _use(telegram, failing_model(503))

    _post(telegram, message)

    assert _to(bot_api, CUSTOMER_CHAT) == [REVIEW]
    _stored(telegram, message)
    (notice,) = _to(bot_api, OWNER_CHAT)
    assert "la IA no pudo procesarla" in notice


@pytest.mark.parametrize(
    "message",
    ["Hola, buenas tardes!", "¿hasta qué hora atienden el domingo?"],
    ids=["saludo", "sin_pedido"],
)
def test_un_mensaje_descartado_no_deja_en_los_logs_el_texto_ni_el_usuario(
    telegram: TestClient, bot_api: BotApi, app_log: pytest.LogCaptureFixture, message: str
) -> None:
    """Regresión: pasa con el código actual.

    Sensibilidad verificada por mutación el 2026-12-23: con `logger.info("Mensaje recibido: %s
    de %s", text, username)` en `_Reply._quote`, fallan los dos casos con `AssertionError: assert
    'Hola, buenas tardes!' not in 'INFO     pe...'` (y su par del mensaje sin pedido).
    """
    app_log.set_level(logging.DEBUG)
    _seed(telegram)
    _use(telegram, _model())
    update = _update(text=message)
    update["message"] = {
        **update["message"],  # type: ignore[dict-item]
        "from": {"id": CUSTOMER_CHAT, "is_bot": False, "username": "usuario_centinela"},
    }

    response = telegram.post(
        WEBHOOK_PATH, json=update, headers={SECRET_HEADER: SECRET}, follow_redirects=False
    )

    assert response.status_code == 200
    assert len(_to(bot_api, CUSTOMER_CHAT)) == 1  # el flujo corrió de verdad
    assert message not in app_log.text
    assert "usuario_centinela" not in app_log.text


# PED-118, ciclo A6 (specs/007-catalogo-con-fotos, FR-001, FR-014, historia 1, escenario 1): el
# bot adjunta el botón «Ver catálogo» y emite un enlace nuevo para ese chat y ese negocio.

HTTPS_BASE_URL = "https://pedidos.example"
USERNAME = "ana_reposteria"


@pytest.fixture
def telegram_https(
    test_settings: Settings, bot_api: BotApi, model: ScriptedModel
) -> Iterator[TestClient]:
    """Como `telegram`, con una URL pública `https`: la única que admite `web_app` (R2)."""
    settings = Settings(
        _env_file=None,
        environment="test",
        secret_key=test_settings.secret_key,
        telegram_bot_token=SecretStr(TOKEN),
        telegram_webhook_secret=SecretStr(SECRET),
        owner_telegram_chat_id=OWNER_CHAT,
        public_base_url=HTTPS_BASE_URL,
    )
    with TestClient(_app(settings, bot_api, model)) as client:
        yield client


def _post_from(
    client: TestClient, text: str, *, chat: dict[str, object], username: str | None = USERNAME
) -> None:
    """Un mensaje desde `chat` (privado o grupo), con o sin @usuario."""
    sender: dict[str, object] = {"id": 4242, "is_bot": False, "first_name": "Ana"}
    if username is not None:
        sender["username"] = username
    update = _update(text=text)
    update["message"] = {**update["message"], "chat": chat, "from": sender}  # type: ignore[dict-item]
    response = client.post(
        WEBHOOK_PATH, json=update, headers={SECRET_HEADER: SECRET}, follow_redirects=False
    )
    assert response.status_code == 200


def _token(url: str, base_url: str) -> str:
    """El token de la URL del botón, que debe ser exactamente `{base_url}/pedir/{token}`."""
    prefix = f"{base_url}/pedir/"
    assert url.startswith(prefix)
    token = url.removeprefix(prefix)
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}", token)
    return token


def test_a6_a_un_saludo_trae_el_boton_web_app_y_crea_el_enlace_de_ese_chat(
    telegram_https: TestClient, bot_api: BotApi
) -> None:
    _seed(telegram_https)

    _post_from(telegram_https, "hola", chat={"id": CUSTOMER_CHAT, "type": "private"})

    (message,) = _sent(bot_api)
    assert message["chat_id"] == CUSTOMER_CHAT
    assert message["text"] == start_text(has_catalog=True)
    kind, url = _catalog_button(message)
    assert kind == "web_app"  # chat privado y https: se abre dentro de Telegram
    token = _token(url, HTTPS_BASE_URL)
    (link,) = _links(telegram_https)
    assert link.token_hash == hash_token(token)  # el botón abre justo el enlace guardado
    assert (link.business_id, link.channel, link.chat_ref) == (1, "telegram", str(CUSTOMER_CHAT))
    assert link.customer_username == USERNAME
    assert link.quote_count == 0


@pytest.mark.parametrize(
    ("text", "extraction"),
    [
        pytest.param("¿hasta qué hora atienden?", EMPTY_EXTRACTION, id="guia"),
        pytest.param(
            "para el sábado a las 3",
            {
                **EMPTY_EXTRACTION,
                "delivery_date": {"kind": "weekday", "weekday": 5},
                "delivery_time": "a las 3",
            },
            id="guia_con_datos_de_entrega",
        ),
        pytest.param("/catalogo", EMPTY_EXTRACTION, id="comando_catalogo"),
        pytest.param("/catalogo@PedidoFacilBot", EMPTY_EXTRACTION, id="comando_en_grupo"),
    ],
)
def test_a6_b_la_guia_y_catalogo_traen_el_boton(
    telegram: TestClient, bot_api: BotApi, text: str, extraction: dict[str, object]
) -> None:
    # La guía (NO_ORDER_TEXT) dice «Toca "Ver catálogo"»: sin el botón, el texto mentiría.
    _seed(telegram)
    _use(telegram, extraction_model(extraction))

    _post(telegram, text)

    (message,) = [m for m in _sent(bot_api) if m["chat_id"] == CUSTOMER_CHAT]
    kind, url = _catalog_button(message)
    assert kind == "url"  # la URL de pruebas es http: web_app no la admite (R2)
    (link,) = _links(telegram)
    assert link.token_hash == hash_token(_token(url, "http://testserver"))
    assert all("reply_markup" not in m for m in _sent(bot_api) if m["chat_id"] == OWNER_CHAT)


def test_a6_c_un_pedido_en_el_que_nada_se_reconocio_trae_el_boton_y_el_aviso_no(
    telegram: TestClient, bot_api: BotApi
) -> None:
    _seed(telegram)
    _use(telegram, _model(line_payload(None, None, 12, "una docena de empanadas")))

    _post(telegram, "una docena de empanadas")

    (message,) = [m for m in _sent(bot_api) if m["chat_id"] == CUSTOMER_CHAT]
    assert "no lo encontré" in str(message["text"])
    _catalog_button(message)
    assert len(_links(telegram)) == 1
    (notice,) = [m for m in _sent(bot_api) if m["chat_id"] == OWNER_CHAT]
    assert "reply_markup" not in notice  # el botón es para el cliente, no para el dueño


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param("/start", start_text(has_catalog=False), id="start"),
        pytest.param("/loquesea", start_text(has_catalog=False), id="comando_desconocido"),
        pytest.param("/catalogo", EMPTY_CATALOG_TEXT, id="comando_catalogo"),
        pytest.param("hola", EMPTY_CATALOG_TEXT, id="saludo"),
        pytest.param("dos tortas medianas", EMPTY_CATALOG_TEXT, id="pedido"),
    ],
)
def test_a6_d_con_el_catalogo_vacio_ningun_mensaje_lleva_el_boton_ni_crea_enlace(
    telegram: TestClient, bot_api: BotApi, text: str, expected: str
) -> None:
    """`start` y `comando_desconocido` tuvieron rojo natural; los otros tres pasaban sin código
    nuevo. Sensibilidad verificada por mutación el 2026-12-24 en `app/routers/telegram.py`:

    - `comando_catalogo`: con `return catalog_text(items), True` en `_command`, falla con
      `AssertionError: assert 'reply_markup' not in {'chat_id': 555, 'text': 'Todavía no hay
      productos disponibles.', 'reply_markup': {...}}`;
    - `saludo` y `pedido`: con `return EMPTY_CATALOG_TEXT, None, True` ante
      `NothingToQuoteError`, fallan los dos con el mismo `AssertionError`.
    """
    # Sin _seed: el catálogo está vacío (FR-001, única excepción; caso límite «Catálogo vacío»).
    _post(telegram, text)

    (message,) = _sent(bot_api)
    assert message["text"] == expected
    assert "Ver catálogo" not in str(message["text"])
    assert "reply_markup" not in message
    assert _links(telegram) == []


def test_a6_e_un_pedido_por_texto_libre_sigue_igual_sin_boton_ni_enlace(
    telegram: TestClient, bot_api: BotApi
) -> None:
    """Regresión (FR-014): una cotización reconocida responde lo mismo que antes, sin botón, y se
    guarda como mensaje.

    Pasaba sin código nuevo. Sensibilidad verificada por mutación el 2026-12-24: con `return
    quote_reply(quote, items), notice, True` en `_Reply._quote` (botón en toda cotización
    guardada), falla con `AssertionError: assert 'reply_markup' not in {'chat_id': 555, 'text':
    'Tu cotización\n...', 'reply_markup': {'inline_keyboard': [[{'text': 'Ver catálogo', ...}]]}}`.
    """
    ref = _seed(telegram)
    message = "dos tortas medianas y un cafe"
    _use(
        telegram,
        _model(
            line_payload(ref.torta_id, ref.mediana_id, 2, "dos tortas medianas"),
            line_payload(ref.cafe_id, None, 1, "un cafe"),
        ),
    )

    _post(telegram, message)

    (reply,) = [m for m in _sent(bot_api) if m["chat_id"] == CUSTOMER_CHAT]
    text = str(reply["text"])
    assert "$ 93.500" in text
    assert "El negocio ya recibió tu cotización y te escribirá para confirmarla." in text
    assert "reply_markup" not in reply
    assert _links(telegram) == []
    quote = _stored(telegram, message)
    assert quote.origin == QuoteOrigin.MENSAJE
    assert quote.ai_outcome == AiOutcome.OK
    (notice,) = _to(bot_api, OWNER_CHAT)
    assert notice.splitlines()[0] == f"Cotización n.º {quote.number} por Telegram."


@pytest.mark.parametrize(
    "chat",
    [
        pytest.param({"id": -100200300, "type": "group"}, id="grupo"),
        pytest.param({"id": -100200300, "type": "supergroup"}, id="supergrupo"),
    ],
)
def test_a6_f_en_un_grupo_el_boton_es_url_aunque_la_url_sea_https(
    telegram_https: TestClient, bot_api: BotApi, chat: dict[str, object]
) -> None:
    _seed(telegram_https)

    _post_from(telegram_https, "/catalogo", chat=chat)

    (message,) = _sent(bot_api)
    assert message["chat_id"] == chat["id"]
    kind, url = _catalog_button(message)
    assert kind == "url"  # web_app solo existe en chats privados (R2)
    (link,) = _links(telegram_https)
    assert link.token_hash == hash_token(_token(url, HTTPS_BASE_URL))
    assert link.chat_ref == str(chat["id"])


def test_a6_g_los_logs_no_llevan_el_token_el_hash_el_chat_ni_el_usuario(
    telegram_https: TestClient, bot_api: BotApi, app_log: pytest.LogCaptureFixture
) -> None:
    app_log.set_level(logging.DEBUG)
    _seed(telegram_https)
    chat_id = 777000222

    _post_from(telegram_https, "hola", chat={"id": chat_id, "type": "private"})

    (message,) = _sent(bot_api)
    _, url = _catalog_button(message)  # el flujo corrió de verdad
    token = _token(url, HTTPS_BASE_URL)
    for secret in (token, hash_token(token), str(chat_id), USERNAME):
        assert secret not in app_log.text


@pytest.mark.parametrize("case", ["tiempo_agotado", "error_503", "ia_desactivada"])
def test_a6_h_si_la_ia_falla_la_respuesta_trae_el_boton_y_el_aviso_no(
    telegram: TestClient, bot_api: BotApi, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    # Decisión del autor del 2026-12-24 (research R10): el catálogo funciona sin la IA (SC-003)
    # y es lo que más le sirve al cliente mientras el dueño revisa su mensaje.
    _seed(telegram)
    app = telegram.app
    assert isinstance(app, FastAPI)
    # PED-121: el tiempo corto solo donde se espera que se agote; los demás, sin carrera.
    timeout = SHORT_TIMEOUT_SECONDS if case == "tiempo_agotado" else DEFAULT_TIMEOUT_SECONDS
    settings = app.state.settings.model_copy(update={"ai_timeout_seconds": timeout})
    monkeypatch.setattr(app.state, "settings", settings)
    models = {
        "tiempo_agotado": slow_model(1),
        "error_503": failing_model(503),
        "ia_desactivada": None,
    }
    _use(telegram, models[case])

    _post(telegram, "dos tortas medianas")

    (message,) = [m for m in _sent(bot_api) if m["chat_id"] == CUSTOMER_CHAT]
    assert message["text"] == REVIEW_TEXT
    assert "Ver catálogo" in REVIEW_TEXT
    _catalog_button(message)
    assert len(_links(telegram)) == 1
    (notice,) = [m for m in _sent(bot_api) if m["chat_id"] == OWNER_CHAT]
    assert "la IA no pudo procesarla" in str(notice["text"])
    assert "reply_markup" not in notice


def test_a6_i_el_webhook_envia_por_el_canal_registrado_de_telegram(
    telegram: TestClient, bot_api: BotApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    # research R3: el bot y la página envían por app.state.channel_senders, no por TelegramBot.
    _seed(telegram)
    app = telegram.app
    assert isinstance(app, FastAPI)
    recorder = RecordingSender()
    monkeypatch.setattr(app.state, "channel_senders", {"telegram": recorder})
    _use(telegram, _model(line_payload(None, None, 12, "una docena de empanadas")))

    _post(telegram, "una docena de empanadas")

    assert bot_api.requests == []  # nada salió directo por el bot
    reply, notice = recorder.sent
    assert reply.chat_ref == str(CUSTOMER_CHAT)
    assert reply.private is True
    (link,) = _links(telegram)
    assert reply.url is not None
    assert link.token_hash == hash_token(_token(reply.url, "http://testserver"))
    assert notice == SentToChannel(str(OWNER_CHAT), notice.text)  # el aviso, sin botón
    assert "Cotización n.º 1 por Telegram" in notice.text


@pytest.mark.parametrize("enabled", [True, False], ids=["con_bot", "sin_bot"])
def test_a6_j_la_aplicacion_solo_registra_el_canal_de_telegram(
    test_settings: Settings, enabled: bool
) -> None:
    from app.main import create_app  # noqa: PLC0415  (app.main crea la app al importarse)

    bot_settings = (
        {"telegram_bot_token": SecretStr(TOKEN), "telegram_webhook_secret": SecretStr(SECRET)}
        if enabled
        else {}
    )
    application = create_app(test_settings.model_copy(update=bot_settings))

    senders = application.state.channel_senders
    if enabled:
        assert set(senders) == {"telegram"}  # nunca "whatsapp" en producción (R3)
        assert isinstance(senders["telegram"], TelegramSender)
    else:
        assert senders == {}
