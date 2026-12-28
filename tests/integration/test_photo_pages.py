"""Las rutas de las fotos (PED-118, parte C, ciclo C4; historia 2, FR-015, FR-021, RD-2).

Subir y quitar desde el detalle del producto exigen la sesión del dueño; ver una foto en
`/fotos/{negocio}/{llave}` es público (research R14 d y e). Cada archivo se genera en la prueba.
"""

import datetime
import io
import re
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response
from PIL import Image
from sqlalchemy import event
from sqlmodel import Session, select
from starlette.requests import Request

from app.models.catalog import ProductInput
from app.models.photo import ProductPhoto
from app.routers.catalog import (
    PHOTO_INVALID_MESSAGE,
    PHOTO_TOO_LARGE_MESSAGE,
    PHOTO_TOO_MANY_PIXELS_MESSAGE,
)
from app.services import catalog
from app.services.photos import MAX_UPLOAD_BYTES, set_photo
from tests.doubles import add_business
from tests.integration.test_catalog_page import Node, _dom
from tests.integration.test_section_pages import _alert

IMMUTABLE = "public, max-age=31536000, immutable"
NOW = datetime.datetime(2026, 12, 26, 15, 0, tzinfo=datetime.UTC)
MULTIPART_MARGIN = 16_384  # research R14 c: 10 MB más este margen, antes de procesar el formulario
PHOTO_SRC = re.compile(r"/fotos/(\d+)/([A-Za-z0-9_-]{22})")


def _engine_session(client: TestClient) -> Session:
    app = client.app
    assert isinstance(app, FastAPI)
    return Session(app.state.engine)


def _product(client: TestClient, name: str = "Torta de chocolate", *, business_id: int = 1) -> int:
    with _engine_session(client) as session:
        product = catalog.create_product(
            session, ProductInput(name=name, price=45000), business_id=business_id
        )
        assert product.id is not None
        return product.id


def _png(color: str = "orange", size: tuple[int, int] = (300, 200)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, "PNG")
    return buffer.getvalue()


def _upload(
    client: TestClient,
    product_id: int,
    data: bytes,
    *,
    filename: str = "foto.png",
    content_type: str = "image/png",
) -> Response:
    return client.post(
        f"/productos/{product_id}/foto",
        files={"photo": (filename, data, content_type)},
        follow_redirects=False,
    )


def _detail(client: TestClient, product_id: int) -> Node:
    response = client.get(f"/productos/{product_id}")
    assert response.status_code == 200
    return _dom(response.text)


def _photo_src(page: Node) -> str | None:
    """La dirección de la foto del detalle, o None si muestra la imagen genérica."""
    images = page.all(
        lambda n: n.tag == "img" and PHOTO_SRC.fullmatch(n.attrs.get("src") or "") is not None
    )
    assert len(images) <= 1
    return images[0].attrs.get("src") if images else None


def _rows(client: TestClient) -> list[ProductPhoto]:
    with _engine_session(client) as session:
        return list(session.exec(select(ProductPhoto)).all())


@pytest.fixture
def statements(client: TestClient) -> Iterator[list[str]]:
    """Las sentencias SQL que ejecuta la app mientras dura la prueba."""
    app = client.app
    assert isinstance(app, FastAPI)
    recorded: list[str] = []

    def _record(_conn: object, _cursor: object, statement: str, *_args: object) -> None:
        recorded.append(statement)

    event.listen(app.state.engine, "before_cursor_execute", _record)
    yield recorded
    event.remove(app.state.engine, "before_cursor_execute", _record)


# (a) Escenario 1: subir desde el detalle


def test_escenario_1_subir_la_foto_la_muestra_en_el_detalle(client: TestClient) -> None:
    torta = _product(client)

    response = _upload(client, torta, _png())

    assert response.status_code == 303
    assert response.headers["location"] == f"/productos/{torta}"
    page = _detail(client, torta)
    src = _photo_src(page)
    assert src is not None
    (image,) = page.all(lambda n: n.tag == "img" and n.attrs.get("src") == src)
    assert image.attrs.get("alt") == "Torta de chocolate"  # FR-007
    match = PHOTO_SRC.fullmatch(src)
    assert match is not None
    assert match.group(1) == "1"


# (b) El formulario: multipart, solo los tres tipos y sin `capture`


def test_el_formulario_permite_elegir_de_la_galeria_o_tomar_la_foto(client: TestClient) -> None:
    torta = _product(client)

    page = _detail(client, torta)

    forms = page.all(
        lambda n: n.tag == "form" and n.attrs.get("action") == f"/productos/{torta}/foto"
    )
    assert len(forms) == 1, "el detalle no tiene el formulario de la foto"
    (form,) = forms
    assert (form.attrs.get("method") or "").lower() == "post"
    assert form.attrs.get("enctype") == "multipart/form-data"
    (field,) = form.all(lambda n: n.tag == "input" and n.attrs.get("type") == "file")
    assert field.attrs.get("name") == "photo"
    assert field.attrs.get("accept") == "image/jpeg,image/png,image/webp"
    assert "capture" not in field.attrs  # con `capture` el celular solo ofrecería la cámara
    assert "required" in field.attrs
    assert form.button_names() & {"Subir foto", "Cambiar foto"}


