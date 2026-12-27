"""Fotos de los productos: reducir, guardar, reemplazar, quitar y leer (PED-118, parte C).

Contrato en specs/007-catalogo-con-fotos/research.md (R14) y ADR 0008. El tipo real del archivo lo
decide Pillow con solo tres decodificadores (JPEG, PNG y WebP), nunca la extensión. Lo guardado es
un WebP de 150 KB como máximo, derecho y sin metadatos (FR-017, escenario 5).

No importa FastAPI, Starlette, Jinja2, `app.config` ni `app.db`.
"""

import datetime
import io
import os
import warnings
from dataclasses import dataclass
from typing import BinaryIO

from PIL import Image, ImageOps
from sqlmodel import Session

MAX_UPLOAD_BYTES = 10_000_000  # FR-017: 10 MB
MAX_PHOTO_BYTES = 150_000  # FR-017: 150 KB
MAX_PIXELS = 40_000_000  # research R14: 40 megapíxeles, por los 512 MB de Render gratuito
PHOTO_MEDIA_TYPE = "image/webp"
# Lado mayor y calidad de cada paso; se guarda el primero que cabe en MAX_PHOTO_BYTES.
REDUCTION_STEPS: tuple[tuple[int, int], ...] = (
    (800, 80),
    (800, 65),
    (640, 65),
    (512, 60),
    (384, 55),
    (256, 50),
)
MAX_SIDE = REDUCTION_STEPS[0][0]
# Solo estos decodificadores: un TIFF, un PSD o un GIF nunca llegan a los suyos (research R14 a).
_ACCEPTED_FORMATS = ("JPEG", "PNG", "WEBP")


class InvalidPhotoError(Exception):
    """El archivo no es una foto JPEG, PNG o WebP que se pueda reducir."""


class PhotoTooLargeError(Exception):
    """El archivo pesa más de 10 MB."""


class PhotoTooManyPixelsError(Exception):
    """La foto tiene más de 40 megapíxeles."""


class PhotoNotFoundError(Exception):
    """No hay foto con esa llave en el negocio."""


@dataclass(frozen=True)
class StoredPhoto:
    """Lo que se sirve en `/fotos/{negocio}/{llave}`."""

    content: bytes
    media_type: str


def set_photo(
    session: Session,
    product_id: int,
    file: BinaryIO,
    *,
    business_id: int,
    now: datetime.datetime,
) -> str:
    """Guarda o reemplaza la foto del producto y devuelve su llave nueva (escenarios 1 y 2).

    Un archivo inválido no cambia nada: la foto anterior se conserva (escenario 3).
    """
    raise NotImplementedError


def remove_photo(session: Session, product_id: int, *, business_id: int) -> None:
    """Quita la foto del producto, si tiene; el catálogo vuelve a la imagen genérica."""
    raise NotImplementedError


def get_photo(session: Session, photo_key: str, *, business_id: int) -> StoredPhoto:
    """La foto del negocio con esa llave; la de otro negocio responde como inexistente."""
    raise NotImplementedError


def photo_keys(session: Session, *, business_id: int) -> dict[int, str]:
    """`{product_id: photo_key}` del negocio, sin cargar el contenido (ADR 0008)."""
    raise NotImplementedError


def reduce_photo(file: BinaryIO, *, max_bytes: int = MAX_PHOTO_BYTES) -> bytes:
    """El WebP derecho, sin metadatos y de `max_bytes` como máximo, o el error del archivo.

    El orden protege la memoria: primero el peso, sin abrir el archivo; después los píxeles, con lo
    que `Image.open` lee de la cabecera; y recién entonces se decodifica, los JPEG ya reducidos.
    """
    if _size(file) > MAX_UPLOAD_BYTES:
        raise PhotoTooLargeError
    image = _open_header(file)
    width, height = image.size
    if width * height > MAX_PIXELS:
        raise PhotoTooManyPixelsError
    if image.format == "JPEG":
        image.draft("RGB", (MAX_SIDE, MAX_SIDE))
    try:
        image.load()
    except OSError as error:  # un archivo cortado o dañado
        raise InvalidPhotoError from error
    upright = ImageOps.exif_transpose(image)
    has_alpha = upright.mode in {"RGBA", "LA", "PA"} or "transparency" in upright.info
    return _smallest_webp(upright.convert("RGBA" if has_alpha else "RGB"), max_bytes)


def _size(file: BinaryIO) -> int:
    file.seek(0, os.SEEK_END)
    size = file.tell()
    file.seek(0)
    return size


def _open_header(file: BinaryIO) -> Image.Image:
    """Identifica el archivo con los tres formatos admitidos; los píxeles todavía no se leen."""
    try:
        with warnings.catch_warnings():
            # El tope propio de 40 megapíxeles es más bajo que el aviso de Pillow.
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            return Image.open(file, formats=_ACCEPTED_FORMATS)
    except Image.DecompressionBombError as error:
        raise PhotoTooManyPixelsError from error
    except OSError as error:  # incluye UnidentifiedImageError: no es JPEG, PNG ni WebP
        raise InvalidPhotoError from error


def _smallest_webp(image: Image.Image, max_bytes: int) -> bytes:
    """El primer paso que cabe en `max_bytes`; sin `exif`, `icc_profile` ni `xmp` (R14 c)."""
    for side, quality in REDUCTION_STEPS:
        step = image.copy()
        step.thumbnail((side, side))
        buffer = io.BytesIO()
        step.save(buffer, "WEBP", quality=quality)
        if buffer.tell() <= max_bytes:
            return buffer.getvalue()
    raise InvalidPhotoError
