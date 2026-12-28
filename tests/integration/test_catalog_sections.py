"""El catálogo agrupado por secciones (PED-118, parte B, ciclo B4; historia 3).

Escenarios 1 a 4, C1, FR-021, FR-022, FR-023 y RD-3 (research R13). Lo que leen las pruebas:

- cada grupo es un `<section class="seccion" id="s-{id}">` (`s-otros` para «Otros») con su título
  en un `<h2>` y sus tarjetas `#p-{id}` dentro;
- la fila de saltos es un `<nav class="saltos">` con `aria-label` y un enlace `#s-…` por grupo,
  solo con dos grupos o más;
- la sección activa se marca en guayaba con `:target` y `:has()`, sin JavaScript.

Los grupos siguen a `list_quotable_items`: una sección aparece si tiene algún producto disponible.
Un producto activo con todas sus presentaciones desactivadas se cotiza como producto (R10 de la
spec 002), así que su sección aparece (decisión del autor del 2026-12-26 sobre C1).
"""

import re
from collections.abc import Iterator

import pytest
import time_machine
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.config import Settings
from app.models.catalog import Product, ProductInput, ProductVariant
from app.models.quote import Quote
from app.models.section import SectionInput
from app.services import catalog, sections
from tests.doubles import (
    FakeIdentityProvider,
    ReferenceCatalog,
    add_business,
    seed_reference_catalog,
)
from tests.integration.test_catalog_page import NOW, Node, _dom, _issue, _main_action, make_page_app
from tests.integration.test_catalog_taps import (
    ACTION_DARK,
    ACTION_LIGHT,
    TOUCH_MIN_PX,
    Browser,
    _css,
    _rules,
)

TOUCHABLE = {
    "button",
    '[role="button"]',
    'input[type="radio"]',
    # Parte C, V2 (research R15 j, aprobado por el autor el 2026-12-26): la píldora del contador
    # envuelve los botones de restar y sumar, y la opción de entrega elegida es su `label`. Las
    # dos son lo que se toca.
    ".producto .cantidad",
    ".entrega label:has(input:checked)",
}


@pytest.fixture
def page_app(test_settings: Settings, identity_provider: FakeIdentityProvider) -> FastAPI:
    return make_page_app(test_settings, identity_provider)


@pytest.fixture
def ref(page_app: FastAPI) -> ReferenceCatalog:
    """«Torta de chocolate» (Mediana y Grande) y «Café», todavía sin sección."""
    with Session(page_app.state.engine) as session:
        return seed_reference_catalog(session)


@pytest.fixture
def client(page_app: FastAPI) -> Iterator[TestClient]:
    """Cliente sin sesión, como el cliente del negocio que abre el enlace."""
    with TestClient(page_app) as test_client, time_machine.travel(NOW, tick=False):
        yield test_client


def _section(application: FastAPI, name: str, *product_ids: int, business_id: int = 1) -> int:
    """Crea la sección al final del orden y le asigna los productos."""
    with Session(application.state.engine) as session:
        section = sections.create_section(session, SectionInput(name=name), business_id=business_id)
        assert section.id is not None
        for product_id in product_ids:
            sections.assign_section(session, product_id, section.id, business_id=business_id)
        return section.id


def _product(application: FastAPI, name: str, *, price: int = 1500, business_id: int = 1) -> int:
    with Session(application.state.engine) as session:
        product = catalog.create_product(
            session, ProductInput(name=name, price=price), business_id=business_id
        )
        assert product.id is not None
        return product.id


def _deactivate_product(application: FastAPI, product_id: int) -> None:
    with Session(application.state.engine) as session:
        product = session.get(Product, product_id)
        assert product is not None
        product.is_active = False
        session.add(product)
        session.commit()


def _deactivate_variants(application: FastAPI, product_id: int) -> None:
    with Session(application.state.engine) as session:
        for variant in session.exec(
            select(ProductVariant).where(ProductVariant.product_id == product_id)
        ):
            variant.is_active = False
            session.add(variant)
        session.commit()


def _page(client: TestClient, token: str) -> Node:
    response = client.get(f"/pedir/{token}")
    assert response.status_code == 200
    return _dom(response.text)


def _groups(page: Node) -> list[tuple[str, str, list[int]]]:
    """Cada grupo en el orden de la página: su ancla, su título y los ids de sus tarjetas."""
    groups = []
    for group in page.all(
        lambda n: n.tag == "section" and (n.attrs.get("id") or "").startswith("s-")
    ):
        assert "seccion" in (group.attrs.get("class") or "").split()
        (title,) = group.all(lambda n: n.tag == "h2")
        groups.append((group.attrs.get("id") or "", title.text(), _cards(group)))
    return groups


