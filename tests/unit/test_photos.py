"""Fotos de los productos (PED-118, parte C; FR-016, FR-017, FR-021, escenarios 2, 3, 5 y 6).

Ciclo C2: reducir la foto (research R14 c). Ciclo C3: guardar, reemplazar, quitar y leer, en
SQLite en memoria. Cada archivo se genera en la prueba; ninguna es una foto real. La
función no recibe el nombre del archivo: el tipo lo decide el contenido.
"""

import datetime
import io
import os
import re
from collections.abc import Callable
from typing import Any

import pytest
from PIL import Image, ImageFile, JpegImagePlugin
from sqlalchemy import event
from sqlmodel import Session, select

from app.models.catalog import ProductInput
from app.models.photo import ProductPhoto
from app.services import catalog
from app.services.catalog import ProductNotFoundError
from app.services.photos import (
    MAX_PHOTO_BYTES,
    MAX_SIDE,
    MAX_UPLOAD_BYTES,
    PHOTO_MEDIA_TYPE,
    REDUCTION_STEPS,
    InvalidPhotoError,
    PhotoNotFoundError,
    PhotoTooLargeError,
    PhotoTooManyPixelsError,
    get_photo,
    photo_keys,
    reduce_photo,
    remove_photo,
    set_photo,
)
from tests.doubles import add_business

GPS_IFD = 0x8825
ORIENTATION = 0x0112
ROTATE_90_CW = 6  # EXIF: hay que girarla 90° a la derecha para verla derecha
RED = (220, 20, 20)


def _file(data: bytes, name: str) -> io.BytesIO:
    """Un archivo en memoria con nombre, como lo dejaría el formulario."""
    file = io.BytesIO(data)
    file.name = name
    return file


def _encode(image: Image.Image, fmt: str, **params: Any) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, fmt, **params)
    return buffer.getvalue()


def _open(data: bytes) -> Image.Image:
    image = Image.open(io.BytesIO(data))
    image.load()
    return image


def _is_webp(data: bytes) -> bool:
    return data[:4] == b"RIFF" and data[8:12] == b"WEBP"


# (a) y (b) El tipo real, no la extensión


def test_un_png_con_nombre_jpg_se_acepta_por_su_contenido_y_sale_webp() -> None:
    png = _encode(Image.new("RGB", (300, 200), "orange"), "PNG")

    result = reduce_photo(_file(png, "torta.jpg"))

    assert _is_webp(result)
    assert _open(result).format == "WEBP"


@pytest.mark.parametrize(
    ("data", "name"),
    [
        pytest.param(b"Hola, esto es un texto y no una foto.\n" * 20, "torta.png", id="texto"),
        pytest.param(_encode(Image.new("RGB", (40, 40), "blue"), "GIF"), "torta.gif", id="gif"),
        pytest.param(_encode(Image.new("RGB", (40, 40), "blue"), "BMP"), "torta.png", id="bmp"),
    ],
)
def test_lo_que_no_es_jpeg_png_ni_webp_se_rechaza(data: bytes, name: str) -> None:
    with pytest.raises(InvalidPhotoError):
        reduce_photo(_file(data, name))


# (c) Más de 10 MB, sin decodificarlo


def test_un_archivo_de_mas_de_10_mb_se_rechaza_sin_abrirlo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    opened: list[object] = []
    monkeypatch.setattr(Image, "open", lambda *args, **_kwargs: opened.append(args))

    with pytest.raises(PhotoTooLargeError):
        reduce_photo(_file(b"\0" * (MAX_UPLOAD_BYTES + 1), "grande.jpg"))

    assert opened == []


def test_10_mb_justos_no_son_demasiado_pesados() -> None:
    """El límite es «hasta 10 MB»: con 10 000 000 bytes el rechazo es por el contenido."""
    with pytest.raises(InvalidPhotoError):
        reduce_photo(_file(b"\0" * MAX_UPLOAD_BYTES, "justa.jpg"))


# (d) Más de 40 megapíxeles, revisado con la cabecera antes de load()


