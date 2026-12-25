"""Migraciones de PED-118 (parte A) contra PostgreSQL 18 local (research R11).

Solo corre con `TEST_POSTGRES_URL` apuntando a un PostgreSQL local y desechable, como la prueba
de concurrencia de PED-112. Nunca contra Neon ni producción. Cada prueba crea y borra su propio
esquema, así que no deja nada en la base.
"""

import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, inspect, text

from app.db import build_engine

TEST_POSTGRES_URL = os.environ.get("TEST_POSTGRES_URL", "")
ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"
BUSINESS_REVISION = "281a92525a72"

pytestmark = pytest.mark.skipif(
    not TEST_POSTGRES_URL,
    reason="falta TEST_POSTGRES_URL: las migraciones en PostgreSQL necesitan una base local",
)


@pytest.fixture
def pg_connection() -> Iterator[tuple[Config, Connection]]:
    """Un esquema propio y vacío, con todas las migraciones aplicadas."""
    schema = f"prueba_{uuid.uuid4().hex[:12]}"
    engine = build_engine(TEST_POSTGRES_URL)
    config = Config(str(ALEMBIC_INI))
    with engine.connect() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
        conn.execute(text(f'SET search_path TO "{schema}"'))
        conn.commit()
        config.attributes["connection"] = conn
        command.upgrade(config, "head")
        conn.commit()
        try:
            yield config, conn
        finally:
            conn.rollback()
            conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
            conn.commit()
    engine.dispose()


def test_upgrade_en_postgresql_crea_los_enlaces_y_el_origen(
    pg_connection: tuple[Config, Connection],
) -> None:
    _config, conn = pg_connection
    inspector = inspect(conn)

    assert "catalog_link" in inspector.get_table_names()
    quote_columns = {column["name"] for column in inspector.get_columns("quote")}
    assert {"origin", "order_key", "catalog_link_id"} <= quote_columns


def test_downgrade_en_postgresql_convierte_not_used_y_borra_lo_nuevo(
    pg_connection: tuple[Config, Connection],
) -> None:
    config, conn = pg_connection
    conn.execute(
        text(
            "INSERT INTO quote (business_id, number, status, customer_message, created_at, "
            "ai_outcome, delivery_date_needs_review, delivery_time_needs_review, "
            "delivery_mode_needs_review) VALUES (1, 1, 'borrador', 'mensaje', now(), "
            "'not_used', false, false, false)"
        )
    )
    conn.commit()

    command.downgrade(config, BUSINESS_REVISION)
    conn.commit()

    inspector = inspect(conn)
    assert "catalog_link" not in inspector.get_table_names()
    quote_columns = {column["name"] for column in inspector.get_columns("quote")}
    assert not {"origin", "order_key", "catalog_link_id"} & quote_columns
    assert conn.execute(text("SELECT ai_outcome FROM quote")).scalar_one() == "disabled"
