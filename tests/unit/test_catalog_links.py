"""Enlaces del catálogo (PED-118, ciclo A2; research R1, contracts/catalog-links.md)."""

import datetime
import hashlib
import logging
import re

import pytest
from sqlmodel import Session, select

from app.models.catalog_link import CHAT_REF_MAX_LENGTH, CatalogLink, Channel
from app.services import catalog_links
from tests.doubles import add_business

NOW = datetime.datetime(2026, 12, 23, 20, 0, tzinfo=datetime.UTC)
URL_SAFE = re.compile(r"[A-Za-z0-9_-]+")


def _issue(
    session: Session,
    *,
    now: datetime.datetime = NOW,
    chat_ref: str = "555",
    business_id: int = 1,
    username: str | None = "ana_reposteria",
) -> str:
    return catalog_links.issue_link(
        session,
        business_id=business_id,
        channel=Channel.TELEGRAM,
        chat_ref=chat_ref,
        customer_username=username,
        now=now,
    )


def _rows(session: Session) -> list[CatalogLink]:
    return list(session.exec(select(CatalogLink)).all())


# (a) El token: largo, URL-safe e impredecible


def test_el_token_es_largo_y_va_seguro_en_una_direccion(session: Session) -> None:
    token = _issue(session)

    assert len(token) >= 43  # 32 bytes en base64 URL-safe: 256 bits
    assert URL_SAFE.fullmatch(token)


def test_dos_emisiones_dan_tokens_distintos(session: Session) -> None:
    assert _issue(session) != _issue(session)


# (b) Solo se guarda el hash


def test_en_la_base_solo_queda_el_hash_del_token(session: Session) -> None:
    token = _issue(session)

    (link,) = _rows(session)
    assert link.token_hash == hashlib.sha256(token.encode()).hexdigest()
    stored = [str(value) for value in link.model_dump().values()]
    assert all(token not in value for value in stored)


# (c) Vence a las 23 horas


def test_el_enlace_sirve_hasta_justo_antes_de_las_23_horas(session: Session) -> None:
    token = _issue(session)
    almost = NOW + datetime.timedelta(hours=23) - datetime.timedelta(seconds=1)

    link = catalog_links.resolve_link(session, token, now=almost)

    assert link is not None
    assert link.chat_ref == "555"


def test_a_las_23_horas_el_enlace_ya_no_sirve(session: Session) -> None:
    token = _issue(session)

    assert (
        catalog_links.resolve_link(session, token, now=NOW + datetime.timedelta(hours=23)) is None
    )


# (d) Vencido, inventado o con formato inválido: el mismo None


@pytest.mark.parametrize(
    "token",
    [
        pytest.param("x" * 43, id="inventado"),
        pytest.param("", id="vacio"),
        pytest.param("no es un token / ..", id="formato_invalido"),
    ],
)
def test_un_token_inventado_o_invalido_no_resuelve(session: Session, token: str) -> None:
    """Pasaría contra un esqueleto que devolviera None. Sensibilidad verificada por mutación el
    2026-12-23:

    - buscando sin el hash (`find_valid_link` solo con `expires_at > now`), falla «inventado» con
      `AssertionError: assert CatalogLink(...) is None`;
    - además sin la validación de formato en `resolve_link`, fallan los tres casos con lo mismo.
    """
    _issue(session)

    assert catalog_links.resolve_link(session, token, now=NOW) is None


def test_vencido_e_inventado_responden_igual(session: Session) -> None:
    """Pasaría contra un esqueleto que devolviera None. Sensibilidad verificada por mutación el
    2026-12-23: sin el filtro de vencimiento en `find_valid_link` y con `delete_expired` sin
    borrar nada, falla con `AssertionError: assert CatalogLink(...) is None` (junto con las
    pruebas de las 23 horas y del borrado).
    """
    token = _issue(session)
    later = NOW + datetime.timedelta(hours=24)

    expired = catalog_links.resolve_link(session, token, now=later)
    invented = catalog_links.resolve_link(session, "y" * 43, now=later)

    assert expired is None
    assert invented is None


# (e) El dato del chat ya no existe después del vencimiento (FR-005)


def test_al_vencer_el_chat_se_borra_con_la_siguiente_emision(session: Session) -> None:
    _issue(session, chat_ref="555", username="ana_reposteria")

    _issue(session, now=NOW + datetime.timedelta(hours=23), chat_ref="777", username=None)

    rows = _rows(session)
    assert [row.chat_ref for row in rows] == ["777"]
    assert all(row.customer_username != "ana_reposteria" for row in rows)


def test_al_vencer_el_chat_se_borra_con_la_siguiente_apertura(session: Session) -> None:
    _issue(session, chat_ref="555")

    catalog_links.resolve_link(session, "z" * 43, now=NOW + datetime.timedelta(hours=23))

    assert _rows(session) == []


def test_borrar_los_vencidos_respeta_los_vigentes_y_dice_cuantos_borro(session: Session) -> None:
    _issue(session, chat_ref="555")
    _issue(session, now=NOW + datetime.timedelta(hours=1), chat_ref="777")

    deleted = catalog_links.purge_expired_links(session, now=NOW + datetime.timedelta(hours=23))

    assert deleted == 1
    assert [row.chat_ref for row in _rows(session)] == ["777"]


# (f) El enlace es de un negocio (FR-021)


def test_el_enlace_guarda_su_negocio(session: Session) -> None:
    other = add_business(session, "Negocio B")
    token = _issue(session, business_id=other)

    link = catalog_links.resolve_link(session, token, now=NOW)

    assert link is not None
    assert link.business_id == other


# (g) Logs sin token, hash, chat ni usuario (principio VI)


def test_ningun_log_lleva_el_token_el_hash_el_chat_ni_el_usuario(
    session: Session, app_log: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    app_log.set_level(logging.DEBUG)
    app_log.set_level(logging.DEBUG, logger="pedidofacil")
    monkeypatch.setattr(logging.getLogger("pedidofacil"), "propagate", False)

    token = _issue(session, chat_ref="CHAT-CENTINELA", username="usuario_centinela")
    catalog_links.resolve_link(session, token, now=NOW)
    catalog_links.resolve_link(session, "w" * 43, now=NOW)
    catalog_links.purge_expired_links(session, now=NOW + datetime.timedelta(hours=24))

    secrets = (token, hashlib.sha256(token.encode()).hexdigest(), "CHAT-CENTINELA")
    for secret in (*secrets, "usuario_centinela"):
        assert secret not in app_log.text


def test_el_id_de_chat_mas_largo_de_telegram_cabe_en_chat_ref() -> None:
    """PED-118, ciclo A7c: el id de chat de Telegram «has at most 52 significant bits, so a signed
    64-bit integer or double-precision float type is safe» (https://core.telegram.org/bots/api,
    Chat.id, consultado el 2026-12-24). Con el signo de los grupos, el más largo cabe en chat_ref.

    El @usuario no tiene un largo máximo en la Bot API ni en https://telegram.org/faq (consultados
    el 2026-12-24); la prueba de PostgreSQL del recorrido usa el máximo de la columna (64).

    Pasa sin código nuevo. Sensibilidad verificada por mutación el 2026-12-24: con
    `CHAT_REF_MAX_LENGTH = 16`, falla con `AssertionError: assert 17 <= 16`.
    """
    longest = str(-(2**52 - 1))

    assert len(longest) == 17
    assert len(longest) <= CHAT_REF_MAX_LENGTH
