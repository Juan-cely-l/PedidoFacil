"""Páginas del dueño para las secciones (PED-118, parte B, ciclo B3; FR-015, FR-019, FR-021, RD-2).

Formularios con Post/Redirect/Get, como las páginas de productos. Cada mensaje lleva
`role="alert"`, un ícono y un texto (RD-4). Las rutas exigen la sesión del dueño; lo de otro
negocio responde 404, igual que lo inexistente (FR-021).
"""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlmodel import Session

from app.config import Settings
from app.models.catalog import Product, ProductInput
from app.models.section import (
    MAX_SECTIONS_PER_BUSINESS,
    SECTION_NAME_REQUIRED_MESSAGE,
    SECTION_NAME_TOO_LONG_MESSAGE,
    SectionInput,
)
from app.services import catalog, sections
from app.services.sections import DUPLICATE_SECTION_MESSAGE, SECTION_LIMIT_MESSAGE
from tests.doubles import add_business
from tests.integration.test_catalog_page import Node, _dom
from tests.integration.test_route_protection import _api_routes, _concrete_path


def _engine_session(client: TestClient) -> Session:
    app = client.app
    assert isinstance(app, FastAPI)
    return Session(app.state.engine)


def _create(client: TestClient, name: str, *, business_id: int = 1) -> int:
    with _engine_session(client) as session:
        section = sections.create_section(session, SectionInput(name=name), business_id=business_id)
        assert section.id is not None
        return section.id


def _product(client: TestClient, name: str, *, business_id: int = 1) -> int:
    with _engine_session(client) as session:
        product = catalog.create_product(
            session, ProductInput(name=name, price=1000), business_id=business_id
        )
        assert product.id is not None
        return product.id


def _names(client: TestClient, *, business_id: int = 1) -> list[str]:
    with _engine_session(client) as session:
        return [s.name for s in sections.list_sections(session, business_id=business_id)]


def _section_of(client: TestClient, product_id: int) -> int | None:
    with _engine_session(client) as session:
        product = session.get(Product, product_id)
        assert product is not None
        return product.section_id


def _page(response: Response) -> Node:
    return _dom(response.text)


def _alert(response: Response) -> Node:
    """El único mensaje de la página: con `role="alert"`, ícono y texto (RD-4)."""
    (alert,) = _page(response).all(lambda n: n.attrs.get("role") == "alert")
    icons = alert.all(lambda n: n.attrs.get("aria-hidden") == "true")
    assert icons, "el mensaje lleva un ícono, no solo el color"
    assert len(alert.text()) > len(icons[0].text()) + 5
    return alert


def _input_value(response: Response, form_action: str) -> str:
    (form,) = _page(response).all(
        lambda n: n.tag == "form" and n.attrs.get("action") == form_action
    )
    (field,) = form.all(lambda n: n.tag == "input" and n.attrs.get("name") == "name")
    return field.attrs.get("value") or ""


def _post(client: TestClient, url: str, **data: str) -> Response:
    return client.post(url, data=data, follow_redirects=False)


# (a) La lista con sus formularios


def test_la_lista_muestra_las_secciones_en_orden_con_sus_acciones(client: TestClient) -> None:
    tortas = _create(client, "Tortas")
    _create(client, "Panes")

    response = client.get("/secciones")

    assert response.status_code == 200
    page = _page(response)
    items = [n.text() for n in page.all(lambda n: n.attrs.get("data-seccion") is not None)]
    assert [item.split()[0] for item in items] == ["Tortas", "Panes"]
    names = page.button_names()
    for name in ("Tortas", "Panes"):
        assert {f"Subir {name}", f"Bajar {name}", f"Renombrar {name}"} <= names
    (delete,) = page.all(
        lambda n: n.tag == "a" and n.attrs.get("href") == f"/secciones/{tortas}/eliminar"
    )
    assert delete.text() == "Eliminar"
    assert _input_value(response, "/secciones") == ""  # el formulario para crear


# (b) Crear


