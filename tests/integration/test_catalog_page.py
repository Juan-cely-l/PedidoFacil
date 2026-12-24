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
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlsplit

import pytest
import time_machine
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlmodel import Session

from app.config import Settings
from app.models.catalog import Product, ProductInput
from app.models.catalog_link import Channel
from app.services import catalog
from app.services.catalog_links import LINK_LIFETIME, issue_link
from tests.doubles import ReferenceCatalog, add_business, create_test_schema, seed_reference_catalog

NOW = datetime.datetime(2026, 12, 24, 15, 0, tzinfo=datetime.UTC)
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


@pytest.fixture
def page_app(test_settings: Settings) -> FastAPI:
    from app.main import create_app  # noqa: PLC0415  (app.main crea la app al importarse)

    application = create_app(test_settings)
    create_test_schema(application.state.engine)
    return application


@pytest.fixture
def public(page_app: FastAPI) -> Iterator[TestClient]:
    """Cliente sin sesión: así abre el enlace el cliente del negocio (FR-002)."""
    with TestClient(page_app) as client, time_machine.travel(NOW, tick=False):
        yield client


@pytest.fixture
def ref(page_app: FastAPI) -> ReferenceCatalog:
    with Session(page_app.state.engine) as session:
        return seed_reference_catalog(session)


def _issue(application: FastAPI, *, business_id: int = 1) -> str:
    with Session(application.state.engine) as session:
        return issue_link(
            session,
            business_id=business_id,
            channel=Channel.TELEGRAM,
            chat_ref="555",
            customer_username=None,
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
    card = _page(public, token).by_id(f"p-{ref.torta_id}")

    assert {b.name() for b in card.buttons() if b.name().startswith("Agregar")} == {
        "Agregar Torta de chocolate — Tamaño: Mediana",
        "Agregar Torta de chocolate — Tamaño: Grande",
    }
    assert "Agregar Torta de chocolate" not in card.button_names()
    text = card.text()
    assert "Tamaño: Mediana" in text
    assert "$ 45.000" in text
    assert "Tamaño: Grande" in text
    assert "$ 60.000" in text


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
