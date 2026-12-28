"""El acabado visual de la página del cliente (PED-118, parte C, ciclos V1 a V4; research R15).

Se toma el aspecto del prototipo aprobado, sin su JavaScript, sobre Pico.css (RD-1). Las pruebas
leen el HTML y el CSS como en `test_catalog_taps.py`: 360 px, el modo oscuro y la comparación con
el prototipo se verifican a mano (quickstart).
"""

import hashlib
import re
from collections.abc import Iterator
from pathlib import Path

import pytest
import time_machine
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.config import Settings
from app.security import PUBLIC_PATHS
from tests.doubles import FakeIdentityProvider, ReferenceCatalog, seed_reference_catalog
from tests.integration.test_catalog_page import NOW, _dom, make_page_app
from tests.integration.test_catalog_taps import _css, _pages, _rules

FONT_PATH = "/fuentes/figtree-latin-wght-normal.woff2"
FONT_DIR = Path(__file__).resolve().parents[2] / "app" / "static" / "fuentes"
# El de @fontsource-variable/figtree 6.0.0, del registro de npm (app/static/fuentes/ORIGEN.md).
FONT_SHA256 = "85d7f36bea5381fb9d47b8bf214dcac04a358c7f8676cb186cf0ecbc4ca3968f"
IMMUTABLE = "public, max-age=31536000, immutable"
PF_VARIABLES = ("--pf-superficie", "--pf-texto", "--pf-gris", "--pf-linea", "--pf-suave")
DARK = "prefers-color-scheme: dark"


@pytest.fixture
def page_app(test_settings: Settings, identity_provider: FakeIdentityProvider) -> FastAPI:
    return make_page_app(test_settings, identity_provider)


@pytest.fixture
def ref(page_app: FastAPI) -> ReferenceCatalog:
    with Session(page_app.state.engine) as session:
        return seed_reference_catalog(session)


@pytest.fixture
def client(page_app: FastAPI) -> Iterator[TestClient]:
    """Cliente sin sesión, como el cliente del negocio que abre el enlace."""
    with TestClient(page_app) as test_client, time_machine.travel(NOW, tick=False):
        yield test_client


# ---------------------------------------------------------------------------------------------
# Ciclo V1: Figtree y la base del acabado (R15 i, j y l)


def test_v1_la_fuente_se_sirve_sin_sesion_como_woff2_inmutable(client: TestClient) -> None:
    response = client.get(FONT_PATH)

    assert response.status_code == 200
    assert response.headers["content-type"] == "font/woff2"
    assert response.headers["cache-control"] == IMMUTABLE
    assert response.content[:4] == b"wOF2"


def test_v1_la_fuente_es_una_ruta_publica_exacta() -> None:
    assert FONT_PATH in PUBLIC_PATHS


def test_v1_junto_a_la_fuente_van_su_licencia_y_su_origen() -> None:
    for name in ("figtree-latin-wght-normal.woff2", "OFL.txt", "ORIGEN.md"):
        assert (FONT_DIR / name).is_file(), f"falta app/static/fuentes/{name}"
    license_text = (FONT_DIR / "OFL.txt").read_text(encoding="utf-8")
    origin = (FONT_DIR / "ORIGEN.md").read_text(encoding="utf-8")

    assert "SIL OPEN FONT LICENSE Version 1.1" in license_text
    assert "The Figtree Project Authors" in license_text
    assert "@fontsource-variable/figtree" in origin
    assert "6.0.0" in origin
    assert "https://registry.npmjs.org/@fontsource-variable/figtree/-/figtree-6.0.0.tgz" in origin
    assert "dist.integrity" in origin
    assert re.search(r"consultado el \d{4}-\d{2}-\d{2}", origin)
    font = (FONT_DIR / "figtree-latin-wght-normal.woff2").read_bytes()
    assert hashlib.sha256(font).hexdigest() == FONT_SHA256
    assert FONT_SHA256 in origin


def test_v1_cada_pagina_del_cliente_declara_figtree_con_respaldo(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    for response in _pages(client, page_app, ref):
        css = _css(response.text)
        faces = [body for selector, body in _rules(css) if "@font-face" in selector]
        assert len(faces) == 1, str(response.url)
        (face,) = faces
        assert f'url("{FONT_PATH}") format("woff2")' in face
        assert re.search(r"font-display:\s*swap", face)
        assert re.search(r"font-weight:\s*300 900", face)
        assert any(
            re.search(r"font-family:\s*Figtree,\s*system-ui,\s*sans-serif", body)
            for selector, body in _rules(css)
            if "@font-face" not in selector
        ), str(response.url)


def test_v1_las_variables_propias_existen_en_claro_y_en_oscuro(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    for response in _pages(client, page_app, ref):
        css = _css(response.text)
        light, dark = css[: css.index(DARK)], css[css.index(DARK) :]
        for variable in PF_VARIABLES:
            assert re.search(rf"{variable}:\s*#[0-9a-fA-F]{{6}}", light), variable
            assert re.search(rf"{variable}:\s*#[0-9a-fA-F]{{6}}", dark), variable


def test_v1_los_estilos_viven_en_un_solo_lugar(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    for response in _pages(client, page_app, ref):
        page = _dom(response.text)
        (head,) = page.all(lambda n: n.tag == "head")
        styles = page.all(lambda n: n.tag == "style")
        assert len(styles) == 1, str(response.url)
        assert styles[0] in head.all(lambda n: n.tag == "style"), str(response.url)
