"""El largo de la clave de una sección contra PostgreSQL 18 local (PED-118, parte B, ciclo B2 (j)).

`casefold()` puede alargar el texto: 50 «ß» dan 100 «s». SQLite no aplica el largo de `VARCHAR`,
así que solo PostgreSQL muestra que esa clave no cabe en `name_key VARCHAR(50)`. `SectionInput` la
rechaza antes, con el mensaje de largo, y nunca llega a la base como `DataError` (research R13).

Solo corre con `TEST_POSTGRES_URL` apuntando a un PostgreSQL local y desechable, nunca Neon ni
producción. Migra un esquema propio y lo borra al terminar.
"""

import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import DataError
from sqlmodel import Session, select

from app.db import build_engine
from app.models.catalog import normalize_key
from app.models.section import SECTION_NAME_TOO_LONG_MESSAGE, CatalogSection, SectionInput
from app.services.sections import create_section

TEST_POSTGRES_URL = os.environ.get("TEST_POSTGRES_URL", "")
ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"
SHARP_S = "ß" * 50

pytestmark = pytest.mark.skipif(
    not TEST_POSTGRES_URL,
    reason="falta TEST_POSTGRES_URL: el largo de VARCHAR solo se aplica en PostgreSQL",
)


@pytest.fixture
def pg_session() -> Iterator[Session]:
    """Sesión sobre un esquema propio con todas las migraciones aplicadas."""
    schema = f"prueba_{uuid.uuid4().hex[:12]}"
    engine = build_engine(TEST_POSTGRES_URL)
    with engine.connect() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
        conn.execute(text(f'SET search_path TO "{schema}"'))
        conn.commit()
        config = Config(str(ALEMBIC_INI))
        config.attributes["connection"] = conn
        command.upgrade(config, "head")
        conn.commit()
        try:
            with Session(bind=conn) as session:
                yield session
        finally:
            conn.rollback()
            conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
            conn.commit()
    engine.dispose()


def test_una_seccion_de_50_ss_se_rechaza_antes_de_llegar_a_postgresql(pg_session: Session) -> None:
    assert len(SHARP_S) == 50
    assert len(normalize_key(SHARP_S)) == 100

    with pytest.raises(ValidationError) as error:
        create_section(pg_session, SectionInput(name=SHARP_S), business_id=1)

    assert error.value.errors()[0]["msg"] == SECTION_NAME_TOO_LONG_MESSAGE
    assert pg_session.exec(select(CatalogSection)).all() == []


def test_sin_la_validacion_esa_clave_no_cabe_en_postgresql(pg_session: Session) -> None:
    """Contraste: el peligro es real. Guardada sin validar, PostgreSQL la rechaza por largo.

    Pasaba sin código nuevo: prueba la base, no el servicio. Sensibilidad verificada por mutación
    el 2026-12-25, contra PostgreSQL 18.7 local: con `name_key` como `VARCHAR(100)` en la
    migración `6961773b42b3`, falla con `Failed: DID NOT RAISE DataError`.
    """
    with pytest.raises(DataError):
        pg_session.execute(
            text(
                "INSERT INTO catalog_section (business_id, name, name_key, position) "
                "VALUES (1, :name, :name_key, 1)"
            ),
            {"name": SHARP_S, "name_key": normalize_key(SHARP_S)},
        )
    pg_session.rollback()
