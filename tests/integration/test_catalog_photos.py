"""La foto en el catálogo del cliente (PED-118, parte C, ciclo C5; historia 2, FR-007, SC-006).

Escenarios 1 y 4, FR-016 (las presentaciones usan la foto de su producto), FR-021 y el ADR 0008
(listar el catálogo no carga el contenido de las fotos). Research R14 (f) y (g).
"""

import io
import os
import re
from collections.abc import Iterator

import pytest
import time_machine
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import event
from sqlmodel import Session

from app.config import Settings
from app.models.catalog import ProductInput
from app.models.photo import ProductPhoto
from app.services import catalog
from app.services.photos import MAX_PHOTO_BYTES, PHOTO_MEDIA_TYPE, set_photo
from tests.doubles import (
    FakeIdentityProvider,
    ReferenceCatalog,
    add_business,
    seed_reference_catalog,
)
from tests.integration.test_catalog_page import NOW, Node, _dom, _issue, make_page_app

PHOTO_SRC = re.compile(r"/fotos/(\d+)/([A-Za-z0-9_-]{22})")
EAGER_IMAGES = 4  # research R14 (f): desde la quinta tarjeta, loading="lazy"
HTML_BUDGET = 60_000  # research R14 (g): el HTML del catálogo con 30 fotos


@pytest.fixture
def page_app(test_settings: Settings, identity_provider: FakeIdentityProvider) -> FastAPI:
    return make_page_app(test_settings, identity_provider)


@pytest.fixture
def ref(page_app: FastAPI) -> ReferenceCatalog:
    """«Torta de chocolate» (Mediana y Grande) y «Café», todavía sin foto."""
    with Session(page_app.state.engine) as session:
        return seed_reference_catalog(session)


@pytest.fixture
def client(page_app: FastAPI) -> Iterator[TestClient]:
    """Cliente sin sesión, como el cliente del negocio que abre el enlace."""
    with TestClient(page_app) as test_client, time_machine.travel(NOW, tick=False):
        yield test_client


def _png(color: str = "orange") -> io.BytesIO:
    buffer = io.BytesIO()
    Image.new("RGB", (300, 200), color).save(buffer, "PNG")
    buffer.seek(0)
    return buffer


def _photo(application: FastAPI, product_id: int, *, business_id: int = 1) -> str:
    with Session(application.state.engine) as session:
        return set_photo(session, product_id, _png(), business_id=business_id, now=NOW)


def _page(client: TestClient, token: str) -> Node:
    response = client.get(f"/pedir/{token}")
    assert response.status_code == 200
    return _dom(response.text)


def _images(node: Node) -> list[Node]:
    return node.all(lambda n: n.tag == "img")


# (a) Escenario 1: la tarjeta con foto


