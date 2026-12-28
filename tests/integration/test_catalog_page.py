"""Página pública del catálogo (PED-118, ciclo A7a; specs/007-catalogo-con-fotos).

Historia 1, escenarios 2, 3, 4, 9 y 10; FR-006, FR-008, FR-021; research R4 (la selección vive
en la dirección, HTMX con `hx-push-url` y, sin HTMX, la página entera con el ancla `#p-{id}`).
Sin sesión: el enlace es la única credencial (research R8). Ninguna prueba llama a la red.

Cada toque es un `GET` con la selección actual (`s`) y una operación (`op`): `mas:<ítem>`
(«Agregar» y «+»), `menos:<ítem>` (el botón de restar) y `quitar:<ítem>` («Quitar»). Sin HTMX
responde 303 a la dirección canónica, sin `op`, para que recargar no repita el toque; con HTMX
responde la tarjeta y la barra, y la dirección canónica va en `HX-Push-Url`.
"""

import datetime
import logging
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any, NoReturn
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
import time_machine
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, col, select

from app.config import Settings
from app.dependencies import get_quote_extractor
from app.models.catalog import Product, ProductInput
from app.models.catalog_link import CatalogLink, Channel
from app.models.quote import (
    ORDER_KEY_MAX_LENGTH,
    AiOutcome,
    DeliveryInput,
    LineStatus,
    Quote,
    QuoteOrigin,
)
from app.services import catalog
from app.services.catalog_links import LINK_LIFETIME, issue_link, resolve_link
from app.services.catalog_orders import CatalogQuoteSaved, parse_selection, place_catalog_order
from app.services.identity import get_identity_provider
from app.services.quotes import quote_total
from app.services.telegram_replies import catalog_summary_text, owner_notice, pesos
from tests.doubles import (
    FakeIdentityProvider,
    RecordingSender,
    ReferenceCatalog,
    SentToChannel,
    add_business,
    create_test_schema,
    log_in,
    seed_reference_catalog,
)

NOW = datetime.datetime(2026, 12, 24, 15, 0, tzinfo=datetime.UTC)
CUSTOMER_CHAT = "555"
OWNER_CHAT = 999
INVALID_LINK_TEXT = "Este enlace ya no sirve. Vuelve al chat y escríbenos para recibir uno nuevo."
LIMIT_TEXT = "Ya elegiste 30 productos distintos, el máximo de una cotización."
VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source"}


# Un DOM mínimo con html.parser: las pruebas leen la página como la leería el cliente.


@dataclass
class Node:
    tag: str
    attrs: dict[str, str | None]
    children: list["Node | str"] = field(default_factory=list)

    def text(self) -> str:
        """El texto visible, con los espacios normalizados."""
        parts: list[str] = []
        for child in self.children:
            parts.append(child if isinstance(child, str) else child.text())
        return " ".join(" ".join(parts).split())

    def name(self) -> str:
        """El nombre accesible: `aria-label` o, si no tiene, el texto."""
        return self.attrs.get("aria-label") or self.text()

    def all(self, predicate: Callable[["Node"], bool] = lambda _: True) -> list["Node"]:
        found: list[Node] = []
        for child in self.children:
            if isinstance(child, Node):
                if predicate(child):
                    found.append(child)
                found.extend(child.all(predicate))
        return found

    def by_id(self, element_id: str) -> "Node":
        (node,) = self.all(lambda n: n.attrs.get("id") == element_id)
        return node

    def buttons(self) -> list["Node"]:
        return self.all(lambda n: n.tag == "button")

    def button(self, name: str) -> "Node":
        """El único botón con ese nombre accesible."""
        (node,) = [b for b in self.buttons() if b.name() == name]
        return node

    def button_names(self) -> set[str]:
        return {b.name() for b in self.buttons()}


class _Builder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("#document", {})
        self.stack = [self.root]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = Node(tag, dict(attrs))
        self.stack[-1].children.append(node)
        if tag not in VOID_TAGS:
            self.stack.append(node)

    def handle_endtag(self, tag: str) -> None:
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                return

    def handle_data(self, data: str) -> None:
        self.stack[-1].children.append(data)


def _dom(html: str) -> Node:
    builder = _Builder()
    builder.feed(html)
    builder.close()
    return builder.root


# Aplicación y datos


def make_page_app(test_settings: Settings, identity_provider: FakeIdentityProvider) -> FastAPI:
    """La app con el canal de prueba como Telegram (research R3) y el chat del dueño.

    El proveedor de identidad simulado deja entrar al dueño para ver el detalle (escenario 8).
    """
    from app.main import create_app  # noqa: PLC0415  (app.main crea la app al importarse)

    settings = test_settings.model_copy(update={"owner_telegram_chat_id": OWNER_CHAT})
    application = create_app(settings)
    create_test_schema(application.state.engine)
    application.state.channel_senders = {"telegram": RecordingSender()}
    application.dependency_overrides[get_identity_provider] = lambda: identity_provider
    return application


@pytest.fixture
def page_app(test_settings: Settings, identity_provider: FakeIdentityProvider) -> FastAPI:
    return make_page_app(test_settings, identity_provider)


@pytest.fixture
def public(page_app: FastAPI) -> Iterator[TestClient]:
    """Cliente sin sesión: así abre el enlace el cliente del negocio (FR-002)."""
    with TestClient(page_app) as client, time_machine.travel(NOW, tick=False):
        yield client


@pytest.fixture
def ref(page_app: FastAPI) -> ReferenceCatalog:
    with Session(page_app.state.engine) as session:
        return seed_reference_catalog(session)


def _issue(
    application: FastAPI,
    *,
    business_id: int = 1,
    channel: Channel = Channel.TELEGRAM,
    username: str | None = None,
    chat_ref: str = CUSTOMER_CHAT,
) -> str:
    with Session(application.state.engine) as session:
        return issue_link(
            session,
            business_id=business_id,
            channel=channel,
            chat_ref=chat_ref,
            customer_username=username,
            now=NOW,
        )


@pytest.fixture
def token(page_app: FastAPI, ref: ReferenceCatalog) -> str:
    return _issue(page_app)


def _key(product_id: int, variant_id: int | None = None) -> str:
    return f"{product_id}" if variant_id is None else f"{product_id}:{variant_id}"


def _open(client: TestClient, token: str, *selected: str, **headers: str) -> Response:
    return client.get(
        f"/pedir/{token}", params={"s": list(selected)}, headers=headers, follow_redirects=False
    )


def _tap(client: TestClient, token: str, op: str, *selected: str) -> Response:
    """Un toque sin HTMX: la selección actual y la operación."""
    return client.get(
        f"/pedir/{token}", params={"s": list(selected), "op": op}, follow_redirects=False
    )


def _canonical(url: str, token: str) -> tuple[list[str], str]:
    """La selección y el ancla de una dirección canónica del catálogo, sin `op`."""
    parts = urlsplit(url)
    assert parts.path == f"/pedir/{token}"
    query = parse_qs(parts.query)
    assert set(query) <= {"s"}
    return query.get("s", []), parts.fragment


def _page(client: TestClient, token: str, *selected: str) -> Node:
    response = _open(client, token, *selected)
    assert response.status_code == 200
    return _dom(response.text)


# Enlace válido, vencido, inventado o mal formado (FR-003, FR-004; contrato de las páginas)


def test_un_enlace_vigente_muestra_el_catalogo_sin_sesion(public: TestClient, token: str) -> None:
    response = _open(public, token)

    assert response.status_code == 200
    text = _dom(response.text).text()
    assert "Torta de chocolate" in text
    assert "Café" in text
    assert "$ 3.500" in text
    assert "$ 45.000" in text
    assert "$ 60.000" in text


