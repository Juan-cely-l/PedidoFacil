"""Páginas del dueño para las secciones del catálogo (PED-118, parte B; research R13).

Formularios HTML con Post/Redirect/Get, como las páginas de productos. Todas exigen la sesión del
dueño (RD-2) y el negocio sale de `BusinessIdDep`. `{section_id:int}` en la ruta, no solo en el
tipo del parámetro: así `/secciones/orden` nunca se lee como una sección.
"""

from fastapi import APIRouter
from fastapi.responses import Response

router = APIRouter(prefix="/secciones", tags=["secciones"])


@router.get("")
def list_sections() -> Response:
    """Las secciones en orden, con los formularios para crear, renombrar, ordenar y eliminar."""
    raise NotImplementedError


@router.post("")
def create_section() -> Response:
    """Crea una sección al final del orden."""
    raise NotImplementedError


@router.post("/{section_id:int}")
def rename_section(section_id: int) -> Response:
    """Cambia el nombre de una sección."""
    raise NotImplementedError


@router.post("/orden")
def move_section() -> Response:
    """Sube o baja una sección un lugar."""
    raise NotImplementedError


@router.get("/{section_id:int}/eliminar")
def confirm_delete(section_id: int) -> Response:
    """Pide confirmación y dice cuántos productos quedarán sin sección."""
    raise NotImplementedError


@router.post("/{section_id:int}/eliminar")
def delete_section(section_id: int) -> Response:
    """Elimina la sección; sus productos quedan sin sección (escenario 5)."""
    raise NotImplementedError