def test_quitar_foto_solo_aparece_con_foto(client: TestClient) -> None:
    torta = _product(client)

    def _remove_forms() -> list[Node]:
        return _detail(client, torta).all(
            lambda n: (
                n.tag == "form" and n.attrs.get("action") == f"/productos/{torta}/foto/eliminar"
            )
        )

    assert _remove_forms() == []
    _upload(client, torta, _png())
    (form,) = _remove_forms()
    assert "Quitar foto" in form.button_names()


# (c) Ver la foto: pública, WebP, inmutable y sin adivinar el tipo


def test_la_foto_se_ve_sin_sesion_con_sus_cabeceras(
    client: TestClient, anonymous_client: TestClient
) -> None:
    torta = _product(client)
    _upload(client, torta, _png())
    src = _photo_src(_detail(client, torta))
    assert src is not None

    response = anonymous_client.get(src)

    assert response.status_code == 200
    assert response.headers["content-type"] == "image/webp"
    assert response.headers["cache-control"] == IMMUTABLE
    assert response.headers["x-content-type-options"] == "nosniff"
    (row,) = _rows(client)
    assert response.content == row.content


# (d) Escenario 2: la foto nueva tiene otra dirección y la anterior ya no existe


def test_escenario_2_reemplazar_cambia_la_direccion_y_la_anterior_responde_404(
    client: TestClient,
) -> None:
    torta = _product(client)
    _upload(client, torta, _png("orange"))
    old = _photo_src(_detail(client, torta))

    _upload(client, torta, _png("purple"))

    new = _photo_src(_detail(client, torta))
    assert old is not None
    assert new is not None
    assert new != old
    assert client.get(old).status_code == 404
    assert client.get(new).status_code == 200


