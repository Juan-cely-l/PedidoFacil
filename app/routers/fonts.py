"""La fuente Figtree, servida por la propia aplicación (PED-118, parte C; research R15 i).

Una sola ruta pública exacta, en `PUBLIC_PATHS`: un archivo woff2 variable (pesos 300 a 900) con
licencia SIL Open Font License 1.1. Su licencia y su origen están junto al archivo, en
`app/static/fuentes/`. Servirla desde el mismo origen evita un servicio nuevo y que un tercero vea
cada visita.
"""

from functools import cache
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import Response

FIGTREE_FILE = "figtree-latin-wght-normal.woff2"
FIGTREE_PATH = f"/fuentes/{FIGTREE_FILE}"
FONTS_DIR = Path(__file__).resolve().parents[1] / "static" / "fuentes"
IMMUTABLE = "public, max-age=31536000, immutable"

router = APIRouter(prefix="/fuentes", tags=["fuentes"])


@router.get(f"/{FIGTREE_FILE}")
def figtree() -> Response:
    """El woff2 de Figtree, inmutable: un cambio de archivo cambia su nombre."""
    return Response(_figtree_bytes(), media_type="font/woff2", headers={"Cache-Control": IMMUTABLE})


@cache
def _figtree_bytes() -> bytes:
    """Se lee una sola vez: el archivo no cambia mientras corre la aplicación."""
    return (FONTS_DIR / FIGTREE_FILE).read_bytes()