def test_una_imagen_de_mas_de_40_megapixeles_se_rechaza_antes_de_leer_sus_pixeles(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1 bit por píxel: 8000 por 5100 son 40,8 megapíxeles en unos 5 MB de memoria y un PNG chico.
    huge = _encode(Image.new("1", (8000, 5100)), "PNG")
    assert len(huge) < MAX_UPLOAD_BYTES

    def _no_load(self: ImageFile.ImageFile) -> None:
        raise AssertionError("load() no debe llamarse")

    monkeypatch.setattr(ImageFile.ImageFile, "load", _no_load)

    with pytest.raises(PhotoTooManyPixelsError):
        reduce_photo(_file(huge, "enorme.png"))


# (e) Escenario 5: derecha y sin datos ocultos


def _phone_jpeg() -> bytes:
    """Una foto «de celular» acostada, con orientación 6, ubicación en el EXIF y perfil ICC."""
    image = Image.new("RGB", (400, 200), "white")
    image.paste(RED, (0, 0, 60, 60))  # marca arriba a la izquierda, tal como se guardó
    exif = Image.Exif()
    exif[ORIENTATION] = ROTATE_90_CW
    exif[GPS_IFD] = {1: "N", 2: (4.0, 36.0, 0.0), 3: "W", 4: (74.0, 4.0, 0.0)}
    return _encode(image, "JPEG", exif=exif.tobytes(), icc_profile=b"\0" * 128, quality=95)


def test_escenario_5_la_foto_sale_derecha_y_sin_exif_ni_ubicacion_ni_icc() -> None:
    original = _open(_phone_jpeg())
    assert GPS_IFD in original.getexif()  # cordura: la foto trae ubicación
    assert "icc_profile" in original.info

    result = _open(reduce_photo(_file(_phone_jpeg(), "IMG_0001.jpg")))

    assert result.size == (200, 400)  # girada: de acostada a parada
    # Girar 90° a la derecha lleva la esquina de arriba a la izquierda a la de arriba a la derecha.
    red, green, blue = result.convert("RGB").getpixel((190, 10))  # type: ignore[misc]
    assert red > 180
    assert green < 80
    assert blue < 80
    assert not {"exif", "icc_profile", "xmp"} & set(result.info)
    assert dict(result.getexif()) == {}


# (f) y (g) Hasta 150 KB, bajando por pasos


def _noise(side: int) -> Image.Image:
    return Image.frombytes("RGB", (side, side), os.urandom(side * side * 3))


def test_una_foto_que_no_cabe_a_la_primera_baja_por_pasos_hasta_150_kb() -> None:
    noise = _noise(1600)
    side, quality = REDUCTION_STEPS[0]
    first = noise.copy()
    first.thumbnail((side, side))
    assert len(_encode(first, "WEBP", quality=quality)) > MAX_PHOTO_BYTES  # no cabe a la primera

    result = reduce_photo(_file(_encode(noise, "PNG"), "ruido.png"))

    assert len(result) <= MAX_PHOTO_BYTES
    assert max(_open(result).size) <= MAX_SIDE


def test_si_ningun_paso_cabe_se_rechaza() -> None:
    png = _encode(Image.new("RGB", (300, 200), "orange"), "PNG")

    with pytest.raises(InvalidPhotoError):
        reduce_photo(_file(png, "torta.png"), max_bytes=10)


# (h) Un archivo dañado es un archivo inválido, no un error de Pillow


def test_un_jpeg_cortado_se_rechaza_como_invalido() -> None:
    jpeg = _encode(_noise(300), "JPEG", quality=90)

    with pytest.raises(InvalidPhotoError):
        reduce_photo(_file(jpeg[: len(jpeg) // 2], "cortada.jpg"))


# (i) La transparencia se conserva


def test_un_png_con_transparencia_la_conserva_en_el_webp() -> None:
    image = Image.new("RGBA", (200, 200), (255, 140, 0, 255))
    image.paste((0, 0, 0, 0), (0, 0, 50, 50))

    result = _open(reduce_photo(_file(_encode(image, "PNG"), "logo.png")))

    assert result.mode == "RGBA"
    assert result.getpixel((10, 10))[3] == 0  # type: ignore[index]
    assert result.getpixel((150, 150))[3] == 255  # type: ignore[index]


# (j) Los JPEG se decodifican ya reducidos con draft()


def test_un_jpeg_grande_se_decodifica_reducido_con_draft(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str | None, tuple[int, int] | None]] = []
    original: Callable[..., Any] = JpegImagePlugin.JpegImageFile.draft

    def _spy(self: JpegImagePlugin.JpegImageFile, mode: str | None, size: Any) -> Any:
        calls.append((mode, size))
        return original(self, mode, size)

    monkeypatch.setattr(JpegImagePlugin.JpegImageFile, "draft", _spy)
    jpeg = _encode(Image.new("RGB", (4000, 3000), "orange"), "JPEG", quality=85)

    result = _open(reduce_photo(_file(jpeg, "grande.jpg")))

    assert calls == [("RGB", (MAX_SIDE, MAX_SIDE))]
    assert max(result.size) <= MAX_SIDE


# (k) Por encima del límite de Pillow, Image.open ya falla: sigue siendo «demasiados píxeles»


def test_una_imagen_que_pillow_rechaza_al_abrirla_sale_como_demasiados_pixeles() -> None:
    # 20000 por 10000 son 200 megapíxeles: más del doble de MAX_IMAGE_PIXELS, así que
    # Image.open lanza DecompressionBombError antes de la revisión propia.
    size = (20000, 10000)
    pixels = size[0] * size[1]
    assert pixels > 2 * (Image.MAX_IMAGE_PIXELS or 0)  # cordura: Pillow la rechaza al abrirla
    bomb = _encode(Image.new("1", size), "PNG")

    with pytest.raises(PhotoTooManyPixelsError):
        reduce_photo(_file(bomb, "bomba.png"))


# (l) De una animación se guarda solo el primer cuadro


def _animation(fmt: str) -> bytes:
    frames = [Image.new("RGB", (120, 80), color) for color in ("red", "green", "blue")]
    return _encode(frames[0], fmt, save_all=True, append_images=frames[1:], duration=100)


@pytest.mark.parametrize("fmt", ["PNG", "WEBP"], ids=["apng", "webp_animado"])
def test_de_una_animacion_se_guarda_un_webp_fijo_con_el_primer_cuadro(fmt: str) -> None:
    animated = _animation(fmt)
    assert getattr(Image.open(io.BytesIO(animated)), "n_frames", 1) == 3  # cordura

    result = _open(reduce_photo(_file(animated, "animada")))

    assert getattr(result, "n_frames", 1) == 1
    red, green, blue = result.convert("RGB").getpixel((60, 40))  # type: ignore[misc]
    assert red > 180
    assert green < 80
    assert blue < 80


# (m) Otros modos de color: CMYK pasa a RGB, y una paleta con transparencia a RGBA


def test_un_jpeg_en_cmyk_se_guarda_en_rgb() -> None:
    cmyk = _encode(Image.new("CMYK", (200, 120), (0, 100, 200, 0)), "JPEG", quality=90)
    assert _open(cmyk).mode == "CMYK"  # cordura

    result = _open(reduce_photo(_file(cmyk, "imprenta.jpg")))

    assert result.mode == "RGB"


def test_un_png_con_paleta_y_transparencia_se_guarda_en_rgba() -> None:
    image = Image.new("P", (120, 120), 1)
    image.putpalette([0, 0, 0, 255, 140, 0] + [0] * (254 * 3))
    image.paste(0, (0, 0, 40, 40))
    palette_png = _encode(image, "PNG", transparency=0)
    assert _open(palette_png).mode == "P"  # cordura

    result = _open(reduce_photo(_file(palette_png, "logo.png")))

    assert result.mode == "RGBA"
    assert result.getpixel((10, 10))[3] == 0  # type: ignore[index]
    assert result.getpixel((80, 80))[3] == 255  # type: ignore[index]


# ---------------------------------------------------------------------------------------------
# Ciclo C3: guardar, reemplazar, quitar y leer (escenarios 2, 3 y 6; FR-016, FR-021)

NOW = datetime.datetime(2026, 12, 26, 15, 0, tzinfo=datetime.UTC)
PHOTO_KEY = re.compile(r"[A-Za-z0-9_-]{22}")


def _product(session: Session, name: str = "Torta", *, business_id: int = 1) -> int:
    product = catalog.create_product(
        session, ProductInput(name=name, price=45000), business_id=business_id
    )
    assert product.id is not None
    return product.id


def _photo_file(color: str = "orange") -> io.BytesIO:
    return _file(_encode(Image.new("RGB", (300, 200), color), "PNG"), "foto.png")


def _rows(session: Session) -> list[ProductPhoto]:
    session.expire_all()
    return list(session.exec(select(ProductPhoto)).all())


def _set(session: Session, product_id: int, file: io.BytesIO, *, business_id: int = 1) -> str:
    return set_photo(session, product_id, file, business_id=business_id, now=NOW)


def test_guardar_deja_el_webp_reducido_con_una_llave_aleatoria(session: Session) -> None:
    torta = _product(session)

    key = _set(session, torta, _photo_file())

    assert PHOTO_KEY.fullmatch(key)
    (row,) = _rows(session)
    assert (row.product_id, row.business_id, row.photo_key) == (torta, 1, key)
    assert row.media_type == PHOTO_MEDIA_TYPE
    assert _is_webp(row.content)
    stored = get_photo(session, key, business_id=1)
    assert (stored.content, stored.media_type) == (row.content, PHOTO_MEDIA_TYPE)


def test_escenario_2_reemplazar_cambia_la_llave_y_la_anterior_ya_no_existe(
    session: Session,
) -> None:
    torta = _product(session)
    old = _set(session, torta, _photo_file("orange"))

    new = _set(session, torta, _photo_file("purple"))

    assert new != old
    assert [row.photo_key for row in _rows(session)] == [new]  # una sola foto (FR-016)
    with pytest.raises(PhotoNotFoundError):
        get_photo(session, old, business_id=1)
    assert get_photo(session, new, business_id=1).content == _rows(session)[0].content


@pytest.mark.parametrize(
    ("data", "error"),
    [
        pytest.param(b"no es una foto", InvalidPhotoError, id="invalido"),
        pytest.param(b"\0" * (MAX_UPLOAD_BYTES + 1), PhotoTooLargeError, id="demasiado_pesado"),
    ],
)
def test_escenario_3_un_archivo_rechazado_conserva_la_foto_anterior(
    session: Session, data: bytes, error: type[Exception]
) -> None:
    torta = _product(session)
    key = _set(session, torta, _photo_file())
    (before,) = _rows(session)
    content = before.content

    with pytest.raises(error):
        _set(session, torta, _file(data, "otra.jpg"))

    (after,) = _rows(session)
    assert (after.photo_key, after.content) == (key, content)


def test_quitar_la_foto_la_borra_y_quitarla_otra_vez_no_falla(session: Session) -> None:
    torta = _product(session)
    key = _set(session, torta, _photo_file())

    remove_photo(session, torta, business_id=1)
    remove_photo(session, torta, business_id=1)  # ya sin foto: no falla

    assert _rows(session) == []
    with pytest.raises(PhotoNotFoundError):
        get_photo(session, key, business_id=1)


def test_fr021_no_se_sube_ni_se_quita_la_foto_de_un_producto_ajeno(session: Session) -> None:
    other = add_business(session, "Panadería del barrio")
    pandebono = _product(session, "Pandebono", business_id=other)
    key = _set(session, pandebono, _photo_file(), business_id=other)

    with pytest.raises(ProductNotFoundError):
        _set(session, pandebono, _photo_file("purple"), business_id=1)
    with pytest.raises(ProductNotFoundError):
        remove_photo(session, pandebono, business_id=1)

    assert [(row.photo_key, row.business_id) for row in _rows(session)] == [(key, other)]


def test_fr021_la_llave_de_otro_negocio_responde_como_inexistente(session: Session) -> None:
    other = add_business(session, "Panadería del barrio")
    key = _set(session, _product(session, business_id=other), _photo_file(), business_id=other)

    with pytest.raises(PhotoNotFoundError):
        get_photo(session, key, business_id=1)
    with pytest.raises(PhotoNotFoundError):
        get_photo(session, "x" * 22, business_id=1)  # inexistente: lo mismo
    assert get_photo(session, key, business_id=other).media_type == PHOTO_MEDIA_TYPE


def test_las_llaves_del_catalogo_se_leen_sin_el_contenido(session: Session) -> None:
    """ADR 0008: listar el catálogo nunca carga el contenido de las fotos."""
    other = add_business(session, "Panadería del barrio")
    torta, cafe = _product(session, "Torta"), _product(session, "Café")
    torta_key = _set(session, torta, _photo_file())
    _set(
        session, _product(session, "Pandebono", business_id=other), _photo_file(), business_id=other
    )
    statements: list[str] = []

    def _record(_conn: object, _cursor: object, statement: str, *_args: object) -> None:
        statements.append(statement)

    engine = session.get_bind()
    event.listen(engine, "before_cursor_execute", _record)
    try:
        keys = photo_keys(session, business_id=1)
    finally:
        event.remove(engine, "before_cursor_execute", _record)

    assert keys == {torta: torta_key}
    assert cafe not in keys  # sin foto: la imagen genérica
    (statement,) = statements  # una sola consulta
    assert "product_photo" in statement
    assert "content" not in statement


def test_escenario_6_la_foto_vive_en_la_base_y_otra_sesion_la_encuentra(
    session: Session,
) -> None:
    key = _set(session, _product(session), _photo_file())

    with Session(session.get_bind()) as fresh:
        assert get_photo(fresh, key, business_id=1).media_type == PHOTO_MEDIA_TYPE


def test_reemplazar_actualiza_la_misma_fila(session: Session) -> None:
    """Ajuste del autor del 2026-12-26 (research R14 c): reemplazar actualiza la fila, no borra e
    inserta, así que nunca choca con `UNIQUE (product_id, business_id)`.

    Pasaba desde el verde de C3. La foto del café tiene un id mayor: si reemplazar borrara e
    insertara, la torta recibiría un id nuevo, porque SQLite solo reutiliza el id de la última fila
    (con una sola foto, la mutación pasaba). Sensibilidad verificada por mutación el 2026-12-26:
    con `set_photo` borrando la foto anterior e insertando otra, falla con
    `assert {2: 2, 1: 3} == {1: 1, 2: 2}`.
    """
    torta, cafe = _product(session, "Torta"), _product(session, "Café")
    _set(session, torta, _photo_file("orange"))
    _set(session, cafe, _photo_file("brown"))
    ids = {row.product_id: row.id for row in _rows(session)}

    _set(session, torta, _photo_file("purple"))

    assert {row.product_id: row.id for row in _rows(session)} == ids
