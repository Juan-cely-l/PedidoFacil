"""La foto pública de un producto (PED-118, parte C; ADR 0008, research R14 e).

`GET /fotos/{business_id}/{photo_key}` es público (RD-2: ver una foto) y se busca por negocio y
llave: una llave con otro negocio, inexistente o mal formada responde 404. Subir y quitar viven
en `/productos/…`, que exige la sesión del dueño.
"""

from fastapi import APIRouter
from fastapi.responses import Response

router = APIRouter(prefix="/fotos", tags=["fotos"])


@router.get("/{business_id:int}/{photo_key}")
def show_photo(business_id: int, photo_key: str) -> Response:
    """La foto en WebP, inmutable: una foto nueva tiene otra llave (escenario 2)."""
    raise NotImplementedError