def test_crear_redirige_a_la_lista(client: TestClient) -> None:
    response = _post(client, "/secciones", name="  Tortas ")

    assert response.status_code == 303
    assert response.headers["location"] == "/secciones"
    assert _names(client) == ["Tortas"]


@pytest.mark.parametrize(
    ("name", "message"),
    [
        pytest.param("", SECTION_NAME_REQUIRED_MESSAGE, id="vacio"),
        pytest.param("   ", SECTION_NAME_REQUIRED_MESSAGE, id="solo_espacios"),
        pytest.param("x" * 51, SECTION_NAME_TOO_LONG_MESSAGE, id="51_caracteres"),
        pytest.param("ß" * 50, SECTION_NAME_TOO_LONG_MESSAGE, id="clave_de_100"),
    ],
)
def test_crear_con_un_nombre_invalido_responde_422_y_conserva_lo_escrito(
    client: TestClient, name: str, message: str
) -> None:
    response = _post(client, "/secciones", name=name)

    assert response.status_code == 422
    assert message in _alert(response).text()
    assert _input_value(response, "/secciones") == name
    assert _names(client) == []


def test_crear_una_seccion_repetida_responde_409_y_conserva_lo_escrito(client: TestClient) -> None:
    _create(client, "Tortas")

    response = _post(client, "/secciones", name="Tórtas")

    assert response.status_code == 409
    assert DUPLICATE_SECTION_MESSAGE in _alert(response).text()
    assert _input_value(response, "/secciones") == "Tórtas"
    assert _names(client) == ["Tortas"]


def test_la_seccion_21_muestra_el_mensaje_del_limite(client: TestClient) -> None:
    for n in range(MAX_SECTIONS_PER_BUSINESS):
        _create(client, f"Sección {n:02d}")

    response = _post(client, "/secciones", name="Sección 21")

    assert response.status_code == 409
    assert SECTION_LIMIT_MESSAGE in _alert(response).text()
    assert len(_names(client)) == MAX_SECTIONS_PER_BUSINESS


# (c) Renombrar


def test_renombrar_redirige_a_la_lista(client: TestClient) -> None:
    tortas = _create(client, "Tortas")

    response = _post(client, f"/secciones/{tortas}", name="Tortas y ponqués")

    assert response.status_code == 303
    assert response.headers["location"] == "/secciones"
    assert _names(client) == ["Tortas y ponqués"]


def test_renombrar_con_un_nombre_invalido_responde_422_y_conserva_lo_escrito(
    client: TestClient,
) -> None:
    tortas = _create(client, "Tortas")

    response = _post(client, f"/secciones/{tortas}", name="x" * 51)

    assert response.status_code == 422
    assert SECTION_NAME_TOO_LONG_MESSAGE in _alert(response).text()
    assert _input_value(response, f"/secciones/{tortas}") == "x" * 51
    assert _names(client) == ["Tortas"]


def test_renombrar_al_nombre_de_otra_responde_409(client: TestClient) -> None:
    _create(client, "Tortas")
    panes = _create(client, "Panes")

    response = _post(client, f"/secciones/{panes}", name="TORTAS")

    assert response.status_code == 409
    assert DUPLICATE_SECTION_MESSAGE in _alert(response).text()
    assert _input_value(response, f"/secciones/{panes}") == "TORTAS"
    assert _names(client) == ["Tortas", "Panes"]


# (d) Ordenar: /secciones/orden llega al ordenamiento aunque exista /secciones/{section_id:int}


def test_ordenar_llega_al_ordenamiento_y_redirige(client: TestClient) -> None:
    _create(client, "Tortas")
    panes = _create(client, "Panes")

    response = _post(client, "/secciones/orden", section_id=str(panes), direction="subir")

    assert response.status_code == 303
    assert response.headers["location"] == "/secciones"
    assert _names(client) == ["Panes", "Tortas"]


