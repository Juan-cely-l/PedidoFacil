"""Páginas públicas del catálogo: elegir y pedir con el enlace del chat (PED-118, HU-25).

Contrato: specs/007-catalogo-con-fotos/contracts/catalog-pages.md. Muestra y recibe; no calcula
precios, no numera y no lee repositorios (research R3). La selección vive en la dirección
(`?s=7:3x2`) y cada toque es un `GET` con una operación (`op`) sobre el formulario compartido
`#seleccion` (research R4). Sin sesión: el enlace es la única credencial (research R8), y el
negocio sale del enlace, nunca del puente (FR-021).
"""

import datetime
from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Header, Query, Request, status
from fastapi.responses import RedirectResponse, Response
from sqlmodel import Session

from app.db import get_session
from app.services.catalog_links import resolve_link
from app.services.catalog_orders import (
    CatalogSelection,
    CatalogView,
    apply_operation,
    catalog_view,
    parse_selection,
    selection_values,
)
from app.templating import templates

router = APIRouter(tags=["catálogo"])

SessionDep = Annotated[Session, Depends(get_session)]


def _page_url(token: str, selection: CatalogSelection) -> str:
    """La dirección canónica del catálogo: solo la selección, sin la operación."""
    query = urlencode({"s": selection_values(selection)}, doseq=True)
    return f"/pedir/{token}" + (f"?{query}" if query else "")


def _context(token: str, view: CatalogView) -> dict[str, object]:
    query = urlencode({"s": selection_values(view.selection)}, doseq=True)
    return {
        "token": token,
        "view": view,
        "values": selection_values(view.selection),
        "order_url": f"/pedir/{token}/pedido?{query}",
    }


@router.get("/pedir/{token}")
def catalog_page(  # noqa: PLR0913, PLR0917  (dependencias de FastAPI)
    request: Request,
    token: str,
    session: SessionDep,
    s: Annotated[list[str] | None, Query()] = None,
    op: str | None = None,
    hx_request: Annotated[str | None, Header()] = None,
) -> Response:
    """El catálogo del enlace con la selección de la dirección; con `op`, un toque."""
    link = resolve_link(session, token, now=datetime.datetime.now(datetime.UTC))
    if link is None:
        return templates.TemplateResponse(
            request, "catalog_page/invalid.html", status_code=status.HTTP_404_NOT_FOUND
        )
    selection = parse_selection(s or [])
    if op is None:
        view = catalog_view(session, selection, business_id=link.business_id)
        return templates.TemplateResponse(
            request, "catalog_page/catalog.html", _context(token, view)
        )
    selection, product_id = apply_operation(session, selection, op, business_id=link.business_id)
    url = _page_url(token, selection)
    if hx_request is None:
        anchor = f"#p-{product_id}" if product_id is not None else ""
        return RedirectResponse(url + anchor, status_code=status.HTTP_303_SEE_OTHER)
    view = catalog_view(session, selection, business_id=link.business_id)
    products = [product for product in view.products if product.product_id == product_id]
    return templates.TemplateResponse(
        request,
        "catalog_page/tap.html",
        {**_context(token, view), "products": products},
        headers={"HX-Push-Url": url},
    )


@router.get("/pedir/{token}/pedido")
def order_summary(token: str) -> Response:
    """El resumen con la entrega opcional y «Pedir cotización» (escenario 5)."""
    raise NotImplementedError


@router.post("/pedir/{token}/pedido")
def place_order(token: str) -> Response:
    """Guarda la cotización y redirige a la confirmación (escenarios 6 y 7)."""
    raise NotImplementedError


@router.get("/pedir/{token}/listo/{order_key}")
def order_done(token: str, order_key: str) -> Response:
    """La confirmación: el mismo resumen que llegó al chat (SC-004)."""
    raise NotImplementedError
