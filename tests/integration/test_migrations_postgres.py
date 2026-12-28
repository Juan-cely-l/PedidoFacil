"""Migraciones de PED-118 (partes A, B y C) contra PostgreSQL 18 local (research R11, R13 y R14).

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
from sqlalchemy.exc import IntegrityError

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


# PED-118, parte B, ciclo B1: las secciones en PostgreSQL. SQLite no aplica el largo de VARCHAR.

CATALOG_LINK_REVISION = "5d0c3e7a9b21"
# 50 caracteres con tildes: el nombre más largo que admite FR-019.
LONGEST_NAME = ("Árbol de Navidad, ñame y café de Pitalito " * 2)[:50]


def _require_sections(conn: Connection) -> None:
    assert "catalog_section" in inspect(conn).get_table_names(), "falta la migración"


def _insert_business_2(conn: Connection) -> None:
    conn.execute(
        text("INSERT INTO business (id, name, last_quote_number) VALUES (2, 'Negocio B', 0)")
    )


def _insert_section(conn: Connection, section_id: int, business_id: int, name: str) -> None:
    conn.execute(
        text(
            "INSERT INTO catalog_section (id, business_id, name, name_key, position) "
            "VALUES (:id, :business_id, :name, :name_key, 1)"
        ),
        {"id": section_id, "business_id": business_id, "name": name, "name_key": name.lower()},
    )


def test_upgrade_y_downgrade_de_la_parte_b_en_postgresql(
    pg_connection: tuple[Config, Connection],
) -> None:
    config, conn = pg_connection
    inspector = inspect(conn)
    assert "catalog_section" in inspector.get_table_names()
    assert "section_id" in {column["name"] for column in inspector.get_columns("product")}

    command.downgrade(config, CATALOG_LINK_REVISION)
    conn.commit()

    inspector = inspect(conn)
    assert "catalog_section" not in inspector.get_table_names()
    assert "section_id" not in {column["name"] for column in inspector.get_columns("product")}


def test_un_nombre_de_50_caracteres_con_tildes_cabe_en_postgresql(
    pg_connection: tuple[Config, Connection],
) -> None:
    _config, conn = pg_connection
    _require_sections(conn)
    assert len(LONGEST_NAME) == 50

    _insert_section(conn, 1, 1, LONGEST_NAME)

    stored = conn.execute(text("SELECT name, name_key FROM catalog_section")).one()
    assert tuple(stored) == (LONGEST_NAME, LONGEST_NAME.lower())


def test_en_postgresql_un_producto_no_puede_estar_en_una_seccion_de_otro_negocio(
    pg_connection: tuple[Config, Connection],
) -> None:
    """La migración crea la llave compuesta en PostgreSQL: lo rechaza la base, sin el servicio."""
    _config, conn = pg_connection
    _require_sections(conn)
    _insert_business_2(conn)
    _insert_section(conn, 1, 2, "Panes")
    conn.execute(
        text(
            "INSERT INTO product (id, business_id, name, name_key, description, price, "
            "tracks_inventory, is_active) VALUES (1, 1, 'Café', 'cafe', '', 3500, false, true)"
        )
    )
    conn.commit()

    with pytest.raises(IntegrityError):
        conn.execute(text("UPDATE product SET section_id = 1 WHERE id = 1"))
    conn.rollback()


# PED-118, parte C, ciclo C1: las fotos en PostgreSQL, con BYTEA y una foto de 150 KB.

SECTIONS_REVISION = "6961773b42b3"
PHOTO_MAX_BYTES = 150_000  # FR-017: 150 KB


def _require_photos(conn: Connection) -> None:
    assert "product_photo" in inspect(conn).get_table_names(), "falta la migración"


def _insert_product(conn: Connection, product_id: int, business_id: int) -> None:
    conn.execute(
        text(
            "INSERT INTO product (id, business_id, name, name_key, description, price, "
            "tracks_inventory, is_active) VALUES (:id, :business_id, 'Café', 'cafe', '', 3500, "
            "false, true)"
        ),
        {"id": product_id, "business_id": business_id},
    )


def _insert_photo(conn: Connection, business_id: int, product_id: int, content: bytes) -> None:
    conn.execute(
        text(
            "INSERT INTO product_photo (business_id, product_id, photo_key, media_type, content, "
            "updated_at) VALUES (:business_id, :product_id, :photo_key, 'image/webp', :content, "
            "now())"
        ),
        {
            "business_id": business_id,
            "product_id": product_id,
            "photo_key": uuid.uuid4().hex[:22],
            "content": content,
        },
    )


def test_upgrade_y_downgrade_de_la_parte_c_en_postgresql(
    pg_connection: tuple[Config, Connection],
) -> None:
    config, conn = pg_connection
    _require_photos(conn)

    command.downgrade(config, SECTIONS_REVISION)
    conn.commit()

    assert "product_photo" not in inspect(conn).get_table_names()
    assert "product" in inspect(conn).get_table_names()


def test_una_foto_de_150_kb_se_guarda_en_bytea_y_vuelve_igual(
    pg_connection: tuple[Config, Connection],
) -> None:
    _config, conn = pg_connection
    _require_photos(conn)
    data_type = conn.execute(
        text(
            "SELECT data_type FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = 'product_photo' "
            "AND column_name = 'content'"
        )
    ).scalar_one()
    assert data_type == "bytea"
    _insert_product(conn, 1, 1)
    content = os.urandom(PHOTO_MAX_BYTES)

    _insert_photo(conn, 1, 1, content)

    stored = conn.execute(text("SELECT content FROM product_photo")).scalar_one()
    assert bytes(stored) == content


def test_en_postgresql_la_foto_no_puede_ser_de_un_producto_de_otro_negocio(
    pg_connection: tuple[Config, Connection],
) -> None:
    """La migración crea la llave compuesta en PostgreSQL: lo rechaza la base, sin el servicio."""
    _config, conn = pg_connection
    _require_photos(conn)
    _insert_business_2(conn)
    _insert_product(conn, 1, 1)
    conn.commit()

    with pytest.raises(IntegrityError):
        _insert_photo(conn, 2, 1, b"RIFF")
    conn.rollback()