def test_un_id_no_numerico_no_se_confunde_con_una_seccion(client: TestClient) -> None:
    _create(client, "Tortas")

    responses = [
        _post(client, "/secciones/abc", name="Otra"),
        client.get("/secciones/abc/eliminar", follow_redirects=False),
        _post(client, "/secciones/abc/eliminar"),
        _post(client, "/secciones/orden", section_id="abc", direction="subir"),
    ]

    assert [r.status_code for r in responses] == [404, 404, 404, 404]
    assert _names(client) == ["Tortas"]


def test_una_direccion_desconocida_no_cambia_el_orden(client: TestClient) -> None:
    _create(client, "Tortas")
    panes = _create(client, "Panes")

    response = _post(client, "/secciones/orden", section_id=str(panes), direction="arriba")

    assert response.status_code == 422
    assert _names(client) == ["Tortas", "Panes"]


# (e) Eliminar con confirmación


@pytest.mark.parametrize(
    ("products", "expected"),
    [
        pytest.param(2, "2 productos quedarán sin sección", id="varios"),
        pytest.param(1, "1 producto quedará sin sección", id="uno"),
        pytest.param(0, "Esta sección no tiene productos.", id="ninguno"),
    ],
)
def test_la_confirmacion_dice_cuantos_productos_quedaran_sin_seccion(
    client: TestClient, products: int, expected: str
) -> None:
    tortas = _create(client, "Tortas")
    for n in range(products):
        with _engine_session(client) as session:
            sections.assign_section(session, _product(client, f"Torta {n}"), tortas, business_id=1)

    response = client.get(f"/secciones/{tortas}/eliminar")

    assert response.status_code == 200
    page = _page(response)
    assert "Tortas" in page.text()
    assert expected in page.text()
    (main,) = page.all(lambda n: n.tag == "main")  # fuera de main está «Cerrar sesión»
    (form,) = main.all(lambda n: n.tag == "form")
    assert form.attrs.get("action") == f"/secciones/{tortas}/eliminar"
    assert (form.attrs.get("method") or "").lower() == "post"
    assert "Eliminar sección" in form.button_names()
    assert _names(client) == ["Tortas"]  # mostrar la confirmación no elimina nada


def test_eliminar_redirige_y_deja_los_productos_sin_seccion(client: TestClient) -> None:
    tortas = _create(client, "Tortas")
    torta = _product(client, "Torta")
    with _engine_session(client) as session:
        sections.assign_section(session, torta, tortas, business_id=1)

    response = _post(client, f"/secciones/{tortas}/eliminar")

    assert response.status_code == 303
    assert response.headers["location"] == "/secciones"
    assert _names(client) == []
    assert _section_of(client, torta) is None


# (f) Asignar la sección desde el detalle del producto (FR-015)


def test_el_detalle_del_producto_tiene_el_selector_de_seccion(client: TestClient) -> None:
    tortas = _create(client, "Tortas")
    panes = _create(client, "Panes")
    torta = _product(client, "Torta")
    with _engine_session(client) as session:
        sections.assign_section(session, torta, tortas, business_id=1)

    page = _page(client.get(f"/productos/{torta}"))

    forms = page.all(
        lambda n: n.tag == "form" and n.attrs.get("action") == f"/productos/{torta}/seccion"
    )
    assert len(forms) == 1, "el detalle no tiene el formulario de la sección"
    (form,) = forms
    (select,) = form.all(lambda n: n.tag == "select" and n.attrs.get("name") == "section_id")
    options = [(o.attrs.get("value"), o.text()) for o in select.all(lambda n: n.tag == "option")]
    assert options == [("", "Sin sección"), (str(tortas), "Tortas"), (str(panes), "Panes")]
    (selected,) = select.all(lambda n: n.tag == "option" and "selected" in n.attrs)
    assert selected.attrs.get("value") == str(tortas)
    assert "Guardar" in form.button_names()


