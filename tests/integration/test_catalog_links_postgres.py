"""Enlaces del catálogo contra PostgreSQL 18 local (PED-118, research R1).

Solo corre con `TEST_POSTGRES_URL` apuntando a un PostgreSQL local y desechable, nunca Neon ni
producción. Cada prueba migra un esquema propio y lo borra al terminar. Las fechas llevan zona
horaria, como en producción (`timestamptz`), algo que SQLite no comprueba.
"""

import datetime
import os
import threading
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
import time_machine
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text
from sqlmodel import Session, select

from app.db import build_engine
from app.models.business import Business
from app.models.catalog import ProductInput
from app.models.catalog_link import CatalogLink, Channel
from app.models.quote import DeliveryInput, Quote
from app.services import catalog, catalog_links
from app.services.catalog_orders import (
    AlreadyPlaced,
    CatalogQuoteSaved,
    CatalogSelection,
    LinkLimitReached,
    SelectedItem,
    place_catalog_order,
)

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


# Ciclo A4 (i): el máximo de 5 cotizaciones por enlace, con pedidos simultáneos (FR-012)

CONCURRENT_ORDERS = 10


@pytest.fixture
def schema_engine() -> Iterator[Engine]:
    """Motor cuyas conexiones usan un esquema propio y migrado; se borra al terminar.

    Cada hilo abre su propia conexión, así que el esquema va en las opciones de conexión y no en
    un `SET` de una sola sesión.
    """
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


def test_con_pedidos_simultaneos_el_enlace_admite_exactamente_5(schema_engine: Engine) -> None:
    """Sensibilidad verificada por mutación el 2026-12-23, contra PostgreSQL 18.7 local: sin
    `quote_count < 5` en `claim_quote_slot`, falla con `assert [IntegrityError(...)] == []` (el
    CHECK rechaza el sexto).
    """
    now = datetime.datetime.now(datetime.UTC)
    with Session(schema_engine) as session:
        cafe = catalog.create_product(session, ProductInput(name="Café", price=3500), business_id=1)
        token = catalog_links.issue_link(
            session,
            business_id=1,
            channel=Channel.TELEGRAM,
            chat_ref="555",
            customer_username=None,
            now=now,
        )
        cafe_key = str(cafe.id)
    barrier = threading.Barrier(CONCURRENT_ORDERS)
    results: list[object] = []
    errors: list[BaseException] = []

    def order(n: int) -> None:
        try:
            with Session(schema_engine) as session:
                link = catalog_links.resolve_link(session, token, now=now)
                assert link is not None
                barrier.wait(timeout=10)
                results.append(
                    place_catalog_order(
                        session,
                        link,
                        CatalogSelection((SelectedItem(cafe_key, 1),)),
                        business_id=link.business_id,
                        seen_total=3500,
                        order_key=f"llave-{n}",
                        delivery=DeliveryInput(),
                        now=now,
                    )
                )
        except BaseException as error:
            errors.append(error)

    workers = [threading.Thread(target=order, args=(n,)) for n in range(CONCURRENT_ORDERS)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=30)

    assert errors == []
    saved = [r for r in results if isinstance(r, CatalogQuoteSaved)]
    rejected = [r for r in results if isinstance(r, LinkLimitReached)]
    assert (len(saved), len(rejected)) == (5, 5)
    with Session(schema_engine) as session:
        assert session.exec(select(CatalogLink.quote_count)).one() == 5
        assert len(session.exec(select(Quote)).all()) == 5


def test_dos_pedidos_simultaneos_con_la_misma_llave_dejan_una_sola_cotizacion(
    schema_engine: Engine,
) -> None:
    """Sensibilidad verificada por mutación el 2026-12-23, contra PostgreSQL 18.7 local: sin
    capturar `IntegrityError` en `place_catalog_order`, falla con `assert [IntegrityError(...)] ==
    []`.
    """
    # FR-011 con dos toques que llegan a la vez: la restricción única decide, no la página.
    now = datetime.datetime.now(datetime.UTC)
    with Session(schema_engine) as session:
        cafe = catalog.create_product(session, ProductInput(name="Café", price=3500), business_id=1)
        token = catalog_links.issue_link(
            session,
            business_id=1,
            channel=Channel.TELEGRAM,
            chat_ref="555",
            customer_username=None,
            now=now,
        )
        cafe_key = str(cafe.id)
    barrier = threading.Barrier(2)
    results: list[object] = []
    errors: list[BaseException] = []

    def order() -> None:
        try:
            with Session(schema_engine) as session:
                link = catalog_links.resolve_link(session, token, now=now)
                assert link is not None
                barrier.wait(timeout=10)
                results.append(
                    place_catalog_order(
                        session,
                        link,
                        CatalogSelection((SelectedItem(cafe_key, 1),)),
                        business_id=link.business_id,
                        seen_total=3500,
                        order_key="misma-llave",
                        delivery=DeliveryInput(),
                        now=now,
                    )
                )
        except BaseException as error:
            errors.append(error)

    workers = [threading.Thread(target=order) for _ in range(2)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=30)

    assert errors == []
    saved = [r for r in results if isinstance(r, CatalogQuoteSaved)]
    repeated = [r for r in results if isinstance(r, AlreadyPlaced)]
    assert (len(saved), len(repeated)) == (1, 1)
    assert repeated[0].quote.id == saved[0].quote.id
    with Session(schema_engine) as session:
        assert session.exec(select(CatalogLink.quote_count)).one() == 1
        assert len(session.exec(select(Quote)).all()) == 1
        assert session.exec(select(Business.last_quote_number).where(Business.id == 1)).one() == 1
