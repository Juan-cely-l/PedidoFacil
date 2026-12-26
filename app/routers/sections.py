"""Páginas del dueño para las secciones del catálogo (PED-118, parte B; research R13).

Formularios HTML con Post/Redirect/Get, como las páginas de productos. Todas exigen la sesión del
dueño (RD-2) y el negocio sale de `BusinessIdDep`. `{section_id:int}` en la ruta, no solo en el
tipo del parámetro: así `/secciones/orden` nunca se lee como una sección.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import BaseModel, ValidationError
from sqlmodel import Session

from app.db import get_session
from app.dependencies import BusinessIdDep
from app.models.section import SectionInput
from app.services import sections
from app.templating import templates

SECTION_NOT_FOUND_MESSAGE = "La sección no existe"
UNKNOWN_DIRECTION_MESSAGE = "La dirección debe ser subir o bajar"
DIRECTIONS: tuple[sections.Direction, ...] = ("subir", "bajar")

router = APIRouter(prefix="/secciones", tags=["secciones"])

SessionDep = Annotated[Session, Depends(get_session)]

_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    status.HTTP_409_CONFLICT: {"description": "Nombre repetido o límite de secciones"},
    status.HTTP_422_UNPROCESSABLE_CONTENT: {"description": "Nombre inválido"},
}
_NOT_FOUND: dict[int | str, dict[str, Any]] = {
    status.HTTP_404_NOT_FOUND: {"description": SECTION_NOT_FOUND_MESSAGE}
}


class SectionForm(BaseModel):
    """El nombre tal cual se escribió: se valida con SectionInput y se conserva si hay errores."""

    name: str = ""


class MoveForm(BaseModel):
    """La sección y la dirección como texto: un id no numérico responde 404, no 422."""

    section_id: str = ""
    direction: str = ""


def _parse_section_id(raw: str) -> int | None:
    """El id de un formulario; `None` si está vacío o no es un número de dígitos ASCII."""
    value = raw.strip()
    return int(value) if value.isascii() and value.isdigit() else None


def _not_found() -> HTTPException:
    """Lo de otro negocio responde 404, igual que lo inexistente (FR-021)."""
    return HTTPException(status.HTTP_404_NOT_FOUND, SECTION_NOT_FOUND_MESSAGE)


def _list_page(
    request: Request,
    session: Session,
    business_id: int,
    rejected: dict[str, Any] | None = None,
    status_code: int = status.HTTP_200_OK,
) -> HTMLResponse:
    """La lista; `rejected` trae el formulario rechazado (`target`: «crear» o el id de la
    sección), lo escrito y su mensaje, para volver a mostrarlos junto al campo."""
    return templates.TemplateResponse(
        request,
        "sections/list.html",
        {
            "sections": sections.list_sections(session, business_id=business_id),
            "rejected": rejected or {"target": None, "name": "", "error": ""},
        },
        status_code=status_code,
    )


def _to_list(request: Request) -> RedirectResponse:
    return RedirectResponse(
        request.app.url_path_for("list_sections"), status_code=status.HTTP_303_SEE_OTHER
    )


def _validation_message(error: ValidationError) -> str:
    return str(error.errors()[0]["msg"])


@router.get("", response_class=HTMLResponse)
def list_sections(
    request: Request, session: SessionDep, business_id: BusinessIdDep
) -> HTMLResponse:
    """Las secciones en orden, con los formularios para crear, renombrar, ordenar y eliminar."""
    return _list_page(request, session, business_id)


@router.post(
    "",
    response_class=HTMLResponse,
    status_code=status.HTTP_303_SEE_OTHER,
    responses=_ERROR_RESPONSES,
)
def create_section(
    request: Request,
    session: SessionDep,
    business_id: BusinessIdDep,
    submitted: Annotated[SectionForm, Form()],
) -> Response:
    """Crea una sección al final del orden."""
    name = submitted.name
    try:
        data = SectionInput(name=name)
    except ValidationError as error:
        return _list_page(
            request,
            session,
            business_id,
            {"target": "crear", "name": name, "error": _validation_message(error)},
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    try:
        sections.create_section(session, data, business_id=business_id)
    except sections.DuplicateSectionError:
        message = sections.DUPLICATE_SECTION_MESSAGE
    except sections.SectionLimitError:
        message = sections.SECTION_LIMIT_MESSAGE
    else:
        return _to_list(request)
    return _list_page(
        request,
        session,
        business_id,
        {"target": "crear", "name": name, "error": message},
        status_code=status.HTTP_409_CONFLICT,
    )


@router.post(
    "/{section_id:int}",
    response_class=HTMLResponse,
    status_code=status.HTTP_303_SEE_OTHER,
    responses={**_ERROR_RESPONSES, **_NOT_FOUND},
)
def rename_section(
    request: Request,
    session: SessionDep,
    business_id: BusinessIdDep,
    section_id: int,
    submitted: Annotated[SectionForm, Form()],
) -> Response:
    """Cambia el nombre de una sección."""
    name = submitted.name
    try:
        sections.get_section(session, section_id, business_id=business_id)
    except sections.SectionNotFoundError as error:
        raise _not_found() from error
    try:
        data = SectionInput(name=name)
    except ValidationError as error:
        message = _validation_message(error)
        status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    else:
        try:
            sections.rename_section(session, section_id, data, business_id=business_id)
        except sections.DuplicateSectionError:
            message = sections.DUPLICATE_SECTION_MESSAGE
            status_code = status.HTTP_409_CONFLICT
        else:
            return _to_list(request)
    return _list_page(
        request,
        session,
        business_id,
        {"target": section_id, "name": name, "error": message},
        status_code=status_code,
    )


@router.post(
    "/orden",
    status_code=status.HTTP_303_SEE_OTHER,
    responses={
        **_NOT_FOUND,
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"description": UNKNOWN_DIRECTION_MESSAGE},
    },
)
def move_section(
    request: Request,
    session: SessionDep,
    business_id: BusinessIdDep,
    submitted: Annotated[MoveForm, Form()],
) -> Response:
    """Sube o baja una sección un lugar."""
    section_id = _parse_section_id(submitted.section_id)
    if section_id is None:
        raise _not_found()
    direction = next((d for d in DIRECTIONS if d == submitted.direction), None)
    if direction is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, UNKNOWN_DIRECTION_MESSAGE)
    try:
        sections.move_section(session, section_id, direction, business_id=business_id)
    except sections.SectionNotFoundError as error:
        raise _not_found() from error
    return _to_list(request)


@router.get("/{section_id:int}/eliminar", response_class=HTMLResponse, responses=_NOT_FOUND)
def confirm_delete(
    request: Request, session: SessionDep, business_id: BusinessIdDep, section_id: int
) -> HTMLResponse:
    """Pide confirmación y dice cuántos productos quedarán sin sección."""
    try:
        section = sections.get_section(session, section_id, business_id=business_id)
        products = sections.count_products(session, section_id, business_id=business_id)
    except sections.SectionNotFoundError as error:
        raise _not_found() from error
    return templates.TemplateResponse(
        request, "sections/confirm_delete.html", {"section": section, "products": products}
    )


@router.post(
    "/{section_id:int}/eliminar", status_code=status.HTTP_303_SEE_OTHER, responses=_NOT_FOUND
)
def delete_section(
    request: Request, session: SessionDep, business_id: BusinessIdDep, section_id: int
) -> Response:
    """Elimina la sección; sus productos quedan sin sección (escenario 5)."""
    try:
        sections.delete_section(session, section_id, business_id=business_id)
    except sections.SectionNotFoundError as error:
        raise _not_found() from error
    return _to_list(request)