def test_escenario_1_la_tarjeta_muestra_la_foto_con_el_nombre_como_texto_alternativo(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    key = _photo(page_app, ref.cafe_id)

    card = _page(client, _issue(page_app)).by_id(f"p-{ref.cafe_id}")

    images = _images(card)
    assert len(images) == 1, "la tarjeta no tiene la foto"
    (image,) = images
    assert image.attrs.get("src") == f"/fotos/1/{key}"
    assert image.attrs.get("alt") == "Café"  # FR-007
    assert (image.attrs.get("width"), image.attrs.get("height")) == ("104", "104")
    assert image.attrs.get("decoding") == "async"
    assert client.get(f"/fotos/1/{key}").headers["content-type"] == PHOTO_MEDIA_TYPE


# (b) Escenario 4: sin foto, una imagen genérica y se pide igual


def test_escenario_4_sin_foto_hay_una_imagen_generica_y_se_pide_igual(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    _photo(page_app, ref.torta_id)

    card = _page(client, _issue(page_app)).by_id(f"p-{ref.cafe_id}")

    assert _images(card) == []
    generics = card.all(lambda n: n.tag == "svg")
    assert len(generics) == 1, "la tarjeta no tiene la imagen genérica"
    (generic,) = generics
    assert generic.attrs.get("role") == "img"
    assert generic.attrs.get("aria-label") == "Café"  # FR-007
    assert "Agregar Café" in card.button_names()


# (c) FR-016: las presentaciones usan la foto de su producto


def test_fr016_las_presentaciones_comparten_la_foto_de_su_producto(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    key = _photo(page_app, ref.torta_id)

    card = _page(client, _issue(page_app)).by_id(f"p-{ref.torta_id}")

    assert [image.attrs.get("src") for image in _images(card)] == [f"/fotos/1/{key}"]
    assert {
        "Agregar Torta de chocolate — Tamaño: Mediana",
        "Agregar Torta de chocolate — Tamaño: Grande",
    } <= card.button_names()


# (d) ADR 0008: listar el catálogo no carga el contenido de las fotos


def test_listar_el_catalogo_no_carga_el_contenido_de_las_fotos(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    _photo(page_app, ref.cafe_id)
    token = _issue(page_app)
    statements: list[str] = []

    def _record(_conn: object, _cursor: object, statement: str, *_args: object) -> None:
        statements.append(statement)

    event.listen(page_app.state.engine, "before_cursor_execute", _record)
    try:
        _page(client, token)
    finally:
        event.remove(page_app.state.engine, "before_cursor_execute", _record)

    photo_statements = [s for s in statements if "product_photo" in s]
    assert photo_statements, "el catálogo no consultó las fotos"
    assert all("content" not in s for s in photo_statements)


# (e) FR-021: el catálogo de un enlace solo muestra fotos de su negocio


def test_fr021_el_catalogo_de_un_enlace_solo_muestra_fotos_de_su_negocio(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    with Session(page_app.state.engine) as session:
        other = add_business(session, "Panadería del barrio")
        pandebono = catalog.create_product(
            session, ProductInput(name="Pandebono", price=2200), business_id=other
        )
    assert pandebono.id is not None
    own_key = _photo(page_app, ref.cafe_id)
    other_key = _photo(page_app, pandebono.id, business_id=other)

    response = client.get(f"/pedir/{_issue(page_app, business_id=other)}")

    sources = [image.attrs.get("src") for image in _images(_dom(response.text))]
    assert sources == [f"/fotos/{other}/{other_key}"]
    assert own_key not in response.text


# (f) HTMX: la tarjeta que responde un toque trae su foto


def test_htmx_la_tarjeta_que_responde_un_toque_trae_su_foto(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    key = _photo(page_app, ref.cafe_id)

    response = client.get(
        f"/pedir/{_issue(page_app)}",
        params={"op": f"mas:{ref.cafe_id}"},
        headers={"HX-Request": "true"},
        follow_redirects=False,
    )

    assert response.status_code == 200
    card = _dom(response.text).by_id(f"p-{ref.cafe_id}")
    assert [image.attrs.get("src") for image in _images(card)] == [f"/fotos/1/{key}"]


# (g) SC-006 automática: 30 fotos sin hacer pesada la primera pantalla


def test_sc006_con_30_fotos_el_html_es_liviano_y_solo_las_primeras_se_cargan_de_inmediato(
    client: TestClient, page_app: FastAPI
) -> None:
    with Session(page_app.state.engine) as session:
        for n in range(30):
            product = catalog.create_product(
                session, ProductInput(name=f"Producto {n:02d}", price=1000 + n), business_id=1
            )
            assert product.id is not None
            # El peor caso de FR-017: cada foto, de 150 KB.
            session.add(
                ProductPhoto(
                    business_id=1,
                    product_id=product.id,
                    photo_key=f"{n:02d}".ljust(22, "x"),
                    media_type=PHOTO_MEDIA_TYPE,
                    content=os.urandom(MAX_PHOTO_BYTES),
                    updated_at=NOW,
                )
            )
        session.commit()

    response = client.get(f"/pedir/{_issue(page_app)}")

    assert len(response.content) < HTML_BUDGET
    images = _images(_dom(response.text))
    assert len(images) == 30
    assert all(i.attrs.get("width") == "104" and i.attrs.get("height") == "104" for i in images)
    lazy = [i.attrs.get("loading") == "lazy" for i in images]
    assert lazy == [False] * EAGER_IMAGES + [True] * (30 - EAGER_IMAGES)
