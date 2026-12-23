"""Enlaces del catálogo contra PostgreSQL 18 local (PED-118, research R1).

Solo corre con `TEST_POSTGRES_URL` apuntando a un PostgreSQL local y desechable, nunca Neon ni
producción. Cada prueba migra un esquema propio y lo borra al terminar. Las fechas llevan zona
horaria, como en producción (`timestamptz`), algo que SQLite no comprueba.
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
from sqlalchemy import text
from sqlmodel import Session, select

from app.db import build_engine
from app.models.catalog_link import CatalogLink, Channel
from app.services import catalog_links

TEST_POSTGRES_URL = os.environ.get("TEST_POSTGRES_URL", "")
ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"
# Una hora de Colombia (UTC-5): el cálculo del vencimiento no debe depender de la zona.
ISSUED_AT = datetime.datetime(
    2026, 12, 23, 20, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=-5))
)

pytestmark = pytest.mark.skipif(
    not TEST_POSTGRES_URL,
    reason="falta TEST_POSTGRES_URL: el vencimiento con timestamptz se prueba en PostgreSQL",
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


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


def _issue(session: Session, chat_ref: str) -> str:
    return catalog_links.issue_link(
        session,
        business_id=1,
        channel=Channel.TELEGRAM,
        chat_ref=chat_ref,
        customer_username=None,
        now=_now(),
    )


def test_en_postgresql_el_enlace_vence_justo_a_las_23_horas(pg_session: Session) -> None:
    with time_machine.travel(ISSUED_AT, tick=False) as traveller:
        token = _issue(pg_session, "555")

        traveller.shift(datetime.timedelta(hours=23) - datetime.timedelta(seconds=1))
        almost = catalog_links.resolve_link(pg_session, token, now=_now())
        traveller.shift(datetime.timedelta(seconds=1))
        expired = catalog_links.resolve_link(pg_session, token, now=_now())

    assert almost is not None
    assert expired is None


def test_en_postgresql_el_borrado_conserva_el_vigente(pg_session: Session) -> None:
    with time_machine.travel(ISSUED_AT, tick=False) as traveller:
        _issue(pg_session, "555")
        traveller.shift(datetime.timedelta(hours=1))
        _issue(pg_session, "777")
        traveller.shift(datetime.timedelta(hours=22))

        deleted = catalog_links.purge_expired_links(pg_session, now=_now())

    chats = [link.chat_ref for link in pg_session.exec(select(CatalogLink)).all()]
    assert deleted == 1
    assert chats == ["777"]
