"""Facilidad del pedido: toques, pantallas, accesibilidad y diseño (PED-118, ciclo A8).

FR-022 (5 toques), FR-023 (dos pantallas, un botón principal abajo), FR-007 (estructura),
RD-3 (guayaba solo en lo que se toca), RD-4 (errores con ícono y texto) y el principio VI (el
token no sale en la cabecera `Referer`). Los toques se cuentan con `TestClient` y `html.parser`,
sin navegador (research R9). 360 px y el lector de pantalla se verifican a mano (quickstart).
"""

import re
from collections.abc import Iterator
from urllib.parse import urlsplit

import pytest
import time_machine
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlmodel import Session, select

from app.config import Settings
from app.models.catalog import ProductInput, VariantInput, VariantKind
from app.models.quote import Quote
from app.services import catalog
from tests.doubles import FakeIdentityProvider, ReferenceCatalog, seed_reference_catalog
from tests.integration.test_catalog_page import (
    NOW,
    Node,
    _dom,
    _fields,
    _issue,
    _main_action,
    _order_form,
    make_page_app,
)

ACTION_LIGHT = "#c4183c"  # RD-3
ACTION_DARK = "#cf2c4e"
TOUCH_MIN_PX = 44  # FR-007


@pytest.fixture
def page_app(test_settings: Settings, identity_provider: FakeIdentityProvider) -> FastAPI:
    return make_page_app(test_settings, identity_provider)


@pytest.fixture
def ref(page_app: FastAPI) -> ReferenceCatalog:
    with Session(page_app.state.engine) as session:
        return seed_reference_catalog(session)


@pytest.fixture
def extra(page_app: FastAPI) -> dict[str, str]:
    """Un pan sin presentaciones y una empanada con dos, para los recorridos de FR-022."""
    with Session(page_app.state.engine) as session:
        catalog.create_product(session, ProductInput(name="Pan", price=1500), business_id=1)
        empanada = catalog.create_product(
            session, ProductInput(name="Empanada", price=2500), business_id=1
        )
        for flavor in ("Carne", "Pollo"):
            catalog.add_variant(
                session,
                empanada.id or 0,
                VariantInput(kind=VariantKind.SABOR, value=flavor),
                business_id=1,
            )
    return {"pan": "Agregar Pan", "empanada": "Agregar Empanada — Sabor: Carne"}


class Browser:
    """Un cliente que toca lo que ve. Cuenta un toque por cada botón o enlace que toca.

    Con `htmx=True` sigue `hx-get` con la cabecera `HX-Request`, como lo haría HTMX, y toma la
    dirección de `HX-Push-Url`. Después vuelve a pedir esa dirección para seguir mirando la
    página entera: equivale a la página con la tarjeta y la barra ya cambiadas, y no es un toque.
    """

    def __init__(self, client: TestClient, *, htmx: bool) -> None:
        self.client, self.htmx = client, htmx
        self.taps = 0
        self.page = Node("#document", {})
        self.screens: list[str] = []

    def _show(self, response: Response) -> None:
        assert response.status_code == 200, response.text
        self.page = _dom(response.text)
        self.screens.append(urlsplit(str(response.url)).path)

    def open(self, url: str) -> None:
        """«Ver catálogo» en el chat: abre el enlace."""
        self.taps += 1
        self._show(self.client.get(url))

    def tap(self, name: str) -> None:
        """Toca el botón o el enlace con ese nombre accesible."""
        self.taps += 1
        (target,) = [
            n
            for n in self.page.all(lambda n: n.tag in {"button", "a"})
            if n.name() == name and "disabled" not in n.attrs
        ]
        self._follow(target)

    def tap_main(self) -> str:
        """Toca el único botón principal de la barra de abajo y devuelve lo que decía."""
        target = _main_action(self.page)
        self.taps += 1
        self._follow(target)
        return target.text()

    def _follow(self, target: Node) -> None:
        if target.tag == "a":
            self._show(self.client.get(target.attrs["href"] or ""))
            return
        form = self.page.by_id(target.attrs["form"] or "")
        fields = _fields(form)
        if target.attrs.get("name"):
            fields[target.attrs["name"] or ""] = [target.attrs.get("value") or ""]
        if (form.attrs.get("method") or "get").lower() == "post":
            self._show(self.client.post(form.attrs["action"] or "", data=fields))
        elif self.htmx:
            response = self.client.get(
                target.attrs["hx-get"] or "", params=fields, headers={"HX-Request": "true"}
            )
            assert response.status_code == 200
            target_id = (target.attrs["hx-target"] or "").removeprefix("#")
            assert _dom(response.text).by_id(target_id)  # la tarjeta que cambia HTMX
            self._show(self.client.get(response.headers["hx-push-url"]))
        else:
            action = (target.attrs["formaction"] or "").split("#", 1)[0]
            self._show(self.client.get(action, params=fields))


