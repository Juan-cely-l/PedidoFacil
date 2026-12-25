"""El recorrido del catálogo por las rutas, contra PostgreSQL 18 local (PED-118, ciclo A7c).

SQLite no aplica el largo de `VARCHAR(n)`: un valor más largo que su columna pasa en la suite y
falla en producción (así pasó con el `order_key` del verde de A7b). Esta prueba recorre las
páginas públicas con los valores más largos que admite cada columna nueva, para que un largo mal
dimensionado falle aquí.

Solo corre con `TEST_POSTGRES_URL` apuntando a un PostgreSQL local y desechable, nunca Neon ni
producción. Migra un esquema propio y lo borra al terminar.
"""

import datetime
import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
import time_machine
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, text
from sqlmodel import Session, select

from app.config import Settings
from app.db import build_engine
from app.models.catalog_link import (
    CHAT_REF_MAX_LENGTH,
    USERNAME_MAX_LENGTH,
    CatalogLink,
    Channel,
)
from app.models.quote import ADDRESS_MAX_LENGTH, Quote
from app.services.catalog_links import issue_link
from app.services.telegram_replies import catalog_summary_text
from tests.doubles import RecordingSender, SentToChannel, seed_reference_catalog
from tests.integration.test_catalog_page import _canonical, _dom, _fields, _main_action, _order_form

TEST_POSTGRES_URL = os.environ.get("TEST_POSTGRES_URL", "")
ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"
NOW = datetime.datetime(2026, 12, 24, 15, 0, tzinfo=datetime.UTC)
OWNER_CHAT = 999
# Los valores más largos que admite cada columna nueva.
LONGEST_CHAT = "-" + "9" * (CHAT_REF_MAX_LENGTH - 1)
LONGEST_USERNAME = "u" * USERNAME_MAX_LENGTH
LONGEST_ADDRESS = "Calle " + "x" * (ADDRESS_MAX_LENGTH - len("Calle "))

pytestmark = pytest.mark.skipif(
    not TEST_POSTGRES_URL,
    reason="falta TEST_POSTGRES_URL: los largos de VARCHAR solo se aplican en PostgreSQL",
)


@pytest.fixture
def schema_engine() -> Iterator[Engine]:
    """Motor sobre un esquema propio y migrado; se borra al terminar."""
    schema = f"prueba_{uuid.uuid4().hex[:12]}"
    admin = build_engine(TEST_POSTGRES_URL)
    with admin.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(
        TEST_POSTGRES_URL,
        connect_args={"options": f"-csearch_path={schema}"},
        hide_parameters=True,
    )
    with engine.begin() as conn:
        config = Config(str(ALEMBIC_INI))
        config.attributes["connection"] = conn
        command.upgrade(config, "head")
    try:
        yield engine
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


@pytest.fixture
def pg_app(test_settings: Settings, schema_engine: Engine) -> FastAPI:
    """La app con la base de PostgreSQL y el canal de prueba como Telegram."""
    from app.main import create_app  # noqa: PLC0415  (app.main crea la app al importarse)

    settings = test_settings.model_copy(update={"owner_telegram_chat_id": OWNER_CHAT})
    application = create_app(settings)
    application.state.engine.dispose()
    application.state.engine = schema_engine
    application.state.channel_senders = {"telegram": RecordingSender()}
    return application


def test_el_recorrido_completo_con_los_valores_mas_largos_se_guarda_en_postgresql(
    pg_app: FastAPI, schema_engine: Engine
) -> None:
    """Abrir el enlace, agregar dos productos (uno con presentación), ver el pedido, pedir con
    entrega a domicilio y abrir /listo, contra PostgreSQL 18."""
    with Session(schema_engine) as session:
        ref = seed_reference_catalog(session)
        token = issue_link(
            session,
            business_id=1,
            channel=Channel.TELEGRAM,
            chat_ref=LONGEST_CHAT,
            customer_username=LONGEST_USERNAME,
            now=NOW,
        )
    mediana, cafe = f"{ref.torta_id}:{ref.mediana_id}", f"{ref.cafe_id}"

    with TestClient(pg_app) as client, time_machine.travel(NOW, tick=False):
        assert client.get(f"/pedir/{token}").status_code == 200
        selection: list[str] = []
        for key in (mediana, cafe):
            tapped = client.get(
                f"/pedir/{token}",
                params={"s": selection, "op": f"mas:{key}"},
                follow_redirects=False,
            )
            assert tapped.status_code == 303
            selection, _ = _canonical(tapped.headers["location"], token)
        page = client.get(f"/pedir/{token}", params={"s": selection})
        summary = client.get(_main_action(_dom(page.text)).attrs["href"] or "")
        assert summary.status_code == 200
        form = _fields(_order_form(_dom(summary.text)))
        (order_key,) = form["order_key"]
        form |= {
            "delivery_mode": ["domicilio"],
            "delivery_address": [LONGEST_ADDRESS],
            "delivery_date": ["2026-12-26"],
        }

        placed = client.post(f"/pedir/{token}/pedido", data=form, follow_redirects=False)

        assert placed.status_code == 303
        done = client.get(placed.headers["location"])
        assert done.status_code == 200

    with Session(schema_engine) as session:
        (quote,) = session.exec(select(Quote)).all()
        (link,) = session.exec(select(CatalogLink)).all()
        lines = [(line.label, line.quantity, line.unit_price) for line in quote.lines]
        summary_text = catalog_summary_text(quote)
        assert quote.order_key == order_key
        assert quote.delivery_address == LONGEST_ADDRESS
        assert quote.delivery_date == datetime.date(2026, 12, 26)
        assert (link.quote_count, link.chat_ref, link.customer_username) == (
            1,
            LONGEST_CHAT,
            LONGEST_USERNAME,
        )
        assert len(link.token_hash) == 64
    assert lines == [("Torta de chocolate — Tamaño: Mediana", 1, 45000), ("Café", 1, 3500)]
    sender = pg_app.state.channel_senders["telegram"]
    assert isinstance(sender, RecordingSender)
    assert SentToChannel(LONGEST_CHAT, summary_text) in sender.sent
