"""Dobles de prueba compartidos."""

import asyncio
import base64
import datetime
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, NoReturn

import httpx2  # el cliente HTTP de TestClient (llega con fastapi[standard])
import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from itsdangerous import BadSignature, TimestampSigner
from pydantic_ai import Agent
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    ToolCallPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from sqlalchemy import Engine
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, SQLModel
from starlette.responses import RedirectResponse, Response

from app.models.business import Business
from app.models.catalog import ProductInput, VariantInput, VariantKind
from app.models.quote import AiOutcome, Quote
from app.repositories import quotes as quotes_repository
from app.services import catalog
from app.services.identity import LoginFailed, VerifiedIdentity
from app.services.quote_ai import QuoteExtraction
from tests.banco_mensajes import CasoBanco

# Mensaje con credenciales, como el que daría el controlador real: nunca debe filtrarse.
LEAKY_DB_ERROR = "no se pudo conectar a postgresql://usuario:clave@host/db"


class FailingSession(Session):
    """Sesión que simula una base de datos caída: toda consulta lanza OperationalError."""

    def exec(self, *_args: Any, **_kwargs: Any) -> NoReturn:
        raise OperationalError("SELECT 1", {}, Exception(LEAKY_DB_ERROR))

    def execute(self, *_args: Any, **_kwargs: Any) -> NoReturn:
        raise OperationalError("SELECT 1", {}, Exception(LEAKY_DB_ERROR))


# Acceso del dueño (PED-15)

SESSION_COOKIE = "pedidofacil_session"
# Los tokens falsos empiezan así: ninguna prueba debe encontrarlos en logs, respuestas o sesión.
TOKEN_SENTINEL = "TOKEN-CENTINELA-"  # noqa: S105  (valor falso reconocible)
OWNER = VerifiedIdentity(email="dueno@example.com", email_verified=True, name="Dueño")


class FakeIdentityProvider:
    """Proveedor de identidad simulado: nunca habla con Google.

    `start_login` deja en la sesión datos temporales con un token centinela, como hace authlib
    con su state; `start_session` debe borrarlos al entrar.
    """

    def __init__(self) -> None:
        self.identity: VerifiedIdentity = OWNER
        self.failure: LoginFailed | None = None

    async def start_login(self, request: Request, redirect_uri: str) -> Response:
        request.session["_state_google_falso"] = {"data": {"hint": f"{TOKEN_SENTINEL}STATE"}}
        return RedirectResponse(f"{redirect_uri}?state=falso&code=falso", status_code=302)

    async def complete_login(self, request: Request) -> VerifiedIdentity:  # noqa: ARG002
        if self.failure is not None:
            raise self.failure
        return self.identity


class ExplodingIdentityProvider:
    """Falla la prueba si alguien intenta usar el proveedor (debe no contactarse con Google)."""

    async def start_login(self, request: Request, redirect_uri: str) -> Response:  # noqa: ARG002
        raise AssertionError("no debía iniciarse el login con Google")

    async def complete_login(self, request: Request) -> VerifiedIdentity:  # noqa: ARG002
        raise AssertionError("no debía completarse el login con Google")


def read_session(client: TestClient, secret_key: str) -> dict[str, Any]:
    """Decodifica la cookie de sesión como lo hace Starlette (firma + base64 + JSON)."""
    cookie = client.cookies.get(SESSION_COOKIE)
    if not cookie:
        return {}
    try:
        data = TimestampSigner(secret_key).unsign(cookie.encode())
    except BadSignature:
        return {}
    decoded: dict[str, Any] = json.loads(base64.b64decode(data))
    return decoded


def log_in(client: TestClient, next_path: str | None = None) -> httpx2.Response:
    """Recorre /login/google → callback con el proveedor que tenga la app y devuelve la
    respuesta del callback (sin seguir su redirección)."""
    params = {"next": next_path} if next_path is not None else None
    start = client.get("/login/google", params=params, follow_redirects=False)
    assert start.status_code == 302, start.text
    return client.get(start.headers["location"], follow_redirects=False)


# Cotización con IA (PED-16): modelos simulados. Ninguno llama a Gemini (constitución II).

ModelFunction = Callable[[list[ModelMessage], AgentInfo], Awaitable[ModelResponse]]

EMPTY_EXTRACTION: dict[str, object] = {
    "lines": [],
    "delivery_date": None,
    "delivery_time": None,
    "delivery_mode": None,
    "delivery_address": None,
}