@pytest.fixture
def client(page_app: FastAPI) -> Iterator[TestClient]:
    with TestClient(page_app) as test_client, time_machine.travel(NOW, tick=False):
        yield test_client


def _quote(application: FastAPI) -> Quote:
    with Session(application.state.engine) as session:
        (quote,) = session.exec(select(Quote)).all()
        _ = quote.lines
        return quote


# FR-022: 5 toques para dos productos, con y sin presentaciones, con y sin HTMX


@pytest.mark.parametrize("htmx", [True, False], ids=["con_htmx", "sin_htmx"])
@pytest.mark.parametrize(
    "products",
    [
        pytest.param(("Agregar Café", "pan"), id="sin_presentaciones"),
        pytest.param(
            ("Agregar Torta de chocolate — Tamaño: Mediana", "empanada"), id="con_presentaciones"
        ),
    ],
)
def test_fr022_dos_productos_se_piden_en_5_toques(  # noqa: PLR0913, PLR0917  (fixtures y casos)
    client: TestClient,
    page_app: FastAPI,
    ref: ReferenceCatalog,
    extra: dict[str, str],
    products: tuple[str, str],
    htmx: bool,
) -> None:
    """Regresión (FR-022): pasaba desde A7b. Sensibilidad verificada por mutación el 2026-12-24:

    - con «Ver pedido» llevando al catálogo y no al resumen (`href="/pedir/{{ token }}"` en
      `_bar.html`), fallan los cuatro casos con `KeyError: 'form'`;
    - sin la cabecera `HX-Push-Url` en la respuesta de HTMX, fallan los dos casos con HTMX con
      `KeyError: 'hx-push-url'`.
    """
    browser = Browser(client, htmx=htmx)
    first, second = products[0], extra[products[1]]

    browser.open(f"/pedir/{_issue(page_app)}")  # «Ver catálogo»
    browser.tap(first)  # «Agregar»
    browser.tap(second)  # «Agregar»
    browser.tap_main()  # «Ver pedido»
    browser.tap_main()  # «Pedir cotización»

    assert browser.taps == 5
    assert len(_quote(page_app).lines) == 2


# FR-023: solo dos pantallas, catálogo y resumen, más la confirmación; un botón principal abajo


def test_fr023_dos_pantallas_y_la_confirmacion_cada_una_con_un_boton_principal(
    client: TestClient,
    page_app: FastAPI,
    ref: ReferenceCatalog,
) -> None:
    browser = Browser(client, htmx=False)
    browser.open(f"/pedir/{_issue(page_app)}")
    browser.tap("Agregar Café")
    labels = []
    for _ in range(3):  # catálogo, resumen y confirmación
        action = _main_action(browser.page)
        assert re.search(r"[A-Za-zÁÉÍÓÚáéíóúñ]{3,}", action.text())  # dice con palabras qué hace
        labels.append(action.text().split(" (")[0])
        if len(labels) < 3:
            browser.tap_main()

    screens = [re.sub(r"/pedir/[^/]+", "/pedir/{token}", s) for s in browser.screens]
    assert list(dict.fromkeys(screens)) == [
        "/pedir/{token}",
        "/pedir/{token}/pedido",
        "/pedir/{token}/listo/" + screens[-1].rsplit("/", 1)[1],
    ]
    assert labels[:2] == ["Ver pedido", "Pedir cotización"]


# FR-007: la estructura que necesitan el celular y el lector de pantalla


def _pages(client: TestClient, page_app: FastAPI, ref: ReferenceCatalog) -> list[Response]:
    token = _issue(page_app)
    cafe = str(ref.cafe_id)
    catalog_page = client.get(f"/pedir/{token}", params={"s": [f"{cafe}x1"]})
    summary = client.get(f"/pedir/{token}/pedido", params={"s": [f"{cafe}x1"]})
    placed = client.post(f"/pedir/{token}/pedido", data=_fields(_order_form(_dom(summary.text))))
    invalid = client.get(f"/pedir/{'A' * 43}")
    return [catalog_page, summary, placed, invalid]


def test_fr007_cada_pagina_tiene_viewport(
    client: TestClient,
    page_app: FastAPI,
    ref: ReferenceCatalog,
) -> None:
    """Regresión: pasaba desde A7a. Sensibilidad verificada por mutación el 2026-12-24: sin el
    `meta viewport` en `layout.html`, falla con `ValueError: not enough values to unpack`.
    """
    for response in _pages(client, page_app, ref):
        (viewport,) = _dom(response.text).all(
            lambda n: n.tag == "meta" and n.attrs.get("name") == "viewport"
        )
        assert "width=device-width" in (viewport.attrs.get("content") or "")