def _jumps(page: Node) -> list[tuple[str, str]] | None:
    """Los saltos de la fila (`href`, texto), o `None` si la página no tiene la fila."""
    navs = page.all(lambda n: n.tag == "nav")
    if not navs:
        return None
    (nav,) = navs
    assert nav.attrs.get("aria-label"), "la fila de saltos tiene nombre para el lector de pantalla"
    assert "saltos" in (nav.attrs.get("class") or "").split()
    return [(a.attrs.get("href") or "", a.text()) for a in nav.all(lambda n: n.tag == "a")]


def _is_card(node: Node) -> bool:
    return node.tag == "article" and (node.attrs.get("id") or "").startswith("p-")


def _cards(page: Node) -> list[int]:
    """Los ids de las tarjetas `#p-{id}`, en el orden de la página."""
    return [int((n.attrs.get("id") or "").removeprefix("p-")) for n in page.all(_is_card)]


def _top_level(selector: str) -> list[str]:
    """Las partes de un selector separadas por comas fuera de paréntesis (`:has(a, b)` es una)."""
    parts, depth, current = [], 0, ""
    for char in selector:
        depth += {"(": 1, ")": -1}.get(char, 0)
        if char == "," and depth == 0:
            parts.append(current.strip())
            current = ""
        else:
            current += char
    parts.append(current.strip())
    return parts


# Escenario 1: las secciones en el orden del dueño, con su título, su ancla y su salto