@pytest.mark.parametrize("case", ["vencido", "inventado", "mal_formado"])
def test_un_enlace_vencido_inventado_o_mal_formado_responde_404_igual(
    public: TestClient, page_app: FastAPI, token: str, case: str
) -> None:
    candidates = {
        "vencido": token,
        "inventado": "A" * 43,
        "mal_formado": "no-es-un-token",
    }
    reference = _open(public, "B" * 43)  # otro inventado: la respuesta de referencia

    with time_machine.travel(NOW + LINK_LIFETIME, tick=False):
        response = _open(public, candidates[case])

    assert response.status_code == 404
    assert INVALID_LINK_TEXT in _dom(response.text).text()
    assert "Torta de chocolate" not in response.text
    # No revela si el enlace existió: mismo estado y mismo cuerpo que uno inventado.
    assert (response.status_code, response.text) == (reference.status_code, reference.text)


# Escenario 2: «Agregar» deja cantidad 1, con los botones de sumar, restar y «Quitar»


def test_escenario_2_agregar_deja_cantidad_1_con_mas_menos_y_quitar(
    public: TestClient, token: str, ref: ReferenceCatalog
) -> None:
    cafe = _key(ref.cafe_id)
    page = _page(public, token)
    assert "Agregar Café" in page.by_id(f"p-{ref.cafe_id}").button_names()

    response = _tap(public, token, f"mas:{cafe}")

    assert response.status_code == 303
    selection, anchor = _canonical(response.headers["location"], token)
    assert (selection, anchor) == ([f"{cafe}x1"], f"p-{ref.cafe_id}")
    card = _page(public, token, *selection).by_id(f"p-{ref.cafe_id}")
    names = card.button_names()
    assert "Agregar Café" not in names
    assert {"Agregar otro de Café", "Quitar uno de Café", "Quitar Café"} <= names
    assert card.button("Quitar Café").text() == "Quitar"
    assert "1" in card.text().split()


@pytest.mark.parametrize(
    ("op", "before", "after"),
    [
        pytest.param("mas", 2, 3, id="mas_suma_uno"),
        pytest.param("menos", 2, 1, id="menos_resta_uno"),
        pytest.param("menos", 1, None, id="menos_en_1_lo_quita"),
        pytest.param("quitar", 5, None, id="quitar_lo_quita"),
        pytest.param("mas", 999, 999, id="mas_no_pasa_de_999"),
    ],
)
def test_mas_menos_y_quitar_cambian_solo_ese_item(  # noqa: PLR0913, PLR0917  (fixtures y casos)
    public: TestClient, token: str, ref: ReferenceCatalog, op: str, before: int, after: int | None
) -> None:
    cafe, mediana = _key(ref.cafe_id), _key(ref.torta_id, ref.mediana_id)

    response = _tap(public, token, f"{op}:{cafe}", f"{mediana}x2", f"{cafe}x{before}")

    assert response.status_code == 303
    selection, _ = _canonical(response.headers["location"], token)
    expected = [f"{mediana}x2"] + ([] if after is None else [f"{cafe}x{after}"])
    assert selection == expected


@pytest.mark.parametrize(
    "op", ["mas:abc", "borrar:1", "mas", "mas:99999"], ids=["item", "accion", "vacia", "ajeno"]
)
def test_una_operacion_invalida_no_cambia_la_seleccion(
    public: TestClient, token: str, ref: ReferenceCatalog, op: str
) -> None:
    cafe = _key(ref.cafe_id)

    response = _tap(public, token, op, f"{cafe}x2")

    assert response.status_code == 303
    selection, _ = _canonical(response.headers["location"], token)
    assert selection == [f"{cafe}x2"]


# Escenario 3: cada presentación con su precio y su «Agregar»; el producto sin botón


def test_escenario_3_cada_presentacion_tiene_su_precio_y_su_agregar(
    public: TestClient, token: str, ref: ReferenceCatalog
) -> None:
    """Desde la parte C (research R15 h, aprobado por el autor el 2026-12-27), la tarjeta dice
    «Elige el tamaño» una vez y cada fila solo su valor, como el prototipo. Los nombres accesibles
    siguen llevando el tipo."""
    card = _page(public, token).by_id(f"p-{ref.torta_id}")

    assert {b.name() for b in card.buttons() if b.name().startswith("Agregar")} == {
        "Agregar Torta de chocolate — Tamaño: Mediana",
        "Agregar Torta de chocolate — Tamaño: Grande",
    }
    assert "Agregar Torta de chocolate" not in card.button_names()
    text = card.text()
    assert "Elige el tamaño" in text
    assert "Mediana $ 45.000" in text
    assert "Grande $ 60.000" in text


def test_escenario_3_agregar_una_presentacion_la_elige_y_deja_la_otra_disponible(
    public: TestClient, token: str, ref: ReferenceCatalog
) -> None:
    mediana = _key(ref.torta_id, ref.mediana_id)

    response = _tap(public, token, f"mas:{mediana}")

    selection, anchor = _canonical(response.headers["location"], token)
    assert (selection, anchor) == ([f"{mediana}x1"], f"p-{ref.torta_id}")
    names = _page(public, token, *selection).by_id(f"p-{ref.torta_id}").button_names()
    assert "Quitar Torta de chocolate — Tamaño: Mediana" in names
    assert "Agregar Torta de chocolate — Tamaño: Mediana" not in names
    assert "Agregar Torta de chocolate — Tamaño: Grande" in names


# Escenario 4: la barra muestra la cantidad y el total, calculados en el servidor


def _main_action(page: Node) -> Node:
    """El único botón principal de la barra de abajo (FR-023)."""
    bar = page.by_id("barra")
    (action,) = bar.all(lambda n: "data-principal" in n.attrs)
    return action


def test_escenario_4_la_barra_muestra_cuantos_lleva_y_el_total(
    public: TestClient, token: str, ref: ReferenceCatalog
) -> None:
    mediana, cafe = _key(ref.torta_id, ref.mediana_id), _key(ref.cafe_id)

    action = _main_action(_page(public, token, f"{mediana}x2", f"{cafe}x1"))

    assert "Ver pedido (3)" in action.text()  # 2 tortas y 1 café
    assert "$ 93.500" in action.text()  # 2 x 45.000 + 3.500, del catálogo vigente


def test_escenario_4_el_total_sale_del_catalogo_aunque_el_precio_cambie(
    public: TestClient, page_app: FastAPI, token: str, ref: ReferenceCatalog
) -> None:
    cafe = _key(ref.cafe_id)
    with Session(page_app.state.engine) as session:
        product = session.get(Product, ref.cafe_id)
        assert product is not None
        product.price = 4000  # el dueño cambió el precio después de abrir el enlace
        session.add(product)
        session.commit()

    action = _main_action(_page(public, token, f"{cafe}x2"))

    assert "$ 8.000" in action.text()


# Escenarios 9 y 10: la selección se conserva; sin selección, «Ver pedido» no está disponible


def test_escenario_9_recargar_conserva_la_seleccion_y_ver_pedido_la_lleva(
    public: TestClient, token: str, ref: ReferenceCatalog
) -> None:
    mediana, cafe = _key(ref.torta_id, ref.mediana_id), _key(ref.cafe_id)
    selected = (f"{mediana}x2", f"{cafe}x1")

    first, again = _page(public, token, *selected), _page(public, token, *selected)

    for page in (first, again):
        assert "Quitar Café" in page.by_id(f"p-{ref.cafe_id}").button_names()
    action = _main_action(again)
    assert action.tag == "a"
    parts = urlsplit(action.attrs["href"] or "")
    assert parts.path == f"/pedir/{token}/pedido"
    assert parse_qs(parts.query)["s"] == list(selected)


def test_escenario_10_sin_seleccion_ver_pedido_esta_deshabilitado(
    public: TestClient, token: str
) -> None:
    action = _main_action(_page(public, token))

    assert action.tag == "button"
    assert "disabled" in action.attrs
    assert "Ver pedido" in action.text()
    assert "href" not in action.attrs


# FR-008: hasta 30 ítems distintos; el cliente sabe por qué no puede agregar otro