def test_quitar_la_foto_vuelve_a_la_imagen_generica(client: TestClient) -> None:
    torta = _product(client)
    _upload(client, torta, _png())
    src = _photo_src(_detail(client, torta))
    assert src is not None

    response = client.post(f"/productos/{torta}/foto/eliminar", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == f"/productos/{torta}"
    assert _photo_src(_detail(client, torta)) is None
    assert client.get(src).status_code == 404


# (e) Escenario 3: un archivo rechazado muestra qué hacer y conserva la foto anterior


def _huge_png() -> bytes:
    buffer = io.BytesIO()
    Image.new("1", (8000, 5100)).save(buffer, "PNG")  # 40,8 megapíxeles
    return buffer.getvalue()


@pytest.mark.parametrize(
    ("data", "filename", "message"),
    [
        pytest.param(b"Esto es un texto.\n" * 50, "torta.png", PHOTO_INVALID_MESSAGE, id="texto"),
        pytest.param(_huge_png(), "enorme.png", PHOTO_TOO_MANY_PIXELS_MESSAGE, id="40_megapixeles"),
    ],
)
def test_escenario_3_un_archivo_invalido_responde_422_y_conserva_la_foto(
    client: TestClient, data: bytes, filename: str, message: str
) -> None:
    torta = _product(client)
    _upload(client, torta, _png())
    before = _photo_src(_detail(client, torta))

    response = _upload(client, torta, data, filename=filename)

    assert response.status_code == 422
    assert message in _alert(response).text()
    assert _photo_src(_dom(response.text)) == before
    assert _photo_src(_detail(client, torta)) == before


# (f) y (f2) Los 10 MB: antes de procesar el formulario y después, con el tamaño real


def _refuse_form(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _no_form(self: Request, **_kwargs: object) -> None:
        raise AssertionError("el formulario no debe procesarse")

    monkeypatch.setattr(Request, "form", _no_form)


def test_sin_content_length_responde_413_sin_procesar_el_formulario(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    torta = _product(client)
    _upload(client, torta, _png())
    before = _photo_src(_detail(client, torta))
    _refuse_form(monkeypatch)

    def _chunks() -> Iterator[bytes]:  # un cuerpo por partes: Transfer-Encoding: chunked
        yield b"--limite\r\n"
        yield b'Content-Disposition: form-data; name="photo"; filename="a.png"\r\n\r\n'
        yield _png()
        yield b"\r\n--limite--\r\n"

    response = client.post(
        f"/productos/{torta}/foto",
        content=_chunks(),
        headers={"content-type": "multipart/form-data; boundary=limite"},
        follow_redirects=False,
    )

    assert "content-length" not in response.request.headers
    assert response.status_code == 413
    assert PHOTO_TOO_LARGE_MESSAGE in _alert(response).text()
    monkeypatch.undo()
    assert _photo_src(_detail(client, torta)) == before


def test_un_envio_de_mas_de_10_mb_y_el_margen_responde_413_sin_procesar_el_formulario(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    torta = _product(client)
    _upload(client, torta, _png())
    before = _photo_src(_detail(client, torta))
    _refuse_form(monkeypatch)

    response = _upload(client, torta, b"\0" * (MAX_UPLOAD_BYTES + MULTIPART_MARGIN))

    assert int(response.request.headers["content-length"]) > MAX_UPLOAD_BYTES + MULTIPART_MARGIN
    assert response.status_code == 413
    assert PHOTO_TOO_LARGE_MESSAGE in _alert(response).text()
    monkeypatch.undo()
    assert _photo_src(_detail(client, torta)) == before


def test_un_archivo_de_mas_de_10_mb_que_cabe_en_el_margen_responde_413(
    client: TestClient,
) -> None:
    torta = _product(client)
    _upload(client, torta, _png())
    before = _photo_src(_detail(client, torta))

    response = _upload(client, torta, b"\0" * (MAX_UPLOAD_BYTES + 1))

    assert int(response.request.headers["content-length"]) <= MAX_UPLOAD_BYTES + MULTIPART_MARGIN
    assert response.status_code == 413
    assert PHOTO_TOO_LARGE_MESSAGE in _alert(response).text()
    assert _photo_src(_detail(client, torta)) == before


# (g) FR-021: lo de otro negocio, lo inexistente y lo mal formado responden 404


def test_fr021_una_llave_con_otro_negocio_o_inexistente_responde_404(client: TestClient) -> None:
    with _engine_session(client) as session:
        other = add_business(session, "Panadería del barrio")
    torta = _product(client)
    _upload(client, torta, _png())
    src = _photo_src(_detail(client, torta))
    assert src is not None
    key = src.rsplit("/", 1)[1]

    assert client.get(f"/fotos/{other}/{key}").status_code == 404  # la llave, con otro negocio
    assert client.get(f"/fotos/1/{'x' * 22}").status_code == 404  # inexistente
    assert client.get(src).status_code == 200


@pytest.mark.parametrize(
    "key",
    ["abc", "x" * 21, "x" * 23, "x" * 21 + ".", "x" * 21 + "%"],
    ids=["corta", "21", "23", "punto", "porcentaje"],
)
def test_una_llave_mal_formada_responde_404_sin_consultar_la_base(
    client: TestClient, statements: list[str], key: str
) -> None:
    statements.clear()

    response = client.get(f"/fotos/1/{key}")

    assert response.status_code == 404
    assert [s for s in statements if "product_photo" in s] == []


def test_fr021_no_se_sube_ni_se_quita_la_foto_de_un_producto_ajeno(client: TestClient) -> None:
    with _engine_session(client) as session:
        other = add_business(session, "Panadería del barrio")
    pandebono = _product(client, "Pandebono", business_id=other)
    with _engine_session(client) as session:
        key = set_photo(session, pandebono, io.BytesIO(_png()), business_id=other, now=NOW)

    uploaded = _upload(client, pandebono, _png("purple"))
    removed = client.post(f"/productos/{pandebono}/foto/eliminar", follow_redirects=False)

    assert (uploaded.status_code, removed.status_code) == (404, 404)
    assert [(row.photo_key, row.business_id) for row in _rows(client)] == [(key, other)]


# (h) RD-2: subir y quitar exigen la sesión del dueño


def test_subir_y_quitar_la_foto_exigen_sesion(
    client: TestClient, anonymous_client: TestClient
) -> None:
    """Regresión: pasaba desde el esqueleto. Sensibilidad verificada por mutación el 2026-12-26:
    con `"/productos/"` en `PUBLIC_PREFIXES` (`app/security.py`), falla con
    «/productos/1/foto, assert 422 == 303».
    """
    torta = _product(client)

    for path in (f"/productos/{torta}/foto", f"/productos/{torta}/foto/eliminar"):
        response = anonymous_client.post(path, follow_redirects=False)
        assert response.status_code == 303, path
        assert response.headers["location"].startswith("/login")
    assert _rows(client) == []


def test_un_formulario_sin_el_archivo_responde_422(client: TestClient) -> None:
    """Regresión de C4 (la rama sin el campo `photo`): pasaba desde el verde de C4. Sensibilidad
    verificada por mutación el 2026-12-26: respondiendo con el mensaje de «demasiado pesado» en esa
    rama, falla con `assert 413 == 422`.
    """
    torta = _product(client)

    response = client.post(
        f"/productos/{torta}/foto",
        files={"otro": ("nada.png", _png(), "image/png")},
        follow_redirects=False,
    )

    assert response.status_code == 422
    assert PHOTO_INVALID_MESSAGE in _alert(response).text()
    assert _rows(client) == []
