"""Páginas del catálogo de productos (contracts/catalog-pages.md).

Formularios HTML clásicos con Post/Redirect/Get: si todo sale bien, 303 hacia el detalle; si
hay errores, se vuelve a mostrar el formulario con lo escrito (422 validación, 409 duplicado).
"""

import datetime
from typing import Annotated, Any, BinaryIO

from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import BaseModel, ValidationError
from sqlmodel import Session
from starlette.datastructures import UploadFile

from app.db import get_session
from app.dependencies import BusinessIdDep
from app.models.catalog import Product, ProductInput, VariantInput, VariantKind
from app.routers.sections import SECTION_NOT_FOUND_MESSAGE
from app.services import catalog, photos, sections
from app.templating import templates

DUPLICATE_PRODUCT_MESSAGE = "Ya existe un producto activo con ese nombre"
DUPLICATE_VARIANT_MESSAGE = "Ese producto ya tiene una variante activa con ese tipo y valor"
PRODUCT_NOT_FOUND_MESSAGE = "El producto no existe"
# PED-118, parte C (research R14 c): cada mensaje dice qué hacer (FR-025).
PHOTO_INVALID_MESSAGE = "Ese archivo no es una foto JPEG, PNG o WebP. Elige otra foto."
PHOTO_TOO_MANY_PIXELS_MESSAGE = "La foto es demasiado grande. Elige una de menor resolución."
PHOTO_TOO_LARGE_MESSAGE = "La foto pesa más de 10 MB. Elige una más liviana."
# 10 MB más el margen de los límites y las cabeceras del multipart (research R14 c).
MAX_PHOTO_REQUEST_BYTES = photos.MAX_UPLOAD_BYTES + 16_384

router = APIRouter(prefix="/productos", tags=["catálogo"])

SessionDep = Annotated[Session, Depends(get_session)]


class ProductForm(BaseModel):
    """Lo que llega del formulario, tal cual se escribió: se valida después con ProductInput.

    Guardarlo sin validar permite volver a mostrarlo si hay errores (FR-012).
    """

    name: str = ""
    description: str = ""
    price: str = ""
    # Una casilla sin marcar no se envía en el formulario.
    tracks_inventory: bool = False


class VariantForm(BaseModel):
    """Lo que llega del formulario de variante, tal cual se escribió."""

    kind: str = ""
    value: str = ""
    # Vacío: la variante usa el precio del producto.
    price: str = ""


class SectionChoiceForm(BaseModel):
    """La sección elegida en el detalle; vacía (FastAPI la lee como ausente) es «Sin sección»."""

    section_id: int | None = None


def _field_errors(error: ValidationError) -> dict[str, str]:
    """Un mensaje en español por campo, para mostrarlo junto a él."""
    return {str(item["loc"][0]): item["msg"] for item in error.errors()}


def _product_form(
    request: Request,
    form: dict[str, Any],
    errors: dict[str, str],
    status_code: int = status.HTTP_200_OK,
) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "catalog/product_form.html",
        {"form": form, "errors": errors},
        status_code=status_code,
    )


@router.get("", response_class=HTMLResponse)
def list_products(
    request: Request, session: SessionDep, business_id: BusinessIdDep
) -> HTMLResponse:
    """Listado de productos activos del negocio, ordenado por nombre."""
    products = catalog.list_products(session, business_id=business_id)
    return templates.TemplateResponse(request, "catalog/list.html", {"products": products})


@router.get("/nuevo", response_class=HTMLResponse)
def new_product(request: Request) -> HTMLResponse:
    """Formulario vacío de producto."""
    return _product_form(request, ProductForm().model_dump(), {})


