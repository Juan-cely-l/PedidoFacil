"""Fotos de los productos: reducir, guardar, reemplazar, quitar y leer (PED-118, parte C).

Contrato en specs/007-catalogo-con-fotos/research.md (R14) y ADR 0008. El tipo real del archivo lo
decide Pillow con solo tres decodificadores (JPEG, PNG y WebP), nunca la extensión. Lo guardado es
un WebP de 150 KB como máximo, derecho y sin metadatos (FR-017, escenario 5).

No importa FastAPI, Starlette, Jinja2, `app.config` ni `app.db`.
"""

from typing import BinaryIO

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


class InvalidPhotoError(Exception):
    """El archivo no es una foto JPEG, PNG o WebP que se pueda reducir."""


class PhotoTooLargeError(Exception):
    """El archivo pesa más de 10 MB."""


class PhotoTooManyPixelsError(Exception):
    """La foto tiene más de 40 megapíxeles."""


def reduce_photo(file: BinaryIO, *, max_bytes: int = MAX_PHOTO_BYTES) -> bytes:
    """El WebP derecho, sin metadatos y de `max_bytes` como máximo, o el error del archivo."""
    raise NotImplementedError