@pytest.fixture
def thirty_one(page_app: FastAPI) -> list[int]:
    with Session(page_app.state.engine) as session:
        return [
            catalog.create_product(
                session, ProductInput(name=f"Producto {n:02d}", price=1000), business_id=1
            ).id
            or 0
            for n in range(1, 32)
        ]


def test_fr008_con_30_items_agregar_otro_no_esta_disponible_y_se_explica(
    public: TestClient, page_app: FastAPI, thirty_one: list[int]
) -> None:
    token = _issue(page_app)
    selected = [f"{product_id}x1" for product_id in thirty_one[:30]]

    page = _page(public, token, *selected)

    extra = page.by_id(f"p-{thirty_one[30]}").button("Agregar Producto 31")
    assert "disabled" in extra.attrs
    assert "name" not in extra.attrs  # sin acción: no envía ninguna operación
    (alert,) = page.all(lambda n: n.attrs.get("role") == "alert")
    assert LIMIT_TEXT in alert.text()
    # Lo ya elegido se puede seguir cambiando.
    assert "disabled" not in page.button("Agregar otro de Producto 01").attrs


def test_fr008_con_menos_de_30_items_no_hay_aviso(
    public: TestClient, page_app: FastAPI, thirty_one: list[int]
) -> None:
    token = _issue(page_app)

    page = _page(public, token, *[f"{product_id}x1" for product_id in thirty_one[:29]])

    assert page.all(lambda n: n.attrs.get("role") == "alert") == []
    assert "disabled" not in page.button("Agregar Producto 31").attrs


def test_fr008_agregar_un_item_31_no_cambia_la_seleccion(
    public: TestClient, page_app: FastAPI, thirty_one: list[int]
) -> None:
    token = _issue(page_app)
    selected = [f"{product_id}x1" for product_id in thirty_one[:30]]

    response = _tap(public, token, f"mas:{thirty_one[30]}", *selected)

    selection, _ = _canonical(response.headers["location"], token)
    assert selection == selected


# FR-021: el enlace de un negocio nunca muestra ni cotiza productos de otro