def test_escenario_1_las_secciones_en_el_orden_del_dueno_con_titulo_ancla_y_salto(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    pan = _product(page_app, "Pan")
    tortas = _section(page_app, "Tortas", ref.torta_id)
    bebidas = _section(page_app, "Bebidas", ref.cafe_id)
    panes = _section(page_app, "Panes", pan)
    with Session(page_app.state.engine) as session:
        sections.move_section(session, panes, "subir", business_id=1)
        sections.move_section(session, panes, "subir", business_id=1)

    page = _page(client, _issue(page_app))

    assert _groups(page) == [
        (f"s-{panes}", "Panes", [pan]),
        (f"s-{tortas}", "Tortas", [ref.torta_id]),
        (f"s-{bebidas}", "Bebidas", [ref.cafe_id]),
    ]
    assert _jumps(page) == [
        (f"#s-{panes}", "Panes"),
        (f"#s-{tortas}", "Tortas"),
        (f"#s-{bebidas}", "Bebidas"),
    ]
    assert sorted(_cards(page)) == sorted([pan, ref.torta_id, ref.cafe_id])  # cada una, una vez


def test_cada_salto_mide_al_menos_44_px_y_no_es_un_boton(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    _section(page_app, "Tortas", ref.torta_id)
    _section(page_app, "Bebidas", ref.cafe_id)
    response = client.get(f"/pedir/{_issue(page_app)}")

    navs = _dom(response.text).all(lambda n: n.tag == "nav")
    assert len(navs) == 1, "falta la fila de saltos"
    (nav,) = navs
    links = nav.all(lambda n: n.tag == "a")
    assert len(links) == 2
    # Un enlace con role="button" tomaría el guayaba siempre (RD-3): el salto es un enlace.
    assert all(link.attrs.get("role") is None for link in links)
    assert nav.buttons() == []
    sizes = [
        int(size)
        for selector, body in _rules(_css(response.text))
        if any(re.search(r"\.saltos\s+a\b", part) for part in _top_level(selector))
        for size in re.findall(r"min-height:\s*(\d+)px", body)
    ]
    assert sizes, "falta la regla del tamaño mínimo de los saltos"
    assert min(sizes) >= TOUCH_MIN_PX


def test_con_un_solo_grupo_hay_titulo_pero_no_fila_de_saltos(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    todo = _section(page_app, "Todo", ref.torta_id, ref.cafe_id)

    page = _page(client, _issue(page_app))

    assert _groups(page) == [(f"s-{todo}", "Todo", [ref.cafe_id, ref.torta_id])]
    assert _jumps(page) is None  # con un solo grupo no hay a dónde saltar


# Escenario 2: lo que no tiene sección, al final, en «Otros»


def test_escenario_2_los_productos_sin_seccion_van_al_final_en_otros(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    tortas = _section(page_app, "Tortas", ref.torta_id)

    page = _page(client, _issue(page_app))

    assert _groups(page) == [
        (f"s-{tortas}", "Tortas", [ref.torta_id]),
        ("s-otros", "Otros", [ref.cafe_id]),
    ]
    assert _jumps(page) == [(f"#s-{tortas}", "Tortas"), ("#s-otros", "Otros")]


# Escenario 3: sin ningún producto disponible con sección, una sola lista como hoy


def test_escenario_3_sin_productos_disponibles_con_seccion_una_sola_lista(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    """Pasaba desde el rojo: es el catálogo de antes de las secciones. Sensibilidad verificada
    por mutación el 2026-12-26: sin el `return ()` de `_groups` en `catalog_orders.py` cuando
    ningún producto disponible tiene sección, falla con «assert [('s-otros', 'Otros', [2, 1])]
    == []».
    """
    galleta = _product(page_app, "Galleta")
    _section(page_app, "Vacía")
    _section(page_app, "Galletas", galleta)
    _deactivate_product(page_app, galleta)

    page = _page(client, _issue(page_app))

    assert _groups(page) == []
    assert page.all(lambda n: n.tag == "h2") == []
    assert _jumps(page) is None
    assert "Otros" not in page.text()
    assert sorted(_cards(page)) == sorted([ref.torta_id, ref.cafe_id])


# Escenario 4 y C1: una sección sin productos disponibles no se ve


def test_escenario_4_una_seccion_sin_productos_disponibles_no_aparece(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    galleta = _product(page_app, "Galleta")
    tortas = _section(page_app, "Tortas", ref.torta_id)
    _section(page_app, "Vacía")
    _section(page_app, "Galletas", galleta)
    bebidas = _section(page_app, "Bebidas", ref.cafe_id)
    _deactivate_product(page_app, galleta)

    page = _page(client, _issue(page_app))

    assert _groups(page) == [
        (f"s-{tortas}", "Tortas", [ref.torta_id]),
        (f"s-{bebidas}", "Bebidas", [ref.cafe_id]),
    ]
    assert _jumps(page) == [(f"#s-{tortas}", "Tortas"), (f"#s-{bebidas}", "Bebidas")]
    assert "Vacía" not in page.text()
    assert "Galleta" not in page.text()


def test_c1_un_producto_sin_presentaciones_activas_se_cotiza_solo_y_su_seccion_aparece(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    """C1 con R10 de la spec 002: sin presentaciones activas, la torta se cotiza como producto,
    con su propio precio; está disponible, así que su sección se ve (decisión del 2026-12-26)."""
    tortas = _section(page_app, "Tortas", ref.torta_id)
    bebidas = _section(page_app, "Bebidas", ref.cafe_id)
    _deactivate_variants(page_app, ref.torta_id)

    page = _page(client, _issue(page_app))

    assert _groups(page) == [
        (f"s-{tortas}", "Tortas", [ref.torta_id]),
        (f"s-{bebidas}", "Bebidas", [ref.cafe_id]),
    ]
    card = page.by_id(f"p-{ref.torta_id}")
    assert [b.name() for b in card.buttons()] == ["Agregar Torta de chocolate"]
    assert "$ 45.000" in card.text()
    assert "Mediana" not in card.text()


# FR-021: el catálogo de un enlace solo agrupa con las secciones de su negocio


def test_fr021_el_enlace_del_negocio_2_solo_agrupa_con_sus_secciones(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    with Session(page_app.state.engine) as session:
        other = add_business(session, "Panadería del barrio")
    pandebono = _product(page_app, "Pandebono", price=2200, business_id=other)
    tinto = _product(page_app, "Tinto", price=1800, business_id=other)
    _section(page_app, "Tortas", ref.torta_id)
    _section(page_app, "Cafés", ref.cafe_id)
    panes = _section(page_app, "Panes", pandebono, business_id=other)
    bebidas = _section(page_app, "Bebidas", tinto, business_id=other)

    page = _page(client, _issue(page_app, business_id=other))

    assert _groups(page) == [
        (f"s-{panes}", "Panes", [pandebono]),
        (f"s-{bebidas}", "Bebidas", [tinto]),
    ]
    assert _jumps(page) == [(f"#s-{panes}", "Panes"), (f"#s-{bebidas}", "Bebidas")]
    assert "Tortas" not in page.text()
    assert "Cafés" not in page.text()


# RD-3: la sección activa en guayaba con :target y :has(), y los títulos sin taparse


def test_rd3_cada_seccion_mostrada_tiene_su_regla_de_seccion_activa(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    tortas = _section(page_app, "Tortas", ref.torta_id)
    empty = _section(page_app, "Vacía")
    response = client.get(f"/pedir/{_issue(page_app)}")
    css = _css(response.text).lower()
    rules = _rules(css)
    dark = css.index("prefers-color-scheme: dark")
    dark_rules = _rules(css[dark:])

    shown = [group for group, _, _ in _groups(_dom(response.text))]
    assert shown == [f"s-{tortas}", "s-otros"]
    for group in shown:
        # Marca el salto si se saltó a la sección o a una tarjeta dentro de ella (#p-{id}).
        active = [
            body
            for selector, body in rules
            for part in _top_level(selector)
            if ":has(" in part
            and f"#{group}:target" in part
            and f"#{group} :target" in part
            and part.endswith(f'a[href="#{group}"]')
        ]
        assert any(ACTION_LIGHT in body for body in active), f"falta la regla activa de {group}"
        assert any(
            ACTION_DARK in body and f'a[href="#{group}"]' in selector
            for selector, body in dark_rules
        ), f"falta el tono oscuro de la regla activa de {group}"
    assert f"#s-{empty}" not in css  # la sección que no se muestra no tiene regla


def test_rd3_el_guayaba_solo_va_en_lo_que_se_toca_y_en_la_seccion_activa(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    _section(page_app, "Tortas", ref.torta_id)
    css = _css(client.get(f"/pedir/{_issue(page_app)}").text).lower()

    colored = [
        part
        for selector, body in _rules(css)
        if ACTION_LIGHT in body or ACTION_DARK in body
        for part in _top_level(selector)
    ]
    assert any(":target" in part for part in colored), "la sección activa va en guayaba"
    for part in colored:
        is_active_jump = ":target" in part and re.search(r'a\[href="#s-[a-z0-9]+"\]$', part)
        assert part in TOUCHABLE or is_active_jump, f"guayaba fuera de lo que se toca: {part}"


def test_rd3_los_titulos_no_quedan_tapados_al_saltar_y_sin_javascript(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    """El ancla `#s-{id}` está en el `<section>`, que empieza con su título: el margen va en el
    elemento al que se salta, porque `scroll-margin-top` solo actúa sobre el destino."""
    _section(page_app, "Tortas", ref.torta_id)
    response = client.get(f"/pedir/{_issue(page_app)}")
    page = _dom(response.text)

    assert _groups(page), "el catálogo agrupa"
    margins = [
        body
        for selector, body in _rules(_css(response.text))
        if any(re.fullmatch(r"\.seccion", part) for part in _top_level(selector))
        and re.search(r"scroll-margin-top:\s*[1-9]", body)
    ]
    assert margins, "falta scroll-margin-top en las secciones"
    assert page.all(lambda n: n.tag == "script" and not n.attrs.get("src")) == []
    assert page.all(lambda n: any(name.startswith("on") for name in n.attrs)) == []


# HTMX: el toque responde solo la tarjeta y la barra, aunque la tarjeta esté en una sección


def test_htmx_el_toque_en_una_seccion_responde_solo_la_tarjeta_y_la_barra(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    tortas = _section(page_app, "Tortas", ref.torta_id)
    bebidas = _section(page_app, "Bebidas", ref.cafe_id)
    token = _issue(page_app)
    assert [group for group, _, _ in _groups(_page(client, token))] == [
        f"s-{tortas}",
        f"s-{bebidas}",
    ]

    response = client.get(
        f"/pedir/{token}",
        params={"op": f"mas:{ref.cafe_id}"},
        headers={"HX-Request": "true"},
        follow_redirects=False,
    )

    assert response.status_code == 200
    fragment = _dom(response.text)
    assert _cards(fragment) == [ref.cafe_id]
    assert "Quitar Café" in fragment.by_id(f"p-{ref.cafe_id}").button_names()
    assert fragment.all(lambda n: n.tag in {"section", "h2", "nav"}) == []
    assert fragment.by_id("barra").attrs.get("hx-swap-oob") == "true"
    # Sin HTMX, la página vuelve al ancla de la tarjeta, dentro de su sección.
    full = client.get(f"/pedir/{token}", params={"op": f"mas:{ref.cafe_id}"})
    (group,) = [g for g in _groups(_dom(full.text)) if ref.cafe_id in g[2]]
    assert group[0] == f"s-{bebidas}"


# FR-022 y FR-023 con secciones: el conteo de toques no cambia


@pytest.mark.parametrize("htmx", [True, False], ids=["con_htmx", "sin_htmx"])
def test_fr022_dos_productos_de_secciones_distintas_se_piden_en_5_toques(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog, htmx: bool
) -> None:
    tortas = _section(page_app, "Tortas", ref.torta_id)
    bebidas = _section(page_app, "Bebidas", ref.cafe_id)
    browser = Browser(client, htmx=htmx)

    browser.open(f"/pedir/{_issue(page_app)}")  # «Ver catálogo»
    groups = {group: cards for group, _, cards in _groups(browser.page)}
    assert groups == {f"s-{tortas}": [ref.torta_id], f"s-{bebidas}": [ref.cafe_id]}
    browser.tap("Agregar Torta de chocolate — Tamaño: Mediana")  # «Agregar»
    browser.tap("Agregar Café")  # «Agregar»
    browser.tap_main()  # «Ver pedido»
    browser.tap_main()  # «Pedir cotización»

    assert browser.taps == 5
    with Session(page_app.state.engine) as session:
        (quote,) = session.exec(select(Quote)).all()
        assert len(quote.lines) == 2


def test_fr023_con_secciones_el_catalogo_sigue_con_un_solo_boton_principal(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    _section(page_app, "Tortas", ref.torta_id)
    _section(page_app, "Bebidas", ref.cafe_id)

    page = _page(client, _issue(page_app))

    assert len(_groups(page)) == 2
    assert len(page.all(lambda n: "data-principal" in n.attrs)) == 1
    assert _main_action(page).text() == "Ver pedido"


# Ajuste del espaciado (después de la parte C): la fila de secciones y la separación entre grupos.
#
# Pico 2.1.1 le pone a `nav ul:first-of-type` un margin-left negativo, con especificidad (0,1,2),
# y a `nav li :where(a, [role=link])` un margen negativo que se come el `gap`. A 360 px, la
# primera píldora quedaba cortada y las demás, pegadas.

MIN_PILL_GAP_REM = 0.625
MIN_SECTION_GAP_REM = 1.5


def _bodies_of(css: str, selector: str) -> list[str]:
    """Los cuerpos de las reglas que tienen exactamente ese selector como una de sus partes."""
    return [body for sel, body in _rules(css) if selector in _top_level(sel.strip())]


def _rem(value: str) -> float:
    """Un largo de CSS en rem (16 px por rem); 0 sin unidad es 0."""
    match = re.fullmatch(r"([\d.]+)(rem|px)?", value.strip())
    assert match is not None, value
    number, unit = float(match.group(1)), match.group(2)
    return number / 16 if unit == "px" else number


def _grouped_css(client: TestClient, page_app: FastAPI, ref: ReferenceCatalog) -> str:
    _section(page_app, "Tortas", ref.torta_id)
    _section(page_app, "Bebidas", ref.cafe_id)
    response = client.get(f"/pedir/{_issue(page_app)}")
    assert _jumps(_dom(response.text)), "el catálogo no tiene la fila de saltos"
    return _css(response.text)


def test_la_fila_de_secciones_le_gana_al_margen_negativo_de_pico_y_separa_las_pildoras(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    css = _grouped_css(client, page_app, ref)

    row = " ".join(_bodies_of(css, "nav.saltos ul"))  # (0,1,2) gana a nav ul:first-of-type
    assert re.search(r"(^|[\s;])margin:\s*0\s*;", row), "falta margin: 0 en nav.saltos ul"
    gap = re.search(r"(^|[\s;])gap:\s*([\d.]+(?:rem|px)?)\s*;", row)
    assert gap is not None, "falta gap en nav.saltos ul"
    assert _rem(gap.group(2)) >= MIN_PILL_GAP_REM


def test_cada_salto_anula_el_margen_negativo_de_pico(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    css = _grouped_css(client, page_app, ref)

    pills = " ".join(_bodies_of(css, ".saltos a"))
    assert re.search(r"(^|[\s;])margin:\s*0\s*;", pills), "falta margin: 0 en .saltos a"


def test_los_grupos_de_secciones_van_separados(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    css = _grouped_css(client, page_app, ref)

    between = " ".join(_bodies_of(css, ".seccion + .seccion"))
    margin = re.search(r"margin-top:\s*([\d.]+(?:rem|px)?)", between)
    assert margin is not None, "falta margin-top en .seccion + .seccion"
    assert _rem(margin.group(1)) >= MIN_SECTION_GAP_REM
