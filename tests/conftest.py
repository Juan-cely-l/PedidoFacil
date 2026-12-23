"""Configuración común de las pruebas.

ENVIRONMENT se fija en "test" antes de que cualquier prueba importe `app`, para que la
configuración nunca lea el `.env` del desarrollador ni use valores de otro ambiente.
"""

import asyncio
import datetime
import logging
import os
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from pydantic_ai import models as ai_models
from sqlmodel import Session

import app.models  # noqa: F401  (registra las tablas en SQLModel.metadata)

# app.config no tiene efectos al importarse; app.main sí (crea la app), por eso ninguna prueba
# lo importa a nivel de módulo antes de que se fije ENVIRONMENT aquí.
from app.config import Settings
from app.db import build_engine
from app.models.catalog import ProductInput, VariantInput, VariantKind
from app.services import catalog, quotes
from app.services.identity import get_identity_provider
from tests.doubles import (
    BusinessFixture,
    FakeIdentityProvider,
    TwoBusinesses,
    add_business,
    create_test_schema,
    extraction_model,
    line_payload,
    log_in,
    quote_agent,
)

os.environ["ENVIRONMENT"] = "test"

# Constitución, principio II: ninguna prueba llama a un modelo real. Con esto, cualquier intento
# lanza RuntimeError antes de tocar la red; los modelos se sustituyen con FunctionModel.
ai_models.ALLOW_MODEL_REQUESTS = False


@pytest.fixture(autouse=True)
def restore_app_log_level() -> Iterator[None]:
    """Restaura el logger de la app: `create_app` cambia su nivel, handlers y propagación,
    que son estado global del proceso."""
    app_logger = logging.getLogger("pedidofacil")
    previous_level = app_logger.level
    previous_handlers = list(app_logger.handlers)
    previous_propagate = app_logger.propagate
    yield
    app_logger.setLevel(previous_level)
    app_logger.handlers = previous_handlers
    app_logger.propagate = previous_propagate


@pytest.fixture
def app_log(caplog: pytest.LogCaptureFixture) -> Iterator[pytest.LogCaptureFixture]:
    """`caplog` conectado al logger de la app.

    El logger `pedidofacil` no propaga al raíz (tiene su propio handler), así que el handler
    de `caplog`, que vive en el raíz, no vería sus mensajes.
    """
    app_logger = logging.getLogger("pedidofacil")
    app_logger.addHandler(caplog.handler)
    yield caplog
    app_logger.removeHandler(caplog.handler)


@pytest.fixture
def test_settings() -> Settings:
    """Configuración del ambiente de pruebas, sin leer ningún archivo .env.

    La SECRET_KEY es fija para poder decodificar la cookie de sesión en las pruebas, y las
    credenciales de Google son ficticias: ninguna prueba llama a Google.
    """
    return Settings(
        _env_file=None,
        environment="test",
        secret_key=SecretStr("s" * 32),
        google_client_id="test-client-id",
        google_client_secret=SecretStr("test-client-secret"),
        owner_emails=frozenset({"dueno@example.com"}),
    )


@pytest.fixture
def session() -> Iterator[Session]:
    """Sesión sobre SQLite en memoria con todas las tablas y el negocio 1 (PED-112).

    `create_all` solo se usa en las pruebas; en la app las tablas las crea Alembic.
    """
    engine = build_engine("sqlite://")
    create_test_schema(engine)
    with Session(engine) as db_session:
        yield db_session
    engine.dispose()


# PED-112, ciclo 2 (T032): dos negocios con catálogo y cotizaciones propios.
_TWO_BUSINESSES_DAY = datetime.date(2026, 11, 18)


def _at(hour: int, minute: int = 0) -> datetime.datetime:
    return datetime.datetime(2026, 11, 18, hour, minute, tzinfo=datetime.UTC)


def _required(value: int | None) -> int:
    assert value is not None
    return value