class ScriptedModel(FunctionModel):
    """`FunctionModel` que cuenta sus llamadas en `calls` y guarda lo que recibió.

    Las pruebas de validación lo usan para comprobar que la IA no se consultó (`calls == 0`), y
    las de instrucciones, para leer lo que se le envió (`requests`).
    """

    def __init__(self, function: ModelFunction, *, model_name: str = "modelo-falso") -> None:
        self.calls = 0
        self.requests: list[ModelRequest] = []

        async def counted(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            self.calls += 1
            self.requests.extend(m for m in messages if isinstance(m, ModelRequest))
            return await function(messages, info)

        super().__init__(counted, model_name=model_name)

    @property
    def user_prompt(self) -> str:
        """El texto de usuario de la última petición: el catálogo y el mensaje del cliente."""
        parts = [
            part.content
            for part in self.requests[-1].parts
            if isinstance(part, UserPromptPart) and isinstance(part.content, str)
        ]
        return "\n".join(parts)


def _output_call(info: AgentInfo, payload: dict[str, object]) -> ModelResponse:
    """Respuesta que entrega `payload` como salida estructurada del agente."""
    return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, payload)])


def extraction_model(payload: dict[str, object]) -> ScriptedModel:
    """Modelo que responde siempre con `payload` como extracción (válida o no)."""

    async def respond(_messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        return _output_call(info, payload)

    return ScriptedModel(respond)


# PED-121: tiempos de espera de la IA en las pruebas. Solo los casos de tiempo agotado usan el corto
# (con slow_model(1), que tarda más); los demás no deben depender del reloj: en la CI, la primera
# corrida del agente tardó 318 ms y el tiempo corto le ganó a un error del proveedor.
SHORT_TIMEOUT_SECONDS = 0.2
DEFAULT_TIMEOUT_SECONDS = 10.0


def slow_model(seconds: float) -> ScriptedModel:
    """Modelo que tarda `seconds` antes de responder una extracción vacía."""

    async def respond(_messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        await asyncio.sleep(seconds)
        return _output_call(info, EMPTY_EXTRACTION)

    return ScriptedModel(respond)


def raising_model(error: BaseException) -> ScriptedModel:
    """Modelo que lanza `error` al consultarlo."""

    async def respond(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        raise error

    return ScriptedModel(respond)


def slow_raising_model(seconds: float, error: BaseException) -> ScriptedModel:
    """Modelo que tarda `seconds` y después lanza `error`: un proveedor lento que termina fallando.

    Sirve para separar el tiempo agotado de un error del proveedor que llega tarde (PED-121).
    """

    async def respond(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        await asyncio.sleep(seconds)
        raise error

    return ScriptedModel(respond)


def failing_model(status_code: int = 503) -> ScriptedModel:
    """Modelo que responde con un error HTTP del proveedor (saturación, cuota…)."""

    async def respond(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        raise ModelHTTPError(status_code, "modelo-falso")

    return ScriptedModel(respond)


def extraction_from_bank(caso: CasoBanco) -> dict[str, object]:
    """La extracción que daría una IA perfecta para un caso del banco (research R14).

    Los no reconocidos van con `product_id=None`; el mensaje que no es un pedido, sin líneas.
    Nunca lleva precios: el banco no los tiene.
    """
    lines = [
        {
            "customer_text": caso.texto[:200],
            "product_id": item.product_id,
            "variant_id": item.variant_id,
            "quantity": item.quantity,
        }
        for item in caso.esperado
    ]
    return {**EMPTY_EXTRACTION, "lines": lines}


def quote_agent(model: ScriptedModel) -> Agent[None, QuoteExtraction]:
    """Agente de cotización sobre un modelo simulado (lo que recibe el servicio)."""
    return Agent(model, output_type=QuoteExtraction)


def line_payload(
    product_id: int | None, variant_id: int | None, quantity: int | None, text: str = "pedido"
) -> dict[str, object]:
    """Una línea de la extracción simulada. Nunca lleva precio (principio V)."""
    return {
        "customer_text": text,
        "product_id": product_id,
        "variant_id": variant_id,
        "quantity": quantity,
    }


# PED-112: negocios en las pruebas (tasks.md, convenciones).
MAIN_BUSINESS_ID = 1
MAIN_BUSINESS_NAME = "Negocio principal"


def create_test_schema(engine: Engine) -> None:
    """Tablas de los modelos más el negocio 1, como los deja la migración en una base nueva.

    `create_all` solo se usa en las pruebas; en la app las tablas las crea Alembic.
    """
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(Business(id=MAIN_BUSINESS_ID, name=MAIN_BUSINESS_NAME, last_quote_number=0))
        session.commit()


def add_business(session: Session, name: str, *, last_quote_number: int = 0) -> int:
    """Crea un negocio de prueba y devuelve su id."""
    business = Business(name=name, last_quote_number=last_quote_number)
    session.add(business)
    session.commit()
    session.refresh(business)
    return _id(business.id)


def take_quote_number(session: Session, business_id: int = MAIN_BUSINESS_ID) -> int:
    """Número para una cotización fabricada a mano en una prueba, sin pasar por el servicio.

    Llama a la función de producción que asigna el número (`next_quote_number`) en lugar de
    copiar su instrucción: con una copia de la lógica, la suite seguiría verde si producción
    empezara a duplicar números. No confirma; confirma quien guarda la cotización.
    """
    return quotes_repository.next_quote_number(session, business_id=business_id)


# PED-112, ciclo 3: cotizaciones cuyo id no coincide con su número.
OTHER_BUSINESS_QUOTES = 2


def occupy_first_quote_ids(session: Session) -> int:
    """Crea el negocio 2 con dos cotizaciones (n.º 1 y 2) y devuelve su id.

    Ocupan los `id` 1 y 2: la primera cotización del negocio 1 que se cree después tiene la
    n.º 1 y el `id` 3. Con eso, una página o un aviso que mostrara el `id` en lugar del número
    no pasa por casualidad. Sin líneas: solo hacen falta sus `id`.
    """
    business_id = add_business(session, "Negocio 2")
    for _ in range(OTHER_BUSINESS_QUOTES):
        session.add(
            Quote(
                business_id=business_id,
                number=take_quote_number(session, business_id),
                customer_message="mensaje de otro negocio",
                created_at=datetime.datetime(2026, 11, 18, 9, tzinfo=datetime.UTC),
                ai_outcome=AiOutcome.OK,
            )
        )
        session.commit()
    return business_id


@dataclass(frozen=True)
class ReferenceCatalog:
    """Ids del catálogo de referencia de las pruebas de cotización (tasks.md, convenciones)."""

    torta_id: int
    mediana_id: int
    grande_id: int
    cafe_id: int


def seed_reference_catalog(session: Session, *, business_id: int = 1) -> ReferenceCatalog:
    """Crea «Torta de chocolate» (Mediana 45.000, Grande 60.000) y «Café» (3.500)."""
    torta = catalog.create_product(
        session,
        ProductInput(name="Torta de chocolate", price=45000),
        business_id=business_id,
    )
    mediana = catalog.add_variant(
        session,
        _id(torta.id),
        VariantInput(kind=VariantKind.TAMANO, value="Mediana"),
        business_id=business_id,
    )
    grande = catalog.add_variant(
        session,
        _id(torta.id),
        VariantInput(kind=VariantKind.TAMANO, value="Grande", price=60000),
        business_id=business_id,
    )
    cafe = catalog.create_product(
        session,
        ProductInput(name="Café", price=3500),
        business_id=business_id,
    )
    return ReferenceCatalog(
        torta_id=_id(torta.id),
        mediana_id=_id(mediana.id),
        grande_id=_id(grande.id),
        cafe_id=_id(cafe.id),
    )


@dataclass(frozen=True)
class BusinessFixture:
    """Lo que la fixture `two_businesses` dejó en un negocio (PED-112, ciclo 2).

    `quote_ids` y `quote_numbers` van en el orden de creación: la n.º `quote_numbers[i]` tiene
    el `id` `quote_ids[i]`. `quote_line_ids[i]` es la única línea de esa cotización.
    """

    business_id: int
    torta_id: int
    torta_variant_id: int
    torta_price: int
    own_product_id: int
    own_product_name: str
    quote_ids: tuple[int, ...]
    quote_numbers: tuple[int, ...]
    quote_line_ids: tuple[int, ...]


@dataclass(frozen=True)
class TwoBusinesses:
    """Los negocios A y B de las pruebas de aislamiento del ciclo 2."""

    a: BusinessFixture
    b: BusinessFixture

    def seen_from(self, viewer: str) -> tuple[BusinessFixture, BusinessFixture]:
        """(el negocio que actúa, el otro), para probar el aislamiento en los dos sentidos."""
        return (self.a, self.b) if viewer == "a" else (self.b, self.a)


# Las pruebas de aislamiento se ejecutan desde A y desde B: ninguno ve lo del otro.
BOTH_WAYS = pytest.mark.parametrize("viewer", ["a", "b"], ids=["A_no_ve_B", "B_no_ve_A"])


def _id(value: int | None) -> int:
    assert value is not None
    return value


@dataclass(frozen=True)
class SentToChannel:
    """Un mensaje que recibió `RecordingSender`; `url` y `private` solo si llevó el botón."""

    chat_ref: str
    text: str
    url: str | None = None
    private: bool | None = None


class RecordingSender:
    """Canal de prueba (PED-118, research R3, SC-005): guarda lo que se le pide enviar.

    Cumple `app.services.channels.ChannelSender` sin red. Vive en `tests/`, nunca en `app/`.
    """

    def __init__(self) -> None:
        self.sent: list[SentToChannel] = []

    async def send_text(self, chat_ref: str, text: str) -> None:
        """Guarda el texto enviado al chat."""
        self.sent.append(SentToChannel(chat_ref, text))

    async def send_with_catalog_button(
        self, chat_ref: str, text: str, url: str, *, private: bool
    ) -> None:
        """Guarda el texto con el botón, su URL y si el chat era privado."""
        self.sent.append(SentToChannel(chat_ref, text, url, private))