@router.post(
    "",
    response_class=HTMLResponse,
    status_code=status.HTTP_303_SEE_OTHER,
    responses={
        status.HTTP_409_CONFLICT: {"description": "Nombre activo repetido"},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"description": "Datos inválidos"},
    },
)
def create_product(
    request: Request,
    session: SessionDep,
    business_id: BusinessIdDep,
    submitted: Annotated[ProductForm, Form()],
) -> Response:
    """Crea el producto y redirige a su detalle."""
    form = submitted.model_dump()
    try:
        data = ProductInput.model_validate(form)
    except ValidationError as error:
        return _product_form(
            request, form, _field_errors(error), status.HTTP_422_UNPROCESSABLE_CONTENT
        )
    try:
        product = catalog.create_product(session, data, business_id=business_id)
    except catalog.DuplicateProductError:
        return _product_form(
            request, form, {"name": DUPLICATE_PRODUCT_MESSAGE}, status.HTTP_409_CONFLICT
        )
    return RedirectResponse(
        request.app.url_path_for("product_detail", product_id=product.id),
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.get(
    "/{product_id}",
    response_class=HTMLResponse,
    responses={status.HTTP_404_NOT_FOUND: {"description": PRODUCT_NOT_FOUND_MESSAGE}},
)
def product_detail(
    request: Request, session: SessionDep, business_id: BusinessIdDep, product_id: int
) -> HTMLResponse:
    """Detalle del producto con sus variantes y el formulario para agregar una."""
    product = _get_product_or_404(session, product_id, business_id=business_id)
    return _detail(
        request, session, product, VariantForm().model_dump(), {}, business_id=business_id
    )


@router.post(
    "/{product_id}/variantes",
    response_class=HTMLResponse,
    status_code=status.HTTP_303_SEE_OTHER,
    responses={
        status.HTTP_404_NOT_FOUND: {"description": PRODUCT_NOT_FOUND_MESSAGE},
        status.HTTP_409_CONFLICT: {"description": "Variante activa repetida"},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"description": "Datos inválidos"},
    },
)
def add_variant(
    request: Request,
    session: SessionDep,
    business_id: BusinessIdDep,
    product_id: int,
    submitted: Annotated[VariantForm, Form()],
) -> Response:
    """Agrega una variante y vuelve al detalle del producto."""
    form = submitted.model_dump()
    try:
        data = VariantInput.model_validate(form)
    except ValidationError as error:
        product = _get_product_or_404(session, product_id, business_id=business_id)
        return _detail(
            request,
            session,
            product,
            form,
            _field_errors(error),
            business_id=business_id,
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    try:
        catalog.add_variant(session, product_id, data, business_id=business_id)
    except catalog.ProductNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, PRODUCT_NOT_FOUND_MESSAGE) from error
    except catalog.DuplicateVariantError:
        product = _get_product_or_404(session, product_id, business_id=business_id)
        return _detail(
            request,
            session,
            product,
            form,
            {"value": DUPLICATE_VARIANT_MESSAGE},
            business_id=business_id,
            status_code=status.HTTP_409_CONFLICT,
        )
    return RedirectResponse(
        request.app.url_path_for("product_detail", product_id=product_id),
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post(
    "/{product_id}/seccion",
    status_code=status.HTTP_303_SEE_OTHER,
    responses={status.HTTP_404_NOT_FOUND: {"description": "El producto o la sección no existe"}},
)
def assign_section(
    request: Request,
    session: SessionDep,
    business_id: BusinessIdDep,
    product_id: int,
    submitted: Annotated[SectionChoiceForm, Form()],
) -> Response:
    """Pone el producto en una sección, o sin sección (FR-015, PED-118 parte B)."""
    try:
        sections.assign_section(session, product_id, submitted.section_id, business_id=business_id)
    except catalog.ProductNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, PRODUCT_NOT_FOUND_MESSAGE) from error
    except sections.SectionNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, SECTION_NOT_FOUND_MESSAGE) from error
    return RedirectResponse(
        request.app.url_path_for("product_detail", product_id=product_id),
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post(
    "/{product_id}/foto",
    status_code=status.HTTP_303_SEE_OTHER,
    responses={
        status.HTTP_404_NOT_FOUND: {"description": PRODUCT_NOT_FOUND_MESSAGE},
        status.HTTP_413_CONTENT_TOO_LARGE: {"description": PHOTO_TOO_LARGE_MESSAGE},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"description": PHOTO_INVALID_MESSAGE},
    },
)
async def upload_photo(
    request: Request, session: SessionDep, business_id: BusinessIdDep, product_id: int
) -> Response:
    """Sube o reemplaza la foto del producto desde el detalle (FR-015, escenarios 1 a 3).

    El archivo no es un parámetro: así FastAPI no procesa el formulario antes de revisar
    `Content-Length`. Sin esa cabecera (una subida por partes) o si pasa de 10 MB más el margen,
    413 sin leer el cuerpo. Pillow y la base corren en el threadpool, para no bloquear al servidor.
    """
    declared = request.headers.get("content-length", "")
    if not declared.isdigit() or int(declared) > MAX_PHOTO_REQUEST_BYTES:
        return await run_in_threadpool(
            _photo_rejected, request, session, product_id, business_id, PHOTO_TOO_LARGE_MESSAGE
        )
    form = await request.form(max_files=1, max_fields=1)
    try:
        upload = form.get("photo")
        if not isinstance(upload, UploadFile):
            return await run_in_threadpool(
                _photo_rejected, request, session, product_id, business_id, PHOTO_INVALID_MESSAGE
            )
        if upload.size is None or upload.size > photos.MAX_UPLOAD_BYTES:
            return await run_in_threadpool(
                _photo_rejected, request, session, product_id, business_id, PHOTO_TOO_LARGE_MESSAGE
            )
        return await run_in_threadpool(
            _store_photo, request, session, product_id, upload.file, business_id
        )
    finally:
        await form.close()  # cierra el archivo, también si algo falló


