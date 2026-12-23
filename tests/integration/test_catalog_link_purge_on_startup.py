"""Al arrancar, la aplicación borra los enlaces vencidos (PED-118, ciclo A2 (h); research R1).

Render apaga el servicio gratuito tras 15 minutos sin tráfico y lo reinicia cuando quiere: cada
arranque es un momento seguro para borrar el chat de los enlaces vencidos, aunque nadie escriba.
"""

import datetime
import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, select

from app.config import Settings
from app.models.catalog_link import CatalogLink, Channel
from app.services import catalog_links
from tests.doubles import create_test_schema


def _app(settings: Settings) -> FastAPI:
    from app.main import create_app  # noqa: PLC0415  (app.main crea la app al importarse)

    application = create_app(settings)
    create_test_schema(application.state.engine)
    return application


def _link(chat_ref: str, token_hash: str, expires_at: datetime.datetime) -> CatalogLink:
    return CatalogLink(
        business_id=1,
        token_hash=token_hash,
        channel=Channel.TELEGRAM,
        chat_ref=chat_ref,
        customer_username="usuario",
        created_at=expires_at - datetime.timedelta(hours=23),
        expires_at=expires_at,
    )


def test_al_arrancar_se_borran_los_enlaces_vencidos_y_se_conservan_los_vigentes(
    test_settings: Settings,
) -> None:
    application = _app(test_settings)
    now = datetime.datetime.now(datetime.UTC)
    with Session(application.state.engine) as session:
        session.add(_link("555", "a" * 64, now - datetime.timedelta(minutes=1)))
        session.add(_link("777", "b" * 64, now + datetime.timedelta(hours=22)))
        session.commit()

    with TestClient(application):
        pass

    with Session(application.state.engine) as session:
        chats = [link.chat_ref for link in session.exec(select(CatalogLink)).all()]
    assert chats == ["777"]


def test_si_el_borrado_falla_al_arrancar_la_app_arranca_igual_y_avisa_solo_el_tipo(
    test_settings: Settings,
    app_log: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Una caída de Neon al arrancar no debe impedir que el servicio arranque (research R1).
    def failing_purge(*_args: object, **_kwargs: object) -> int:
        raise OperationalError("DELETE FROM catalog_link", {}, Exception("DETALLE-CENTINELA"))

    monkeypatch.setattr(catalog_links, "purge_expired_links", failing_purge)
    application = _app(test_settings)

    with TestClient(application) as client:
        response = client.get("/health/live")

    assert response.status_code == 200
    warnings = [r for r in app_log.records if r.levelno == logging.WARNING]
    assert [r.getMessage() for r in warnings] == [
        "No se pudieron borrar los enlaces vencidos al arrancar: error=OperationalError"
    ]
    assert "DETALLE-CENTINELA" not in app_log.text
    assert all(record.exc_info is None for record in warnings)
