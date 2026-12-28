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
from app.models.catalog import ProductInput, VariantInput, VariantKind
from app.models.section import SectionInput
from app.security import PUBLIC_PATHS
from app.services import catalog, sections
from tests.doubles import FakeIdentityProvider, ReferenceCatalog, seed_reference_catalog
from tests.integration.test_catalog_page import NOW, Node, _dom, _issue, make_page_app
from tests.integration.test_catalog_sections import _top_level
from tests.integration.test_catalog_taps import ACTION_DARK, ACTION_LIGHT, _css, _pages, _rules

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


# ---------------------------------------------------------------------------------------------
# Ciclo V2: la tarjeta (R15 h y j)


def _with_variants(application: FastAPI, name: str, *variants: tuple[VariantKind, str]) -> int:
    with Session(application.state.engine) as session:
        product = catalog.create_product(
            session, ProductInput(name=name, price=2500), business_id=1
        )
        assert product.id is not None
        for kind, value in variants:
            catalog.add_variant(
                session, product.id, VariantInput(kind=kind, value=value), business_id=1
            )
        return product.id


def _catalog(client: TestClient, page_app: FastAPI, *selected: str) -> tuple[Node, str]:
    response = client.get(f"/pedir/{_issue(page_app)}", params={"s": list(selected)})
    assert response.status_code == 200
    return _dom(response.text), _css(response.text)


def _bodies(css: str, selector: str) -> list[str]:
    """Los cuerpos de las reglas con una parte de selector igual a `selector`."""
    return [body for sel, body in _rules(css) if selector in _top_level(sel.strip())]