_PHOTO_ERRORS: dict[type[Exception], str] = {
    photos.InvalidPhotoError: PHOTO_INVALID_MESSAGE,
    photos.PhotoTooManyPixelsError: PHOTO_TOO_MANY_PIXELS_MESSAGE,
    photos.PhotoTooLargeError: PHOTO_TOO_LARGE_MESSAGE,
}


def _store_photo(
    request: Request, session: Session, product_id: int, file: BinaryIO, business_id: int
) -> Response:
    """Guarda la foto; si el archivo se rechaza, el detalle con su mensaje y la foto anterior."""
    try:
        photos.set_photo(
            session,
            product_id,
            file,
            business_id=business_id,
            now=datetime.datetime.now(datetime.UTC),
        )
    except catalog.ProductNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, PRODUCT_NOT_FOUND_MESSAGE) from error
    except tuple(_PHOTO_ERRORS) as error:
        return _photo_rejected(
            request, session, product_id, business_id, _PHOTO_ERRORS[type(error)]
        )
    return RedirectResponse(
        request.app.url_path_for("product_detail", product_id=product_id),
        status_code=status.HTTP_303_SEE_OTHER,
    )


def _photo_rejected(
    request: Request, session: Session, product_id: int, business_id: int, message: str
) -> HTMLResponse:
    """El detalle con el mensaje junto al campo: 413 si pesa demasiado, 422 en otro caso."""
    product = _get_product_or_404(session, product_id, business_id=business_id)
    too_large = message == PHOTO_TOO_LARGE_MESSAGE
    return _detail(
        request,
        session,
        product,
        VariantForm().model_dump(),
        {},
        business_id=business_id,
        photo_error=message,
        status_code=(
            status.HTTP_413_CONTENT_TOO_LARGE
            if too_large
            else status.HTTP_422_UNPROCESSABLE_CONTENT
        ),
    )


@router.post(
    "/{product_id}/foto/eliminar",
    status_code=status.HTTP_303_SEE_OTHER,
    responses={status.HTTP_404_NOT_FOUND: {"description": PRODUCT_NOT_FOUND_MESSAGE}},
)
def remove_photo(
    request: Request, session: SessionDep, business_id: BusinessIdDep, product_id: int
) -> Response:
    """Quita la foto del producto; el catálogo vuelve a la imagen genérica."""
    try:
        photos.remove_photo(session, product_id, business_id=business_id)
    except catalog.ProductNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, PRODUCT_NOT_FOUND_MESSAGE) from error
    return RedirectResponse(
        request.app.url_path_for("product_detail", product_id=product_id),
        status_code=status.HTTP_303_SEE_OTHER,
    )


def _get_product_or_404(session: Session, product_id: int, *, business_id: int) -> Product:
    """El producto del negocio; uno de otro negocio da 404, igual que uno inexistente (FR-013)."""
    try:
        return catalog.get_product(session, product_id, business_id=business_id)
    except catalog.ProductNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, PRODUCT_NOT_FOUND_MESSAGE) from error


def _detail(  # noqa: PLR0913  (el detalle reúne el producto, sus variantes y las secciones)
    request: Request,
    session: Session,
    product: Product,
    variant_form: dict[str, Any],
    variant_errors: dict[str, str],
    *,
    business_id: int,
    photo_error: str = "",
    status_code: int = status.HTTP_200_OK,
) -> HTMLResponse:
    """Detalle del producto; el precio efectivo de cada variante lo calcula el servicio."""
    variants = sorted(product.variants, key=lambda variant: (variant.kind, variant.value_key))
    rows = [(variant, catalog.effective_price(product, variant)) for variant in variants]
    photo_key = photos.photo_keys(session, business_id=business_id).get(product.id or 0)
    photo_url = (
        request.app.url_path_for("show_photo", business_id=business_id, photo_key=photo_key)
        if photo_key
        else None
    )
    return templates.TemplateResponse(
        request,
        "catalog/detail.html",
        {
            "product": product,
            "sections": sections.list_sections(session, business_id=business_id),
            "variant_rows": rows,
            "variant_kinds": list(VariantKind),
            "form": variant_form,
            "errors": variant_errors,
            "photo_url": photo_url,
            "photo_error": photo_error,
        },
        status_code=status_code,
    )
