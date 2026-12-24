"""Páginas públicas del catálogo: elegir y pedir con el enlace del chat (PED-118, HU-25).

Contrato: specs/007-catalogo-con-fotos/contracts/catalog-pages.md. Muestra y recibe; no calcula
precios, no numera y no lee repositorios (research R3). La selección vive en la dirección
(`?s=7:3x2`, research R4).
"""

from fastapi import APIRouter
from fastapi.responses import Response

router = APIRouter(tags=["catálogo"])


@router.get("/pedir/{token}")
def catalog_page(token: str) -> Response:
    """El catálogo del enlace con la selección de la dirección."""
    raise NotImplementedError
