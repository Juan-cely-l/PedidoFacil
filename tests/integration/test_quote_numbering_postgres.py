"""Numeración de cotizaciones bajo concurrencia, contra PostgreSQL (PED-112, research R13).

Solo corre con `TEST_POSTGRES_URL` apuntando a un PostgreSQL local y desechable (quickstart 1.1):
en SQLite la carrera no se puede observar, porque termina en `database is locked`, que sería
fallar por otra cosa. Nunca contra Neon ni producción.
"""

import os
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, delete, text
from sqlmodel import Session, col

from app.db import build_engine
from app.models.business import Business
from app.repositories.quotes import next_quote_number
from tests.doubles import add_business

TEST_POSTGRES_URL = os.environ.get("TEST_POSTGRES_URL", "")
ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"
WAIT_LIMIT_SECONDS = 10

pytestmark = pytest.mark.skipif(
    not TEST_POSTGRES_URL,
    reason="falta TEST_POSTGRES_URL: la carrera solo se observa en PostgreSQL",
)

# Sesiones de esta base que esperan un bloqueo, sin contar la que pregunta.
WAITING_FOR_LOCK = text(
    "SELECT count(*) FROM pg_stat_activity "
    "WHERE datname = current_database() AND pid <> pg_backend_pid() "
    "AND wait_event_type = 'Lock'"
)


@pytest.fixture
def engine() -> Iterator[Engine]:
    """Motor sobre el PostgreSQL de prueba, con las migraciones aplicadas y revertidas al final."""
    postgres = build_engine(TEST_POSTGRES_URL)
    config = Config(str(ALEMBIC_INI))
    with postgres.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    yield postgres
    with postgres.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "base")
    postgres.dispose()


@pytest.fixture
def business_a(engine: Engine) -> Iterator[int]:
    """Un negocio creado para la prueba; se borra al final para que la reversión lo permita."""
    with Session(engine) as session:
        business_id = add_business(session, "Negocio A")
    yield business_id
    with Session(engine) as session:
        session.execute(delete(Business).where(col(Business.id) == business_id))
        session.commit()


def _wait_until_finished_or_blocked(engine: Engine, worker: threading.Thread) -> None:
    """Espera, con límite, a que el hilo termine o quede esperando un bloqueo de PostgreSQL."""
    deadline = time.monotonic() + WAIT_LIMIT_SECONDS
    with engine.connect() as monitor:
        while worker.is_alive():
            waiting = monitor.execute(WAITING_FOR_LOCK).scalar_one()
            # PostgreSQL congela pg_stat_activity dentro de una transacción: cada consulta en una
            # transacción nueva para ver el estado actual.
            monitor.rollback()
            if waiting:
                return
            if time.monotonic() > deadline:
                pytest.fail("la segunda sesión ni terminó ni quedó esperando un bloqueo")
            worker.join(timeout=0.01)


def test_dos_asignaciones_simultaneas_en_el_mismo_negocio_dan_numeros_distintos(
    engine: Engine, business_a: int
) -> None:
    """Dos cotizaciones simultáneas del mismo negocio reciben números distintos y seguidos.

    Es el caso normal, no uno raro: el webhook del bot procesa cada mensaje en
    `BackgroundTasks`, así que dos clientes que escriben a la vez generan dos asignaciones
    concurrentes en el mismo negocio (research R4).

    Pasos deterministas, sin `sleep` fijo: la sesión 1 pide un número y deja su transacción
    abierta; un hilo con la sesión 2 pide otro y confirma; la prueba espera a que el hilo
    termine o quede esperando un bloqueo, y entonces confirma la sesión 1. Solo se asignan
    números, sin insertar cotizaciones, para que la restricción única `(business_id, number)`
    no intervenga y el fallo, si lo hay, sea el de los números repetidos.

    Sensibilidad verificada por mutación el 2026-12-22, contra PostgreSQL 18.7 local: con
    lectura seguida de escritura en `next_quote_number` (`SELECT last_quote_number`, luego
    `UPDATE … SET last_quote_number = <leído> + 1`), la prueba falla con
    `AssertionError: números repetidos: 1 y 1`.
    """
    second: dict[str, int] = {}
    errors: list[BaseException] = []

    def assign_in_second_session() -> None:
        try:
            with Session(engine) as session_2:
                second["number"] = next_quote_number(session_2, business_id=business_a)
                session_2.commit()
        except BaseException as error:
            errors.append(error)

    with Session(engine) as session_1:
        n1 = next_quote_number(session_1, business_id=business_a)
        worker = threading.Thread(target=assign_in_second_session)
        worker.start()
        _wait_until_finished_or_blocked(engine, worker)
        session_1.commit()
    worker.join(timeout=WAIT_LIMIT_SECONDS)

    assert not worker.is_alive(), "la segunda sesión no terminó"
    assert errors == []
    n2 = second["number"]
    assert n2 == n1 + 1, f"números repetidos: {n1} y {n2}"