def test_fr007_cada_agregar_tiene_el_nombre_del_producto(
    client: TestClient,
    page_app: FastAPI,
    ref: ReferenceCatalog,
) -> None:
    """Regresión: pasaba desde A7a. Sensibilidad verificada por mutación el 2026-12-24: con
    `aria-label="Agregar"` sin el producto en `_card.html`, falla con `AssertionError: assert
    ['Agregar', '...r', 'Agregar'] == ['Agregar Caf...año: Mediana']`.
    """
    page = _dom(client.get(f"/pedir/{_issue(page_app)}").text)

    names = [b.name() for b in page.buttons() if b.text() == "Agregar"]
    assert sorted(names) == [
        "Agregar Café",
        "Agregar Torta de chocolate — Tamaño: Grande",
        "Agregar Torta de chocolate — Tamaño: Mediana",
    ]


def test_fr007_la_barra_anuncia_los_cambios_al_lector_de_pantalla(
    client: TestClient,
    page_app: FastAPI,
    ref: ReferenceCatalog,
) -> None:
    page = _dom(client.get(f"/pedir/{_issue(page_app)}").text)

    assert page.by_id("barra").attrs.get("aria-live") == "polite"


def test_rd4_cada_mensaje_tiene_role_alert_icono_y_texto(
    client: TestClient,
    page_app: FastAPI,
    ref: ReferenceCatalog,
) -> None:
    """Regresión de RD-4: pasaba desde A7b. Sensibilidad verificada por mutación el 2026-12-24:
    sin el ícono del aviso en `summary.html`, falla con «el mensaje no se distingue solo por el
    color: lleva un ícono».
    """
    token = _issue(page_app)
    cafe = str(ref.cafe_id)
    form = _fields(
        _order_form(_dom(client.get(f"/pedir/{token}/pedido", params={"s": [f"{cafe}x1"]}).text))
    )
    pages = [
        client.get(f"/pedir/{'A' * 43}"),  # enlace que no sirve
        client.post(f"/pedir/{token}/pedido", data=form | {"seen_total": ["1"]}),  # precio
        client.post(f"/pedir/{token}/pedido", data=form | {"delivery_date": ["mañana"]}),  # entrada
    ]

    for response in pages:
        (alert,) = _dom(response.text).all(lambda n: n.attrs.get("role") == "alert")
        icons = alert.all(lambda n: n.attrs.get("aria-hidden") == "true")
        assert icons, "el mensaje no se distingue solo por el color: lleva un ícono"
        assert len(alert.text()) > len(icons[0].text()) + 10  # y un texto que dice qué pasó


def _css(html: str) -> str:
    return "\n".join(n.text() for n in _dom(html).all(lambda n: n.tag == "style"))


def _rules(css: str) -> list[tuple[str, str]]:
    return [(selector.strip(), body) for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css)]


def test_fr007_los_botones_y_enlaces_tocables_miden_al_menos_44_px(
    client: TestClient,
    page_app: FastAPI,
    ref: ReferenceCatalog,
) -> None:
    for response in _pages(client, page_app, ref)[:2]:
        rules = _rules(_css(response.text))
        sizes = [
            int(size)
            for selector, body in rules
            if "button" in selector and '[role="button"]' in selector
            for size in re.findall(r"min-height:\s*(\d+)px", body)
        ]
        assert sizes, "falta la regla del tamaño mínimo de toque"
        assert min(sizes) >= TOUCH_MIN_PX


def test_rd3_el_color_de_accion_es_guayaba_y_solo_en_lo_que_se_toca(
    client: TestClient,
    page_app: FastAPI,
    ref: ReferenceCatalog,
) -> None:
    css = _css(_pages(client, page_app, ref)[0].text).lower()

    assert ACTION_LIGHT in css
    assert ACTION_DARK in css
    dark = css.index("prefers-color-scheme: dark")
    assert css.index(ACTION_DARK) > dark  # el tono oscuro, solo en modo oscuro
    # Solo en lo que se toca: el color no pinta el fondo ni el texto de la página.
    for selector, body in _rules(css):
        if ACTION_LIGHT in body or ACTION_DARK in body:
            assert not re.search(r"(^|[\s,])(body|html|main|h1|h2|h3|p)([\s,]|$)", selector)


# Principio VI: el token no viaja en la cabecera Referer hacia el CDN de Pico.css y HTMX


def test_las_paginas_del_catalogo_no_envian_referer(
    client: TestClient,
    page_app: FastAPI,
    ref: ReferenceCatalog,
) -> None:
    for response in _pages(client, page_app, ref):
        assert response.headers.get("referrer-policy") == "no-referrer"
        (meta,) = _dom(response.text).all(
            lambda n: n.tag == "meta" and n.attrs.get("name") == "referrer"
        )
        assert meta.attrs.get("content") == "no-referrer"