def test_fr021_el_enlace_del_negocio_2_solo_muestra_y_suma_lo_suyo(
    public: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    with Session(page_app.state.engine) as session:
        other = add_business(session, "Panadería del barrio")
        pan = catalog.create_product(
            session, ProductInput(name="Pandebono", price=2200), business_id=other
        )
    token = _issue(page_app, business_id=other)
    cafe = _key(ref.cafe_id)

    page = _page(public, token, f"{cafe}x3", "basura", f"{pan.id}x2")

    text = page.text()
    assert "Pandebono" in text
    assert "Café" not in text
    assert "Torta de chocolate" not in text
    action = _main_action(page)
    assert "Ver pedido (2)" in action.text()  # el café del negocio 1 no cuenta
    assert "$ 4.400" in action.text()
    response = _tap(public, token, f"mas:{cafe}", f"{pan.id}x2")
    selection, _ = _canonical(response.headers["location"], token)
    assert selection == [f"{pan.id}x2"]


# HTMX (research R4): con HX-Request, la tarjeta y la barra; sin HTMX, la página con el ancla


def test_htmx_un_toque_responde_la_tarjeta_y_la_barra_y_empuja_la_direccion(
    public: TestClient, token: str, ref: ReferenceCatalog
) -> None:
    cafe = _key(ref.cafe_id)

    response = public.get(
        f"/pedir/{token}",
        params={"op": f"mas:{cafe}"},
        headers={"HX-Request": "true"},
        follow_redirects=False,
    )

    assert response.status_code == 200
    selection, anchor = _canonical(response.headers["hx-push-url"], token)
    assert (selection, anchor) == ([f"{cafe}x1"], "")
    fragment = _dom(response.text)
    assert "<html" not in response.text.lower()
    assert "Quitar Café" in fragment.by_id(f"p-{ref.cafe_id}").button_names()
    assert fragment.all(lambda n: n.attrs.get("id") == f"p-{ref.torta_id}") == []
    bar = fragment.by_id("barra")
    assert bar.attrs.get("hx-swap-oob") == "true"
    assert "Ver pedido (1)" in _main_action(fragment).text()
    # La barra trae la selección nueva para el siguiente toque.
    form = fragment.by_id("seleccion")
    hidden = [n.attrs.get("value") for n in form.all(lambda n: n.attrs.get("name") == "s")]
    assert hidden == [f"{cafe}x1"]


def test_htmx_cada_boton_lleva_su_peticion_y_sin_htmx_el_ancla(
    public: TestClient, token: str, ref: ReferenceCatalog
) -> None:
    cafe = _key(ref.cafe_id)
    page = _page(public, token, f"{cafe}x2")

    form = page.by_id("seleccion")
    assert form.tag == "form"
    assert (form.attrs.get("method") or "get").lower() == "get"
    assert form.attrs.get("action") == f"/pedir/{token}"
    hidden = [n.attrs.get("value") for n in form.all(lambda n: n.attrs.get("name") == "s")]
    assert hidden == [f"{cafe}x2"]
    for card_id, button_name in [
        (ref.cafe_id, "Agregar otro de Café"),
        (ref.cafe_id, "Quitar uno de Café"),
        (ref.cafe_id, "Quitar Café"),
        (ref.torta_id, "Agregar Torta de chocolate — Tamaño: Grande"),
    ]:
        button = page.by_id(f"p-{card_id}").button(button_name)
        assert button.attrs.get("form") == "seleccion"
        assert button.attrs.get("name") == "op"
        assert (button.attrs.get("value") or "").split(":", 1)[0] in {"mas", "menos", "quitar"}
        assert button.attrs.get("formaction") == f"/pedir/{token}#p-{card_id}"
        assert button.attrs.get("hx-get") == f"/pedir/{token}"
        assert button.attrs.get("hx-include") == "#seleccion"
        assert button.attrs.get("hx-target") == f"#p-{card_id}"
        assert button.attrs.get("hx-swap") == "outerHTML"
        assert button.attrs.get("hx-push-url") == "true"


def test_htmx_se_carga_desde_el_cdn_con_integridad(public: TestClient, token: str) -> None:
    page = _page(public, token)

    (script,) = page.all(lambda n: n.tag == "script" and "htmx" in (n.attrs.get("src") or ""))
    assert (script.attrs.get("src") or "").startswith("https://")
    assert (script.attrs.get("integrity") or "").startswith("sha384-")
    assert script.attrs.get("crossorigin") == "anonymous"
    assert page.all(lambda n: n.tag == "script" and not n.attrs.get("src")) == []  # sin JS propio


# ---------------------------------------------------------------------------------------------
# Ciclo A7b: resumen y pedido (escenarios 5 a 8, FR-011, FR-012, FR-024, casos límite)
#
# Decisiones del autor del 2026-12-24: «Pedir cotización» es un POST; el envío del resumen al
# chat y el aviso al dueño ocurren después del commit, en BackgroundTasks, como el webhook; si el
# envío falla, la cotización ya está guardada y el log lleva solo el tipo de error. Después del
# POST, 303 a /pedir/{token}/listo/{order_key} (post-redirect-get): recargar no repite nada. El
# resumen de /listo y el del chat salen de la misma función, con el total de quote_total (SC-004).

USERNAME = "ana_cliente"
# research R5: secrets.token_urlsafe(16), 22 caracteres URL-safe.
ORDER_KEY_FORMAT = re.compile(r"[A-Za-z0-9_-]{22}")
FAKE_ORDER_KEY = "k" * 22
CHANNEL_UNAVAILABLE_TEXT = "Este canal todavía no está disponible. Vuelve al chat y escríbenos."
DELIVERY_FIELDS = {"delivery_mode", "delivery_address", "delivery_date"}


@pytest.fixture
def recorder(page_app: FastAPI) -> RecordingSender:
    sender = page_app.state.channel_senders["telegram"]
    assert isinstance(sender, RecordingSender)
    return sender


@pytest.fixture
def order_token(page_app: FastAPI, ref: ReferenceCatalog) -> str:
    return _issue(page_app, username=USERNAME)


def _summary(client: TestClient, token: str, *selected: str) -> Response:
    return client.get(
        f"/pedir/{token}/pedido", params={"s": list(selected)}, follow_redirects=False
    )


def _order_form(page: Node) -> Node:
    def is_post(node: Node) -> bool:
        return node.tag == "form" and (node.attrs.get("method") or "").lower() == "post"

    (form,) = page.all(is_post)
    return form


def _fields(form: Node) -> dict[str, list[str]]:
    """Lo que enviaría el formulario tal como está: los campos con valor, sin elegir entrega."""
    fields: dict[str, list[str]] = {}
    for node in form.all(lambda n: n.tag == "input" and n.attrs.get("name") is not None):
        if node.attrs.get("type") in {"radio", "checkbox"}:
            continue
        name = node.attrs["name"] or ""
        fields.setdefault(name, []).append(node.attrs.get("value") or "")
    return fields


def _form_for(client: TestClient, token: str, *selected: str) -> dict[str, list[str]]:
    response = _summary(client, token, *selected)
    assert response.status_code == 200
    return _fields(_order_form(_dom(response.text)))


def _place(client: TestClient, token: str, form: dict[str, list[str]]) -> Response:
    return client.post(f"/pedir/{token}/pedido", data=form, follow_redirects=False)


def _quotes(application: FastAPI) -> list[Quote]:
    with Session(application.state.engine) as session:
        quotes = list(session.exec(select(Quote).order_by(col(Quote.id))).all())
        for quote in quotes:
            _ = quote.lines  # cargadas antes de cerrar la sesión
        return quotes


def _link_count(application: FastAPI) -> int:
    with Session(application.state.engine) as session:
        (link,) = session.exec(select(CatalogLink)).all()
        return link.quote_count


def _to_customer(recorder: RecordingSender) -> list[SentToChannel]:
    return [m for m in recorder.sent if m.chat_ref == CUSTOMER_CHAT]


def _to_owner(recorder: RecordingSender) -> list[SentToChannel]:
    return [m for m in recorder.sent if m.chat_ref == str(OWNER_CHAT)]


def _flat(text: str) -> str:
    return " ".join(text.split())


# Escenario 5 y FR-024: el resumen, la entrega opcional y «Pedir cotización»


def test_escenario_5_el_resumen_trae_lineas_total_entrega_opcional_y_pedir(
    public: TestClient, order_token: str, ref: ReferenceCatalog
) -> None:
    mediana, cafe = _key(ref.torta_id, ref.mediana_id), _key(ref.cafe_id)

    response = _summary(public, order_token, f"{mediana}x2", f"{cafe}x1")

    assert response.status_code == 200
    page = _dom(response.text)
    text = page.text()
    assert "Torta de chocolate — Tamaño: Mediana" in text
    assert "$ 90.000" in text  # 2 x 45.000
    assert "$ 93.500" in text  # el total del catálogo vigente
    form = _order_form(page)
    assert form.attrs.get("action") == f"/pedir/{order_token}/pedido"
    fields = _fields(form)
    assert fields["s"] == [f"{mediana}x2", f"{cafe}x1"]
    assert fields["seen_total"] == ["93500"]
    (order_key,) = fields["order_key"]
    # research R5: token_urlsafe(16), que cabe en quote.order_key VARCHAR(32). Corrige el rojo de
    # A7b, que exigía 43 caracteres: en PostgreSQL esa llave no se podía guardar.
    assert ORDER_KEY_FORMAT.fullmatch(order_key)
    assert len(order_key) <= ORDER_KEY_MAX_LENGTH
    # FR-002 y FR-024: ningún dato del cliente; la entrega es lo único que se puede escribir.
    names = {n.attrs.get("name") for n in form.all(lambda n: n.tag in {"input", "select"})}
    assert names <= {"s", "seen_total", "order_key"} | DELIVERY_FIELDS
    modes = {
        n.attrs.get("value")
        for n in form.all(lambda n: n.attrs.get("name") == "delivery_mode")
        if n.attrs.get("type") == "radio"
    }
    assert modes == {"domicilio", "recoger"}
    # La dirección y el día están dentro del bloque que aparece al elegir cómo recibirlo.
    block = page.by_id("entrega-datos")
    inside = {n.attrs.get("name") for n in block.all(lambda n: n.tag == "input")}
    assert inside == {"delivery_address", "delivery_date"}
    # Sin JavaScript: el bloque se muestra con CSS `:has()` al elegir una modalidad (research R4).
    assert ":has(" in response.text
    assert "#entrega-datos" in response.text
    # FR-023: un único botón principal, abajo, que dice lo que hace.
    action = _main_action(page)
    assert action.tag == "button"
    assert action.attrs.get("type") == "submit"
    assert action.attrs.get("form") == form.attrs.get("id")
    assert action.text() == "Pedir cotización"


def test_cada_resumen_mostrado_tiene_su_propio_order_key(
    public: TestClient, order_token: str, ref: ReferenceCatalog
) -> None:
    cafe = _key(ref.cafe_id)

    first = _form_for(public, order_token, f"{cafe}x1")["order_key"]
    second = _form_for(public, order_token, f"{cafe}x1")["order_key"]

    assert first != second


# Escenarios 9 y 10: «Seguir eligiendo» conserva la selección; sin selección no hay resumen


def test_escenario_9_seguir_eligiendo_vuelve_al_catalogo_con_la_seleccion(
    public: TestClient, order_token: str, ref: ReferenceCatalog
) -> None:
    mediana, cafe = _key(ref.torta_id, ref.mediana_id), _key(ref.cafe_id)

    page = _dom(_summary(public, order_token, f"{mediana}x2", f"{cafe}x1").text)

    (back,) = page.all(lambda n: n.tag == "a" and n.text() == "Seguir eligiendo")
    selection, _ = _canonical(back.attrs.get("href") or "", order_token)
    assert selection == [f"{mediana}x2", f"{cafe}x1"]


def test_escenario_10_el_resumen_sin_seleccion_vuelve_al_catalogo(
    public: TestClient, order_token: str
) -> None:
    response = _summary(public, order_token)

    assert response.status_code == 303
    assert _canonical(response.headers["location"], order_token) == ([], "")


# Escenarios 6 y 7, FR-002 y SC-002: pedir guarda sin otra confirmación y lo cuenta en el chat


def test_escenarios_6_y_7_pedir_guarda_redirige_y_envia_el_resumen_y_el_aviso(
    public: TestClient,
    page_app: FastAPI,
    order_token: str,
    ref: ReferenceCatalog,
    recorder: RecordingSender,
) -> None:
    mediana, cafe = _key(ref.torta_id, ref.mediana_id), _key(ref.cafe_id)
    form = _form_for(public, order_token, f"{mediana}x2", f"{cafe}x1")

    response = _place(public, order_token, form)

    assert response.status_code == 303
    (order_key,) = form["order_key"]
    assert response.headers["location"] == f"/pedir/{order_token}/listo/{order_key}"
    (quote,) = _quotes(page_app)
    assert (quote.origin, quote.ai_outcome) == (QuoteOrigin.CATALOGO, AiOutcome.NOT_USED)
    assert quote.order_key == order_key
    assert [(line.label, line.quantity, line.unit_price) for line in quote.lines] == [
        ("Torta de chocolate — Tamaño: Mediana", 2, 45000),
        ("Café", 1, 3500),
    ]
    assert {line.status for line in quote.lines} == {LineStatus.LISTA}  # SC-002
    assert quote.delivery_mode is None  # FR-024: sin datos de entrega también se pide
    assert _link_count(page_app) == 1
    (summary,) = _to_customer(recorder)
    assert summary == SentToChannel(CUSTOMER_CHAT, catalog_summary_text(quote))
    (notice,) = _to_owner(recorder)
    expected = owner_notice(
        quote, "http://testserver", customer_username=USERNAME, channel_label="Telegram"
    )
    assert notice == SentToChannel(str(OWNER_CHAT), expected or "")
    assert "la IA no pudo" not in notice.text


def test_pedir_con_entrega_la_guarda(
    public: TestClient, page_app: FastAPI, order_token: str, ref: ReferenceCatalog
) -> None:
    form = _form_for(public, order_token, f"{_key(ref.cafe_id)}x1")
    form |= {
        "delivery_mode": ["domicilio"],
        "delivery_address": ["Calle 10 # 5-20"],
        "delivery_date": ["2026-12-26"],
    }

    response = _place(public, order_token, form)

    assert response.status_code == 303
    (quote,) = _quotes(page_app)
    assert quote.delivery_mode == "domicilio"
    assert quote.delivery_address == "Calle 10 # 5-20"
    assert quote.delivery_date == datetime.date(2026, 12, 26)


def test_la_confirmacion_muestra_el_mismo_resumen_que_llego_al_chat(
    public: TestClient,
    page_app: FastAPI,
    order_token: str,
    ref: ReferenceCatalog,
    recorder: RecordingSender,
) -> None:
    mediana, cafe = _key(ref.torta_id, ref.mediana_id), _key(ref.cafe_id)
    response = _place(
        public, order_token, _form_for(public, order_token, f"{mediana}x2", f"{cafe}x1")
    )

    done = public.get(response.headers["location"], follow_redirects=False)

    assert done.status_code == 200
    (quote,) = _quotes(page_app)
    (summary,) = _to_customer(recorder)
    assert _flat(summary.text) in _dom(done.text).text()  # la misma función para los dos
    assert f"Total: {pesos(quote_total(quote))}" in summary.text  # SC-004
    assert pesos(quote_total(quote)) == "$ 93.500"


def test_recargar_la_confirmacion_no_repite_el_pedido_ni_el_envio(
    public: TestClient,
    page_app: FastAPI,
    order_token: str,
    ref: ReferenceCatalog,
    recorder: RecordingSender,
) -> None:
    response = _place(public, order_token, _form_for(public, order_token, f"{_key(ref.cafe_id)}x1"))

    for _ in range(3):
        assert public.get(response.headers["location"]).status_code == 200

    assert len(_quotes(page_app)) == 1
    assert len(_to_customer(recorder)) == 1
    assert len(_to_owner(recorder)) == 1
    assert _link_count(page_app) == 1


class _ResponseOrder:
    """ASGI: anota cuándo terminó de enviarse cada respuesta, para ordenarla con los envíos."""

    def __init__(self, app: FastAPI, events: list[str]) -> None:
        self.app, self.events = app, events

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        async def tracking(message: Any) -> None:
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body"):
                self.events.append(f"respuesta {scope['method']} {scope['path']}")

        await self.app(scope, receive, tracking if scope["type"] == "http" else send)


class _OrderedSender(RecordingSender):
    """Anota cada envío y cuántas cotizaciones había ya confirmadas en la base en ese momento."""

    def __init__(self, application: FastAPI, events: list[str]) -> None:
        super().__init__()
        self.application, self.events = application, events

    async def send_text(self, chat_ref: str, text: str) -> None:
        self.events.append(f"envío {chat_ref} con {len(_quotes(self.application))} guardada(s)")
        await super().send_text(chat_ref, text)


def test_el_resumen_y_el_aviso_salen_despues_del_commit_y_de_la_respuesta(
    page_app: FastAPI, order_token: str, ref: ReferenceCatalog
) -> None:
    """Decisión del autor del 2026-12-24: la página no espera al canal.

    Sensibilidad verificada por mutación el 2026-12-24: enviando antes de responder
    (`anyio.from_thread.run(_deliver, …)` en lugar de `background.add_task(_deliver, …)` en
    `place_order`), falla con `AssertionError: assert ['envío 555 c...f5oiE/pedido'] ==
    ['respuesta P... guardada(s)']`, mientras la prueba de los escenarios 6 y 7 sigue pasando.
    """
    events: list[str] = []
    page_app.state.channel_senders = {"telegram": _OrderedSender(page_app, events)}
    with TestClient(_ResponseOrder(page_app, events)) as client, time_machine.travel(NOW):
        form = _form_for(client, order_token, f"{_key(ref.cafe_id)}x1")
        events.clear()

        response = _place(client, order_token, form)

    assert response.status_code == 303
    assert events == [
        f"respuesta POST /pedir/{order_token}/pedido",
        f"envío {CUSTOMER_CHAT} con 1 guardada(s)",
        f"envío {OWNER_CHAT} con 1 guardada(s)",
    ]


# Escenario 8: el dueño ve que llegó por el catálogo y no el aviso de la IA


def test_escenario_8_el_detalle_dice_que_llego_por_el_catalogo_sin_aviso_de_la_ia(
    page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    with Session(page_app.state.engine) as session:
        token = issue_link(
            session,
            business_id=1,
            channel=Channel.TELEGRAM,
            chat_ref=CUSTOMER_CHAT,
            customer_username=None,
            now=NOW,
        )
        link = resolve_link(session, token, now=NOW)
        assert link is not None
        result = place_catalog_order(
            session,
            link,
            parse_selection([f"{ref.cafe_id}x1"]),
            business_id=1,
            seen_total=3500,
            order_key=FAKE_ORDER_KEY,
            delivery=DeliveryInput(),
            now=NOW,
        )
        assert isinstance(result, CatalogQuoteSaved)
        number = result.quote.number

    with TestClient(page_app) as owner:
        log_in(owner)
        response = owner.get(f"/cotizaciones/{number}")

    assert response.status_code == 200
    assert "Llegó por el catálogo" in _dom(response.text).text()
    assert "La IA" not in response.text


# Casos límite: precio que cambia, producto que deja de estar, doble envío, sexto pedido


def test_si_el_precio_cambio_responde_409_con_el_total_nuevo_y_no_guarda(
    public: TestClient,
    page_app: FastAPI,
    order_token: str,
    ref: ReferenceCatalog,
    recorder: RecordingSender,
) -> None:
    form = _form_for(public, order_token, f"{_key(ref.cafe_id)}x2")  # vio $ 7.000
    with Session(page_app.state.engine) as session:
        product = session.get(Product, ref.cafe_id)
        assert product is not None
        product.price = 4000
        session.add(product)
        session.commit()

    response = _place(public, order_token, form)

    assert response.status_code == 409
    page = _dom(response.text)
    (alert,) = page.all(lambda n: n.attrs.get("role") == "alert")
    assert "$ 8.000" in alert.text()
    assert "Pedir cotización" in alert.text()  # dice qué hacer (FR-025)
    assert _quotes(page_app) == []
    assert recorder.sent == []
    again = _fields(_order_form(page))
    assert again["seen_total"] == ["8000"]
    # Al confirmar el total nuevo, se guarda.
    assert _place(public, order_token, again).status_code == 303
    (quote,) = _quotes(page_app)
    assert quote_total(quote) == 8000


def test_un_producto_que_ya_no_esta_se_nombra_se_quita_y_el_resto_se_conserva(
    public: TestClient, page_app: FastAPI, order_token: str, ref: ReferenceCatalog
) -> None:
    mediana, cafe = _key(ref.torta_id, ref.mediana_id), _key(ref.cafe_id)
    form = _form_for(public, order_token, f"{mediana}x1", f"{cafe}x2")
    with Session(page_app.state.engine) as session:
        product = session.get(Product, ref.cafe_id)
        assert product is not None
        product.is_active = False
        session.add(product)
        session.commit()

    response = _place(public, order_token, form)

    assert response.status_code == 422
    page = _dom(response.text)
    (alert,) = page.all(lambda n: n.attrs.get("role") == "alert")
    assert "Café" in alert.text()
    assert _quotes(page_app) == []
    again = _fields(_order_form(page))
    assert again["s"] == [f"{mediana}x1"]
    assert again["seen_total"] == ["45000"]
    assert _place(public, order_token, again).status_code == 303


def test_pedir_sin_seleccion_responde_422_y_no_guarda(
    public: TestClient, page_app: FastAPI, order_token: str
) -> None:
    response = _place(public, order_token, {"seen_total": ["0"], "order_key": [FAKE_ORDER_KEY]})

    assert response.status_code == 422
    assert page_has_alert(response)
    assert _quotes(page_app) == []


def page_has_alert(response: Response) -> bool:
    return bool(_dom(response.text).all(lambda n: n.attrs.get("role") == "alert"))


def test_el_doble_envio_del_mismo_formulario_guarda_una_sola_cotizacion(
    public: TestClient,
    page_app: FastAPI,
    order_token: str,
    ref: ReferenceCatalog,
    recorder: RecordingSender,
) -> None:
    form = _form_for(public, order_token, f"{_key(ref.cafe_id)}x1")

    first, second = _place(public, order_token, form), _place(public, order_token, form)

    assert (first.status_code, second.status_code) == (303, 303)
    assert first.headers["location"] == second.headers["location"]
    assert len(_quotes(page_app)) == 1
    assert len(_to_customer(recorder)) == 1
    assert _link_count(page_app) == 1


def test_el_sexto_pedido_con_el_mismo_enlace_responde_429_y_dice_que_hacer(
    public: TestClient, page_app: FastAPI, order_token: str, ref: ReferenceCatalog
) -> None:
    cafe = _key(ref.cafe_id)
    for _ in range(5):
        assert (
            _place(public, order_token, _form_for(public, order_token, f"{cafe}x1")).status_code
            == 303
        )

    response = _place(public, order_token, _form_for(public, order_token, f"{cafe}x1"))

    assert response.status_code == 429
    (alert,) = _dom(response.text).all(lambda n: n.attrs.get("role") == "alert")
    assert "Vuelve al chat" in alert.text()
    assert len(_quotes(page_app)) == 5


# Caso límite: falla el envío al chat


class _FailingCustomerSender(RecordingSender):
    """El chat del cliente no recibe (Telegram caído); el del dueño sí."""

    async def send_text(self, chat_ref: str, text: str) -> None:
        if chat_ref == CUSTOMER_CHAT:
            raise httpx2.ConnectError("sin conexión")
        await super().send_text(chat_ref, text)


def test_si_falla_el_envio_al_chat_la_cotizacion_queda_y_el_log_lleva_solo_el_tipo(
    public: TestClient,
    page_app: FastAPI,
    order_token: str,
    ref: ReferenceCatalog,
    app_log: pytest.LogCaptureFixture,
) -> None:
    app_log.set_level(logging.DEBUG)
    sender = _FailingCustomerSender()
    page_app.state.channel_senders = {"telegram": sender}
    form = _form_for(public, order_token, f"{_key(ref.cafe_id)}x1")

    response = _place(public, order_token, form)

    assert response.status_code == 303
    (quote,) = _quotes(page_app)
    done = public.get(response.headers["location"])
    assert done.status_code == 200
    assert _flat(catalog_summary_text(quote)) in _dom(done.text).text()
    assert len(_to_owner(sender)) == 1  # el dueño recibe su aviso igual
    (record,) = [r for r in app_log.records if r.levelno >= logging.WARNING]
    assert "ConnectError" in record.getMessage()
    assert record.exc_info is None
    for secret in (order_token, CUSTOMER_CHAT, USERNAME, "Café", "sin conexión"):
        assert secret not in app_log.text


# (v) La confirmación: solo con un order_key de este enlace y mientras el enlace viva


def test_la_confirmacion_responde_404_con_un_order_key_ajeno_o_inventado_y_al_vencer(
    public: TestClient, page_app: FastAPI, order_token: str, ref: ReferenceCatalog
) -> None:
    cafe = _key(ref.cafe_id)
    other_token = _issue(page_app)
    own = _place(public, order_token, _form_for(public, order_token, f"{cafe}x1"))
    other = _place(public, other_token, _form_for(public, other_token, f"{cafe}x1"))
    other_key = other.headers["location"].rsplit("/", 1)[1]

    for url in (
        f"/pedir/{order_token}/listo/{other_key}",
        f"/pedir/{order_token}/listo/{'z' * 43}",
    ):
        response = public.get(url)
        assert response.status_code == 404
        assert INVALID_LINK_TEXT in _dom(response.text).text()
    assert public.get(own.headers["location"]).status_code == 200
    with time_machine.travel(NOW + LINK_LIFETIME, tick=False):
        expired = public.get(own.headers["location"])
    assert expired.status_code == 404
    assert INVALID_LINK_TEXT in _dom(expired.text).text()


# (x) Un canal sin sender registrado: 503 en todas las rutas, sin guardar nada


def test_un_enlace_de_un_canal_sin_sender_responde_503_en_todas_las_rutas(
    public: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    token = _issue(page_app, channel=Channel.WHATSAPP)  # en la app solo está "telegram"
    cafe = _key(ref.cafe_id)
    form = {"s": [f"{cafe}x1"], "seen_total": ["3500"], "order_key": [FAKE_ORDER_KEY]}

    responses = [
        public.get(f"/pedir/{token}", params={"s": [f"{cafe}x1"]}, follow_redirects=False),
        public.get(f"/pedir/{token}", params={"op": f"mas:{cafe}"}, follow_redirects=False),
        _summary(public, token, f"{cafe}x1"),
        _place(public, token, form),
        public.get(f"/pedir/{token}/listo/{FAKE_ORDER_KEY}", follow_redirects=False),
    ]

    for response in responses:
        assert response.status_code == 503
        assert CHANNEL_UNAVAILABLE_TEXT in _dom(response.text).text()
    assert _quotes(page_app) == []


# Tras un 409 o un 422, un solo toque en «Pedir cotización» basta (decisión del autor, 2026-12-24)


def _change_price_of_cafe(application: FastAPI, ref: ReferenceCatalog) -> None:
    with Session(application.state.engine) as session:
        product = session.get(Product, ref.cafe_id)
        assert product is not None
        product.price = 4000
        session.add(product)
        session.commit()


def _deactivate_cafe(application: FastAPI, ref: ReferenceCatalog) -> None:
    with Session(application.state.engine) as session:
        product = session.get(Product, ref.cafe_id)
        assert product is not None
        product.is_active = False
        session.add(product)
        session.commit()


@pytest.mark.parametrize(
    ("case", "status", "expected_lines"),
    [
        pytest.param(
            "precio",
            409,
            [("Torta de chocolate — Tamaño: Mediana", 1, 45000), ("Café", 2, 4000)],
            id="precio_cambiado",
        ),
        pytest.param(
            "no_disponible",
            422,
            [("Torta de chocolate — Tamaño: Mediana", 1, 45000)],
            id="producto_no_disponible",
        ),
    ],
)
def test_tras_409_o_422_un_toque_en_pedir_guarda_con_los_precios_vigentes(  # noqa: PLR0913, PLR0917  (fixtures y casos)
    public: TestClient,
    page_app: FastAPI,
    order_token: str,
    ref: ReferenceCatalog,
    case: str,
    status: int,
    expected_lines: list[tuple[str, int, int]],
) -> None:
    mediana, cafe = _key(ref.torta_id, ref.mediana_id), _key(ref.cafe_id)
    form = _form_for(public, order_token, f"{mediana}x1", f"{cafe}x2")
    {"precio": _change_price_of_cafe, "no_disponible": _deactivate_cafe}[case](page_app, ref)

    response = _place(public, order_token, form)

    assert response.status_code == status
    page = _dom(response.text)
    action = _main_action(page)
    assert action.text() == "Pedir cotización"  # el resumen, listo para confirmar
    again = _fields(_order_form(page))
    expected_total = sum(quantity * price for _, quantity, price in expected_lines)
    assert again["seen_total"] == [str(expected_total)]
    assert again["order_key"] != form["order_key"]
    (new_key,) = again["order_key"]
    assert ORDER_KEY_FORMAT.fullmatch(new_key)

    placed = _place(public, order_token, again)  # un solo toque

    assert placed.status_code == 303
    assert placed.headers["location"] == f"/pedir/{order_token}/listo/{new_key}"
    (quote,) = _quotes(page_app)
    assert [(line.label, line.quantity, line.unit_price) for line in quote.lines] == expected_lines
    assert quote_total(quote) == expected_total


# FR-024: una fecha de entrega pasada queda por confirmar, como la regla de la IA


# 22:00 del 24 en Colombia y ya 25 en UTC: «hoy» es el día de Colombia.
COLOMBIA_NIGHT = datetime.datetime(2026, 12, 25, 3, 0, tzinfo=datetime.UTC)


@pytest.mark.parametrize(
    ("date", "needs_review"),
    [
        pytest.param("2026-12-23", True, id="ayer"),
        pytest.param("2026-12-24", False, id="hoy_en_colombia"),
        pytest.param("2026-12-25", False, id="maniana"),
    ],
)
def test_una_fecha_de_entrega_anterior_a_hoy_en_colombia_queda_por_confirmar(  # noqa: PLR0913, PLR0917  (fixtures y casos)
    public: TestClient,
    page_app: FastAPI,
    order_token: str,
    ref: ReferenceCatalog,
    date: str,
    needs_review: bool,
) -> None:
    """`ayer` tuvo rojo natural; `hoy_en_colombia` y `maniana` pasan con la marca en `False` por
    defecto. Sensibilidad verificada por mutación el 2026-12-24 en `_is_past`:

    - con la fecha de UTC (`now.astimezone(datetime.UTC).date()`), `hoy_en_colombia` falla con
      `AssertionError: assert True is False`;
    - marcando toda fecha (`return date is not None`), `maniana` falla con el mismo error.
    """
    with time_machine.travel(COLOMBIA_NIGHT, tick=False):
        form = _form_for(public, order_token, f"{_key(ref.cafe_id)}x1")
        form |= {"delivery_mode": ["recoger"], "delivery_date": [date]}

        response = _place(public, order_token, form)

    assert response.status_code == 303
    (quote,) = _quotes(page_app)
    assert quote.delivery_date == datetime.date.fromisoformat(date)
    assert quote.delivery_date_needs_review is needs_review


# Regresiones de A7b: pasan con el código del verde; su sensibilidad se verifica por mutación.


@pytest.mark.parametrize("case", ["vencido", "inventado", "mal_formado"])
def test_el_resumen_y_pedir_con_un_enlace_que_no_sirve_responden_el_mismo_404(
    public: TestClient, page_app: FastAPI, order_token: str, ref: ReferenceCatalog, case: str
) -> None:
    """Regresión: pasa con el código del verde de A7b.

    Sensibilidad verificada por mutación el 2026-12-24: sin `if link is None: return
    _invalid(request)` en `order_summary`, y por separado en `place_order`, falla con
    `AttributeError: 'NoneType' object has no attribute 'channel'`.
    """
    cafe = _key(ref.cafe_id)
    token = {"vencido": order_token, "inventado": "A" * 43, "mal_formado": "x"}[case]
    form = {"s": [f"{cafe}x1"], "seen_total": ["3500"], "order_key": [FAKE_ORDER_KEY]}

    with time_machine.travel(NOW + LINK_LIFETIME, tick=False):
        responses = [_summary(public, token, f"{cafe}x1"), _place(public, token, form)]

    for response in responses:
        assert response.status_code == 404
        assert INVALID_LINK_TEXT in _dom(response.text).text()
    assert _quotes(page_app) == []


def test_sin_chat_del_duenio_el_cliente_recibe_su_resumen_y_no_se_avisa_a_nadie_mas(  # noqa: PLR0913, PLR0917  (fixtures)
    public: TestClient,
    page_app: FastAPI,
    order_token: str,
    ref: ReferenceCatalog,
    recorder: RecordingSender,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regresión: pasa con el código del verde de A7b.

    Sensibilidad verificada por mutación el 2026-12-24: con `if notice is not None:` en `_deliver`
    (sin comprobar el chat del dueño), falla con `AssertionError: assert ['555', 'None'] ==
    ['555']`.
    """
    settings = page_app.state.settings.model_copy(update={"owner_telegram_chat_id": None})
    monkeypatch.setattr(page_app.state, "settings", settings)
    form = _form_for(public, order_token, f"{_key(ref.cafe_id)}x1")

    assert _place(public, order_token, form).status_code == 303

    assert [m.chat_ref for m in recorder.sent] == [CUSTOMER_CHAT]


# ---------------------------------------------------------------------------------------------
# Ciclo A7c: el recorrido de punta a punta (SC-003, SC-004, SC-005, FR-002), el enlace reenviado,
# los logs y las entradas malformadas (FR-025)


def _journey(client: TestClient, token: str, *keys: str) -> Response:
    """El recorrido del cliente, siguiendo lo que muestra cada página: «Agregar» en cada ítem,
    «Ver pedido» y «Pedir cotización». Devuelve la confirmación."""
    selection: list[str] = []
    for key in keys:
        tapped = _tap(client, token, f"mas:{key}", *selection)
        assert tapped.status_code == 303
        selection, _ = _canonical(tapped.headers["location"], token)
    href = _main_action(_page(client, token, *selection)).attrs["href"] or ""
    summary = client.get(href, follow_redirects=False)
    assert summary.status_code == 200
    placed = _place(client, token, _fields(_order_form(_dom(summary.text))))
    assert placed.status_code == 303
    done = client.get(placed.headers["location"], follow_redirects=False)
    assert done.status_code == 200
    return done


def _two_items(ref: ReferenceCatalog) -> tuple[str, str]:
    return _key(ref.torta_id, ref.mediana_id), _key(ref.cafe_id)


def test_sc003_y_fr002_el_recorrido_completo_sin_ia_sin_sesion_y_sin_datos_de_contacto(
    public: TestClient,
    page_app: FastAPI,
    order_token: str,
    ref: ReferenceCatalog,
    recorder: RecordingSender,
) -> None:
    """Regresión (SC-003, FR-002): pasaba con el código de A7b. Sensibilidad verificada por
    mutación el 2026-12-24 en `place_order`:

    - exigiendo la IA (`if request.app.state.quote_extractor is None: raise RuntimeError`), falla
      con `RuntimeError: la IA hace falta`;
    - guardando algo en la sesión al mostrar el resumen (`request.session["visto"] = True`), falla
      con `AssertionError: assert <Cookies[<Coo...ver.local />]> == {}`.
    """
    page_app.state.quote_extractor = None
    page_app.dependency_overrides[get_quote_extractor] = lambda: None  # la IA desactivada

    done = _journey(public, order_token, *_two_items(ref))

    assert "Tu cotización" in _dom(done.text).text()
    (quote,) = _quotes(page_app)
    assert quote.ai_outcome == AiOutcome.NOT_USED
    assert len(_to_customer(recorder)) == 1
    assert len(_to_owner(recorder)) == 1
    assert public.cookies == {}  # sin sesión ni registro: ninguna cookie en todo el recorrido


def test_sc004_el_total_que_recibe_el_cliente_es_el_que_ve_el_duenio(
    public: TestClient,
    page_app: FastAPI,
    order_token: str,
    ref: ReferenceCatalog,
    recorder: RecordingSender,
) -> None:
    """Regresión (SC-004): pasaba con el código de A7b. Sensibilidad verificada por mutación el
    2026-12-24: con el total del resumen menos el precio de la última línea en
    `catalog_summary_text`, falla con `AssertionError: assert 'Total: $ 48.500' in 'Tu
    cotización…Total: $ 4…'`.
    """
    _journey(public, order_token, *_two_items(ref))
    (quote,) = _quotes(page_app)
    total = pesos(quote_total(quote))

    with TestClient(page_app) as owner:
        log_in(owner)
        detail = owner.get(f"/cotizaciones/{quote.number}")

    (summary,) = _to_customer(recorder)
    assert f"Total: {total}" in summary.text
    assert total in _dom(detail.text).text()
    assert total == "$ 48.500"  # 45.000 + 3.500


def test_sc005_el_recorrido_con_otro_canal_llega_a_ese_canal_y_no_a_telegram(
    public: TestClient, page_app: FastAPI, ref: ReferenceCatalog, recorder: RecordingSender
) -> None:
    """Regresión (SC-005, historia 4, escenario 1): el canal de prueba se inyecta desde tests/ con
    el nombre del canal real; la página y el servicio no cambian.

    Pasaba con el código de A7b. Sensibilidad verificada por mutación el 2026-12-24: enviando el
    resumen siempre por `senders["telegram"]` en `_deliver`, falla con `AssertionError: assert []
    == [SentToChanne...private=None)]`.
    """
    whatsapp = RecordingSender()
    page_app.state.channel_senders = {"telegram": recorder, "whatsapp": whatsapp}
    token = _issue(page_app, channel=Channel.WHATSAPP)

    _journey(public, token, *_two_items(ref))

    (quote,) = _quotes(page_app)
    assert whatsapp.sent == [SentToChannel(CUSTOMER_CHAT, catalog_summary_text(quote))]
    assert _to_customer(recorder) == []  # Telegram no recibe nada para el cliente
    (notice,) = _to_owner(recorder)  # el dueño, por su Telegram, como siempre
    assert f"Cotización n.º {quote.number} por WhatsApp" in notice.text
    assert "El cliente no tiene usuario de WhatsApp." in notice.text


FORWARDED_CHAT = "987654321"


def test_un_enlace_reenviado_no_muestra_el_chat_el_usuario_ni_cotizaciones(
    public: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    """Regresión (caso límite «el cliente reenvía su enlace»): quien lo abre ve solo el catálogo,
    y el resumen llega al chat original.

    Pasaba con el código de A7b. Sensibilidad verificada por mutación el 2026-12-24: con
    `alert=f"Hola @{link.customer_username}"` en el resumen, falla con `assert 'ana_cliente' not in
    '<!doctype h...dy>\n</html>'`.
    """
    original = RecordingSender()
    page_app.state.channel_senders = {"telegram": original}
    token = _issue(page_app, username=USERNAME, chat_ref=FORWARDED_CHAT)
    mediana, cafe = _two_items(ref)
    _journey(public, token, mediana)  # la cotización del dueño del enlace
    (first,) = _quotes(page_app)

    done = _journey(public, token, cafe)  # otra persona, con el mismo enlace

    pages = [
        _open(public, token).text,
        _summary(public, token, f"{cafe}x1").text,
        done.text,
    ]
    for html in pages:
        for private in (FORWARDED_CHAT, USERNAME, f"n.º {first.number}", first.order_key or "-"):
            assert private not in html
    assert "Tamaño: Mediana" not in _dom(done.text).text()  # no ve la cotización anterior
    assert [m.chat_ref for m in original.sent if m.chat_ref != str(OWNER_CHAT)] == [
        FORWARDED_CHAT,
        FORWARDED_CHAT,
    ]


def test_los_logs_del_recorrido_no_llevan_token_chat_usuario_ni_el_pedido(
    public: TestClient,
    page_app: FastAPI,
    ref: ReferenceCatalog,
    app_log: pytest.LogCaptureFixture,
) -> None:
    """Regresión (principio VI, research R12): pasaba con el código de A7b. Sensibilidad
    verificada por mutación el 2026-12-24: con `logger.info("Pedido de %s", link.chat_ref)` en
    `place_order`, falla con `AssertionError: assert '987654321' not in 'INFO pe...l=telegram'`.
    """
    app_log.set_level(logging.DEBUG)
    token = _issue(page_app, username=USERNAME, chat_ref=FORWARDED_CHAT)

    done = _journey(public, token, *_two_items(ref))

    assert done.status_code == 200
    assert app_log.records  # el recorrido sí registró algo: solo conteos y el canal
    (quote,) = _quotes(page_app)
    for secret in (
        token,
        FORWARDED_CHAT,
        USERNAME,
        "Torta de chocolate",
        "Café",
        quote.order_key or "-",
    ):
        assert secret not in app_log.text


# FR-025: una entrada malformada nunca da 500; responde 422 con qué hacer, sin guardar ni enviar


MALFORMED: dict[str, dict[str, list[str]] | None] = {
    "fecha_invalida": {"delivery_mode": ["recoger"], "delivery_date": ["CENTINELA-FECHA"]},
    "modalidad_desconocida": {"delivery_mode": ["CENTINELA-MODO"]},
    "direccion_larga": {
        "delivery_mode": ["domicilio"],
        "delivery_address": ["CENTINELA-" + "x" * 200],
    },
    "seen_total_no_numerico": {"seen_total": ["CENTINELA-TOTAL"]},
    "seen_total_negativo": {"seen_total": ["-3500"]},
    "order_key_ausente": None,  # se quita el campo
    "order_key_mal_formado": {"order_key": ["CENTINELA!llave"]},
    "s_solo_basura": {"s": ["CENTINELA-S"]},
    "s_con_basura": {"s": ["{cafe}x1", "CENTINELA-S"]},
}
WHAT_TO_DO = ("«Pedir cotización»", "«Seguir eligiendo»", "Vuelve al chat")


@pytest.mark.parametrize("case", list(MALFORMED))
def test_una_entrada_malformada_responde_422_con_que_hacer_sin_guardar_ni_enviar(  # noqa: PLR0913, PLR0917  (fixtures y casos)
    public: TestClient,
    page_app: FastAPI,
    order_token: str,
    ref: ReferenceCatalog,
    recorder: RecordingSender,
    app_log: pytest.LogCaptureFixture,
    case: str,
) -> None:
    """`s_solo_basura` pasaba antes del verde: la basura se ignoraba y la selección vacía ya daba
    422. Está protegido por dos capas. Verificado por mutación el 2026-12-24: saltando la basura
    en `is_well_formed` sigue pasando (queda el 422 de la selección vacía); saltándola y quitando
    además `EmptySelection` de `_refusal`, falla con `assert 409 == 422`.
    """
    app_log.set_level(logging.DEBUG)
    cafe = _key(ref.cafe_id)
    form = _form_for(public, order_token, f"{cafe}x1")
    change = MALFORMED[case]
    if change is None:
        del form["order_key"]
    else:
        form |= {name: [v.format(cafe=cafe) for v in values] for name, values in change.items()}

    response = _place(public, order_token, form)

    assert response.status_code == 422
    assert response.headers["content-type"].startswith("text/html")  # una página, no JSON
    (alert,) = _dom(response.text).all(lambda n: n.attrs.get("role") == "alert")
    assert any(instruction in alert.text() for instruction in WHAT_TO_DO)  # FR-025
    assert _quotes(page_app) == []
    assert recorder.sent == []
    sent = [v for values in (change or {}).values() for v in values if "CENTINELA" in v]
    for value in sent:
        assert value.format(cafe=cafe) not in app_log.text


def test_un_error_de_la_base_en_el_catalogo_no_deja_el_token_en_el_log(
    public: TestClient,
    order_token: str,
    ref: ReferenceCatalog,
    app_log: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Principio VI y research R12. Hallado en la prueba de PostgreSQL del recorrido: el manejador
    de errores de la base registraba `ruta=POST /pedir/<token>/pedido`."""
    form = _form_for(public, order_token, f"{_key(ref.cafe_id)}x1")

    def database_down(*_: object, **__: object) -> NoReturn:
        raise OperationalError("SELECT 1", {}, Exception("conexión perdida"))

    monkeypatch.setattr("app.routers.catalog_page.place_catalog_order", database_down)

    response = _place(public, order_token, form)

    assert response.status_code == 500
    (record,) = [r for r in app_log.records if r.name == "pedidofacil.db"]
    assert "ruta=POST /pedir/" in record.getMessage()  # la ruta sigue sirviendo para diagnosticar
    assert order_token not in app_log.text
