"""La foto pública de un producto (PED-118, parte C; ADR 0008, research R14 e).

`GET /fotos/{business_id}/{photo_key}` es público (RD-2: ver una foto) y se busca por negocio y
llave: una llave con otro negocio, inexistente o mal formada responde 404. Subir y quitar viven
en `/productos/…`, que exige la sesión del dueño.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import Response
from sqlmodel import Session

from app.db import get_session
from app.services import photos

PHOTO_NOT_FOUND_MESSAGE = "La foto no existe"
# Una foto nueva tiene otra llave, así que la dirección nunca cambia de contenido (escenario 2).
IMMUTABLE = "public, max-age=31536000, immutable"

router = APIRouter(prefix="/fotos", tags=["fotos"])

SessionDep = Annotated[Session, Depends(get_session)]


@router.get(
    "/{business_id:int}/{photo_key}",
    response_class=Response,
    responses={status.HTTP_404_NOT_FOUND: {"description": PHOTO_NOT_FOUND_MESSAGE}},
)
def show_photo(session: SessionDep, business_id: int, photo_key: str) -> Response:
    """La foto en WebP, inmutable: una foto nueva tiene otra llave (escenario 2)."""
    try:
        photo = photos.get_photo(session, photo_key, business_id=business_id)
    except photos.PhotoNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, PHOTO_NOT_FOUND_MESSAGE) from error
    return Response(
        photo.content,
        media_type=photo.media_type,
        headers={"Cache-Control": IMMUTABLE, "X-Content-Type-Options": "nosniff"},
    )