def test_v2_la_tarjeta_es_una_cuadricula_con_la_foto_redondeada(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    page, css = _catalog(client, page_app)

    card = " ".join(_bodies(css, ".producto"))
    assert re.search(r"display:\s*grid", card)
    assert re.search(r"grid-template-columns:\s*104px", card)
    photo = " ".join(_bodies(css, ".producto .foto"))
    assert re.search(r"border-radius:\s*16px\s*;", photo)  # las cuatro esquinas, como el prototipo
    assert re.search(r"object-fit:\s*cover", photo)
    assert re.search(r"font-weight:\s*800", " ".join(_bodies(css, ".producto h3")))
    assert re.search(r"color:\s*var\(--pf-gris\)", " ".join(_bodies(css, ".producto .precio")))
    (price,) = page.by_id(f"p-{ref.cafe_id}").all(
        lambda n: "precio" in (n.attrs.get("class") or "").split()
    )
    assert price.text() == "$ 3.500"


def test_v2_con_presentaciones_dice_que_elegir_y_una_fila_por_presentacion(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    empanada = _with_variants(
        page_app, "Empanada", (VariantKind.SABOR, "Carne"), (VariantKind.SABOR, "Pollo")
    )
    combo = _with_variants(
        page_app, "Combo", (VariantKind.TAMANO, "Grande"), (VariantKind.SABOR, "Queso")
    )

    page, _css_text = _catalog(client, page_app)

    torta = page.by_id(f"p-{ref.torta_id}")
    assert "Elige el tamaño" in torta.text()
    assert "Tamaño:" not in torta.text()  # cada fila dice solo su valor
    rows = torta.all(lambda n: "opcion" in (n.attrs.get("class") or "").split())
    # En el orden de siempre, el de list_quotable_items (por rótulo).
    assert [row.text().split()[0] for row in rows] == ["Grande", "Mediana"]
    assert torta.button_names() == {  # los nombres accesibles no cambian (FR-007)
        "Agregar Torta de chocolate — Tamaño: Mediana",
        "Agregar Torta de chocolate — Tamaño: Grande",
    }
    assert "Elige el sabor" in page.by_id(f"p-{empanada}").text()
    mixed = page.by_id(f"p-{combo}").text()
    assert "Elige una opción" in mixed
    assert "Tamaño: Grande" in mixed  # con tipos mezclados, cada fila dice su tipo
    assert "Elige" not in page.by_id(f"p-{ref.cafe_id}").text()


WCAG_TEXT_MINIMUM = 4.5  # https://www.w3.org/TR/WCAG21/#contrast-minimum


def _luminance(color: str) -> float:
    """Luminancia relativa de sRGB (https://www.w3.org/TR/WCAG21/#dfn-relative-luminance)."""
    channels = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast(first: str, second: str) -> float:
    """(L1 + 0.05) / (L2 + 0.05) (https://www.w3.org/TR/WCAG21/#dfn-contrast-ratio)."""
    lighter, darker = sorted((_luminance(first), _luminance(second)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def _split_dark(css: str) -> tuple[str, str]:
    """El CSS sin los bloques `@media (prefers-color-scheme: dark)`, y esos bloques."""
    light, dark, rest = "", "", css
    while DARK in rest:
        start = rest.index(DARK)
        opening = rest.index("{", start)
        depth, end = 0, opening
        for end in range(opening, len(rest)):
            depth += {"{": 1, "}": -1}.get(rest[end], 0)
            if depth == 0:
                break
        light += rest[: rest.rindex("@media", 0, start)]
        dark += rest[opening : end + 1]
        rest = rest[end + 1 :]
    return light + rest, dark


def _variable(css: str, name: str) -> str:
    values: list[str] = re.findall(rf"{name}:\s*(#[0-9a-fA-F]{{6}})", css)
    assert values, f"falta {name}"
    return values[-1]


def test_v2_agregar_es_un_boton_suave_con_contraste_suficiente(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    """El guayaba oscuro de RD-3 (#cf2c4e) sobre el fondo suave oscuro (#3d1a22) da 3,0: por eso
    «Agregar» tiene su propio color de texto, --pf-agregar, en claro y en oscuro (research R15 l).
    """
    page, css = _catalog(client, page_app)

    button = page.by_id(f"p-{ref.cafe_id}").button("Agregar Café")
    assert "agregar" in (button.attrs.get("class") or "").split()
    soft = [
        body
        for sel, body in _rules(css)
        if any(part.endswith(".agregar") for part in _top_level(sel.strip()))
    ]
    assert soft, "falta la regla del botón suave"
    joined = " ".join(soft).lower()
    assert re.search(r"color:\s*var\(--pf-agregar\)", joined)
    assert re.search(r"background(-color)?:\s*var\(--pf-suave\)", joined)
    assert ACTION_LIGHT not in joined  # el color va en la variable, no se repite (RD-3)
    light, dark = _split_dark(css)
    for mode, block in (("claro", light), ("oscuro", dark)):
        text, background = _variable(block, "--pf-agregar"), _variable(block, "--pf-suave")
        ratio = _contrast(text, background)
        assert ratio >= WCAG_TEXT_MINIMUM, f"{mode}: {text} sobre {background} da {ratio:.2f}"


def test_v2_con_cantidad_el_contador_va_en_una_pildora_guayaba(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    page, css = _catalog(client, page_app, f"{ref.cafe_id}x2")

    card = page.by_id(f"p-{ref.cafe_id}")
    (counter,) = card.all(lambda n: "cantidad" in (n.attrs.get("class") or "").split())
    assert counter.button_names() == {"Quitar uno de Café", "Agregar otro de Café"}
    assert "2" in counter.text().split()
    assert "Quitar Café" in card.button_names()  # «Quitar», al lado de la píldora
    light, dark = _split_dark(css.lower())
    assert any(ACTION_LIGHT in body for body in _bodies(light, ".producto .cantidad"))
    assert any(ACTION_DARK in body for body in _bodies(dark, ".producto .cantidad"))


# ---------------------------------------------------------------------------------------------
# Ciclo V3: la fila de secciones fija arriba (R15 h y k; RD-3)

TOUCH_MIN_PX = 44  # FR-007
# La fila mide al menos una píldora de 44 px más su relleno: el margen de salto debe superarla.
STICKY_ROW_MIN_PX = 60


def _grouped(client: TestClient, page_app: FastAPI, ref: ReferenceCatalog) -> tuple[Node, str]:
    with Session(page_app.state.engine) as session:
        for name, product_id in (("Tortas", ref.torta_id), ("Bebidas", ref.cafe_id)):
            section = sections.create_section(session, SectionInput(name=name), business_id=1)
            assert section.id is not None
            sections.assign_section(session, product_id, section.id, business_id=1)
    page, css = _catalog(client, page_app)
    assert page.all(lambda n: n.tag == "nav"), "el catálogo no agrupa"
    return page, css


def _px(value: str) -> float:
    number, unit = re.fullmatch(r"([\d.]+)(px|rem)", value.strip()).groups()  # type: ignore[union-attr]
    return float(number) * (16 if unit == "rem" else 1)


def test_v3_la_fila_de_secciones_queda_fija_arriba_y_se_desplaza_de_lado(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    _page, css = _grouped(client, page_app, ref)

    row = " ".join(_bodies(css, ".saltos"))
    assert re.search(r"position:\s*sticky", row)
    assert re.search(r"top:\s*0", row)
    assert re.search(r"background(-color)?:\s*var\(--pf-superficie\)", row)  # no se transparenta
    pills = " ".join(_bodies(css, ".saltos ul"))
    assert re.search(r"overflow-x:\s*auto", pills)
    assert re.search(r"flex-wrap:\s*nowrap", pills)  # una sola línea, aun a 360 px


def test_v3_cada_salto_es_una_pildora_de_44_px_y_la_activa_sigue_en_guayaba(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    page, css = _grouped(client, page_app, ref)

    pill = " ".join(_bodies(css, ".saltos a"))
    height = re.search(r"min-height:\s*(\d+)px", pill)
    assert height is not None
    assert int(height.group(1)) >= TOUCH_MIN_PX
    radius = re.search(r"border-radius:\s*(\d+)px", pill)
    assert radius is not None
    assert int(radius.group(1)) >= TOUCH_MIN_PX // 2  # una píldora: extremos redondos
    assert re.search(r"background(-color)?:\s*var\(--pf-suave\)", pill)
    hrefs = [a.attrs.get("href") or "" for a in page.all(lambda n: n.tag == "a")]
    jumps = [href for href in hrefs if href.startswith("#s-")]
    assert jumps
    for href in jumps:  # RD-3: la regla :target de la parte B, por cada salto
        assert any(f'a[href="{href}"]' in sel and ":target" in sel for sel, _ in _rules(css))


def test_v3_secciones_y_tarjetas_no_quedan_debajo_de_la_fila(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    """La redirección sin HTMX salta a #p-{id}: la tarjeta tampoco debe quedar tapada."""
    _page, css = _grouped(client, page_app, ref)

    for selector in (".seccion", ".producto"):
        margins = [
            _px(m)
            for body in _bodies(css, selector)
            for m in re.findall(r"scroll-margin-top:\s*([\d.]+(?:px|rem))", body)
        ]
        assert margins, f"falta scroll-margin-top en {selector}"
        assert max(margins) > STICKY_ROW_MIN_PX, selector


# ---------------------------------------------------------------------------------------------
# Ciclo V4: la barra, el resumen y la confirmación (R15 h; FR-022, FR-023, FR-024)

BIG_BUTTON_MIN_PX = 52  # el botón grande del prototipo


def _min_height(bodies: list[str]) -> int:
    heights = [int(h) for body in bodies for h in re.findall(r"min-height:\s*(\d+)px", body)]
    assert heights, "falta min-height"
    return max(heights)


def test_v4_el_boton_principal_es_grande_y_dice_cuantos_lleva_y_el_total(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    page, css = _catalog(client, page_app, f"{ref.cafe_id}x2")

    main = page.by_id("barra").all(lambda n: "data-principal" in n.attrs)
    assert len(main) == 1  # FR-023: un solo botón principal
    assert re.fullmatch(r"Ver pedido \(2\) \$ 7\.000", main[0].text())
    big = _bodies(css, ".barra [data-principal]")
    assert _min_height(big) >= BIG_BUTTON_MIN_PX
    assert re.search(r"font-weight:\s*800", " ".join(big))


def test_v4_el_resumen_tiene_el_total_grande_y_la_entrega_en_dos_botones(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    summary = _pages(client, page_app, ref)[1]
    page, css = _dom(summary.text), _css(summary.text)

    totals = page.all(lambda n: "total" in (n.attrs.get("class") or "").split())
    assert len(totals) == 1, "el resumen no marca su total"
    (total,) = totals
    assert total.text() == "Total $ 3.500"
    total_rule = " ".join(_bodies(css, ".total"))
    assert re.search(r"font-size:\s*1\.5rem", total_rule)
    assert re.search(r"font-weight:\s*800", total_rule)
    choices = page.all(lambda n: "entrega" in (n.attrs.get("class") or "").split())
    assert len(choices) == 1, "el resumen no marca la entrega"
    (choice,) = choices
    labels = choice.all(lambda n: n.tag == "label")
    assert [label.text() for label in labels] == ["Domicilio", "Lo recojo"]
    for label in labels:  # siguen siendo los radios de hoy (FR-024)
        (radio,) = label.all(lambda n: n.tag == "input")
        assert (radio.attrs.get("type"), radio.attrs.get("name")) == ("radio", "delivery_mode")
    assert _min_height(_bodies(css, ".entrega label")) >= BIG_BUTTON_MIN_PX
    light, dark = _split_dark(css.lower())
    assert any(ACTION_LIGHT in b for b in _bodies(light, ".entrega label:has(input:checked)"))
    assert any(ACTION_DARK in b for b in _bodies(dark, ".entrega label:has(input:checked)"))
    main = page.by_id("barra").all(lambda n: "data-principal" in n.attrs)
    assert [m.text() for m in main] == ["Pedir cotización"]  # abajo, en la barra


def test_v4_la_confirmacion_tiene_el_mismo_acabado(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    """Pasaba desde el rojo: la confirmación ya usaba la barra y la tipografía. Sensibilidad
    verificada por mutación el 2026-12-28: sin la clase `resumen` en `done.html`, falla con
    `AssertionError: assert []`.
    """
    done = _pages(client, page_app, ref)[2]
    page = _dom(done.text)

    assert page.all(lambda n: "resumen" in (n.attrs.get("class") or "").split())
    main = page.by_id("barra").all(lambda n: "data-principal" in n.attrs)
    assert [m.text() for m in main] == ["Pedir algo más"]
    assert re.search(r"font-family:\s*Figtree", _css(done.text))


def test_v4_ninguna_pantalla_tiene_javascript_propio_ni_atributos_on(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    """Pasaba desde el rojo (RD-1). Sensibilidad verificada por mutación el 2026-12-28: con un
    `<script>` en línea en `layout.html`, falla con `assert [Node(tag='script', …)] == []`.
    """
    for response in _pages(client, page_app, ref)[:3]:
        page = _dom(response.text)
        assert page.all(lambda n: n.tag == "script" and not n.attrs.get("src")) == []
        assert page.all(lambda n: any(name.startswith("on") for name in n.attrs)) == []


# Detalles de la tarjeta vistos a 360 px el 2026-12-28 (comprobación del autor en V3)


def test_v4_la_tarjeta_es_plana_con_precios_en_una_linea_y_botones_a_su_medida(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    _page, css = _catalog(client, page_app)

    card = " ".join(_bodies(css, ".producto"))
    assert re.search(r"box-shadow:\s*none", card)  # sin la caja con sombra de <article> en Pico
    assert re.search(r"background(-color)?:\s*(none|transparent)", card)
    assert re.search(r"white-space:\s*nowrap", " ".join(_bodies(css, ".producto .precio")))
    assert re.search(r"width:\s*auto", " ".join(_bodies(css, ".producto button")))


# ---------------------------------------------------------------------------------------------
# Ajuste del espaciado (después de la parte C): los controles se acomodan al ancho
#
# A 360 px, en un producto sin presentaciones, el contador y «Quitar» van en la columna de datos
# (unos 208 px). Con relleno en los botones de restar y sumar, el contador medía unos 140 px y
# «Quitar» se salía de la pantalla. «Quitar» se queda: el escenario 2 de la historia 1 pide
# subir, bajar o quitar.


def _declares(bodies: list[str], prop: str, value: str) -> bool:
    """Alguna de las reglas declara `prop: value` (sin confundir `padding` con `padding-inline`)."""
    pattern = rf"(^|[\s;{{]){re.escape(prop)}:\s*{re.escape(value)}\s*(;|$)"
    return any(re.search(pattern, body.strip()) for body in bodies)


def test_ajuste_los_controles_bajan_de_linea_en_una_pantalla_angosta(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    _page, css = _catalog(client, page_app, f"{ref.cafe_id}x1")

    controls = _bodies(css, ".producto .controles")
    assert _declares(controls, "flex-wrap", "wrap"), "«Quitar» se sale en vez de bajar de línea"


def test_ajuste_restar_y_sumar_miden_44_px_sin_relleno_y_quitar_lleva_el_suyo(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    _page, css = _catalog(client, page_app, f"{ref.cafe_id}x1")

    counter = _bodies(css, ".producto .cantidad button")
    assert _declares(counter, "width", "44px"), "restar y sumar de 44 px, como el prototipo"
    assert _declares(counter, "padding", "0"), "restar y sumar sin relleno"
    remove = _bodies(css, ".producto .controles > button")
    assert _declares(remove, "padding-inline", ".875rem"), "«Quitar» con su propio relleno"


def test_ajuste_los_controles_se_alinean_segun_donde_van(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    _page, css = _catalog(client, page_app)

    assert _declares(_bodies(css, ".producto .controles"), "justify-content", "flex-end")
    assert _declares(
        _bodies(css, ".producto .datos .controles"), "justify-content", "flex-start"
    ), "sin presentaciones, los controles van a la izquierda, bajo el precio"


def test_ajuste_las_presentaciones_tienen_aire_y_una_linea_entre_ellas(
    client: TestClient, page_app: FastAPI, ref: ReferenceCatalog
) -> None:
    _page, css = _catalog(client, page_app)

    assert _declares(_bodies(css, ".producto .opcion"), "padding-block", ".375rem")
    assert _declares(
        _bodies(css, ".producto .opcion + .opcion"), "border-top", "1px solid var(--pf-linea)"
    )