def _fill_business(  # noqa: PLR0913  (cada negocio difiere en todos estos datos)
    session: Session,
    business_id: int,
    *,
    torta_price: int,
    own_product: tuple[str, int],
    extra_products: tuple[tuple[str, int], ...],
    quote_times: tuple[datetime.datetime, ...],
) -> BusinessFixture:
    """Carga el catálogo y las cotizaciones de un negocio con las funciones de producción.

    Solo usa funciones cuya firma no cambia en el ciclo 2 (`create_product`, `add_variant` y
    `quote_message`), para que la fixture no dependa del código que el ciclo 2 implementa.
    """
    for name, price in extra_products:
        catalog.create_product(
            session, ProductInput(name=name, price=price), business_id=business_id
        )
    torta = catalog.create_product(
        session,
        ProductInput(name="Torta de chocolate", price=torta_price),
        business_id=business_id,
    )
    torta_id = _required(torta.id)
    mediana = catalog.add_variant(
        session,
        torta_id,
        VariantInput(kind=VariantKind.TAMANO, value="Mediana"),
        business_id=business_id,
    )
    own_name, own_price = own_product
    own = catalog.create_product(
        session, ProductInput(name=own_name, price=own_price), business_id=business_id
    )
    variant_id = _required(mediana.id)
    model = extraction_model(
        {
            "lines": [line_payload(torta_id, variant_id, 1, "una torta mediana")],
            "delivery_date": None,
            "delivery_time": None,
            "delivery_mode": None,
            "delivery_address": None,
        }
    )
    created = [
        asyncio.run(
            quotes.quote_message(
                session,
                "una torta mediana",
                business_id=business_id,
                extractor=quote_agent(model),
                timeout_seconds=10,
                today=_TWO_BUSINESSES_DAY,
                now=moment,
            )
        )
        for moment in quote_times
    ]
    return BusinessFixture(
        business_id=business_id,
        torta_id=torta_id,
        torta_variant_id=variant_id,
        torta_price=torta_price,
        own_product_id=_required(own.id),
        own_product_name=own_name,
        quote_ids=tuple(_required(quote.id) for quote in created),
        quote_numbers=tuple(quote.number for quote in created),
        quote_line_ids=tuple(_required(quote.lines[0].id) for quote in created),
    )


@pytest.fixture
def two_businesses(session: Session) -> TwoBusinesses:
    """Negocios A y B con el mismo producto a precios distintos (T032, plan.md ciclo 2).

    B se crea **antes** que A y con más filas, para que ninguna prueba dependa de que A sea el
    negocio 1, tenga el `id` menor o que sus filas empiecen en el `id` 1: la n.º 1 de A tiene
    un `id` distinto de 1. El negocio 1 de la fixture `session` existe y queda vacío.

    - B: «Pan de bono grande», «Torta de chocolate» a 52.000 (variante Mediana), «Pandebono»
      y tres cotizaciones (n.º 1 a 3).
    - A: «Torta de chocolate» a 45.000 (variante Mediana), «Café» y dos cotizaciones (n.º 1 y
      2). La n.º 3 solo existe en B.

    Las horas se intercalan entre negocios para que el orden de una lista no salga del filtro.
    Cada cotización tiene una línea lista: la torta mediana de su propio negocio.
    """
    business_b = add_business(session, "Negocio B")
    business_a = add_business(session, "Negocio A")
    b = _fill_business(
        session,
        business_b,
        torta_price=52000,
        own_product=("Pandebono", 2200),
        extra_products=(("Pan de bono grande", 4000),),
        quote_times=(_at(9), _at(10, 30), _at(12)),
    )
    a = _fill_business(
        session,
        business_a,
        torta_price=45000,
        own_product=("Café", 3500),
        extra_products=(),
        quote_times=(_at(10), _at(11)),
    )
    return TwoBusinesses(a=a, b=b)


@pytest.fixture
def client(auth_app: FastAPI) -> Iterator[TestClient]:
    """Cliente HTTP con la sesión del dueño iniciada (proveedor simulado, sin Google).

    Las rutas de gestión exigen sesión (PED-15): así las pruebas del catálogo no cambian.
    """
    with TestClient(auth_app) as test_client:
        log_in(test_client)
        yield test_client


@pytest.fixture
def identity_provider() -> FakeIdentityProvider:
    """Proveedor de identidad simulado; cada prueba ajusta su identidad o su falla."""
    return FakeIdentityProvider()


@pytest.fixture
def auth_app(test_settings: Settings, identity_provider: FakeIdentityProvider) -> FastAPI:
    """App de pruebas con tablas, el negocio 1 y el proveedor de identidad simulado (sin Google)."""
    from app.main import create_app  # noqa: PLC0415  (app.main crea la app al importarse)

    application = create_app(test_settings)
    create_test_schema(application.state.engine)
    application.dependency_overrides[get_identity_provider] = lambda: identity_provider
    return application


@pytest.fixture
def anonymous_client(auth_app: FastAPI) -> Iterator[TestClient]:
    """Cliente sin sesión sobre `auth_app`."""
    with TestClient(auth_app) as test_client:
        yield test_client


@pytest.fixture
def production_settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    """Configuración de producción válida, con el proveedor de IA simulado.

    Crear el motor de PostgreSQL a partir de esta URL no abre ninguna conexión.
    """
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("DATABASE_URL", "postgresql://usuario:clave@host/db")
    monkeypatch.setenv("SECRET_KEY", "x" * 32)
    monkeypatch.setenv("AI_PROVIDER", "fake")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    # Login con Google (PED-15): credenciales ficticias; ninguna prueba llama a Google.
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("OWNER_EMAILS", "dueno@example.com")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://pedidofacil-6nky.onrender.com")
    monkeypatch.delenv("RENDER_EXTERNAL_URL", raising=False)
    return Settings(_env_file=None)