def test_asignar_y_quitar_la_seccion_desde_el_detalle(client: TestClient) -> None:
    tortas = _create(client, "Tortas")
    torta = _product(client, "Torta")

    assigned = _post(client, f"/productos/{torta}/seccion", section_id=str(tortas))
    assert assigned.status_code == 303
    assert assigned.headers["location"] == f"/productos/{torta}"
    assert _section_of(client, torta) == tortas

    removed = _post(client, f"/productos/{torta}/seccion", section_id="")
    assert removed.status_code == 303
    assert _section_of(client, torta) is None


# (g) FR-021: lo de otro negocio responde 404 en cada ruta y método


def test_fr021_lo_de_otro_negocio_responde_404_en_cada_ruta(client: TestClient) -> None:
    with _engine_session(client) as session:
        other = add_business(session, "Panadería del barrio")
    foreign_section = _create(client, "Panes", business_id=other)
    foreign_product = _product(client, "Pandebono", business_id=other)
    own_section = _create(client, "Tortas")
    own_product = _product(client, "Torta")

    responses = {
        "renombrar": _post(client, f"/secciones/{foreign_section}", name="Mías"),
        "ordenar": _post(
            client, "/secciones/orden", section_id=str(foreign_section), direction="bajar"
        ),
        "confirmar": client.get(f"/secciones/{foreign_section}/eliminar"),
        "eliminar": _post(client, f"/secciones/{foreign_section}/eliminar"),
        "seccion_ajena": _post(
            client, f"/productos/{own_product}/seccion", section_id=str(foreign_section)
        ),
        "producto_ajeno": _post(
            client, f"/productos/{foreign_product}/seccion", section_id=str(own_section)
        ),
    }

    assert {name: r.status_code for name, r in responses.items()} == dict.fromkeys(responses, 404)
    assert _names(client, business_id=other) == ["Panes"]
    assert (_section_of(client, own_product), _section_of(client, foreign_product)) == (None, None)


# (h) El dueño llega a las secciones desde los productos


def test_la_lista_de_productos_enlaza_a_las_secciones(client: TestClient) -> None:
    page = _page(client.get("/productos"))

    assert page.all(lambda n: n.tag == "a" and n.attrs.get("href") == "/secciones")


# RD-2: la prueba de rutas protegidas cubre las rutas nuevas sin cambiarla


def test_la_prueba_de_rutas_protegidas_cubre_las_rutas_de_secciones(
    production_settings: Settings,
) -> None:
    """Regresión: pasa desde el esqueleto.

    Sensibilidad verificada por mutación el 2026-12-26: sin `include_router(sections.router)` en
    `app/main.py`, falla con `AssertionError` («Extra items in the left set»: las rutas de
    `/secciones`).
    """
    from app.main import create_app  # noqa: PLC0415  (app.main crea la app al importarse)

    routes = set(_api_routes(create_app(production_settings)))

    assert {
        ("GET", "/secciones"),
        ("POST", "/secciones"),
        ("POST", "/secciones/{section_id:int}"),
        ("POST", "/secciones/orden"),
        ("GET", "/secciones/{section_id:int}/eliminar"),
        ("POST", "/secciones/{section_id:int}/eliminar"),
        ("POST", "/productos/{product_id}/seccion"),
    } <= routes
    assert _concrete_path("/secciones/{section_id:int}/eliminar") == "/secciones/1/eliminar"


def test_las_rutas_de_secciones_exigen_sesion(anonymous_client: TestClient) -> None:
    """Regresión: pasa desde el esqueleto.

    Sensibilidad verificada por mutación el 2026-12-26: con `"/secciones"` en `PUBLIC_PREFIXES`
    (`app/security.py`), falla con «GET /secciones, assert 200 == 303».
    """
    for method, path in [
        ("GET", "/secciones"),
        ("POST", "/secciones"),
        ("POST", "/secciones/1"),
        ("POST", "/secciones/orden"),
        ("GET", "/secciones/1/eliminar"),
        ("POST", "/secciones/1/eliminar"),
        ("POST", "/productos/1/seccion"),
    ]:
        response = anonymous_client.request(method, path, follow_redirects=False)
        assert response.status_code == 303, f"{method} {path}"
        assert response.headers["location"].startswith("/login")
