"""Páginas públicas del catálogo: elegir y pedir con el enlace del chat (PED-118, HU-25).

Contrato: specs/007-catalogo-con-fotos/contracts/catalog-pages.md. Muestra y recibe; no calcula
precios, no numera y no lee repositorios (research R3). La selección vive en la dirección
(`?s=7:3x2`) y cada toque es un `GET` con una operación (`op`) sobre el formulario compartido
`#seleccion` (research R4). Sin sesión: el enlace es la única credencial (research R8), y el
negocio sale del enlace, nunca del puente (FR-021).

«Pedir cotización» es un `POST` con post-redirect-get a `/listo/{order_key}`. El resumen al chat
y el aviso al dueño salen después del commit, en segundo plano, para no esperar al canal.
"""

import datetime
import logging
import secrets
from typing import Annotated, assert_never
from urllib.parse import urlencode

import httpx2
from fastapi import APIRouter, BackgroundTasks, Depends, Form, Header, Query, Request, status
from fastapi.responses import RedirectResponse, Response
from sqlmodel import Session

from app.config import Settings, get_app_settings
from app.db import get_session
from app.models.catalog_link import CatalogLink
from app.models.quote import DeliveryInput
from app.services.catalog_links import resolve_link
from app.services.catalog_orders import (
    AlreadyPlaced,
    CatalogQuoteSaved,
    CatalogSelection,
    CatalogView,
    EmptySelection,
    ItemsUnavailable,
    LinkLimitReached,
    PriceChanged,
    PricedSelection,
    apply_operation,
    catalog_view,
    find_placed_quote,
    parse_selection,
    place_catalog_order,
    price_selection,
    selection_values,
)
from app.services.channels import ChannelSender
from app.services.telegram_replies import catalog_summary_text, owner_notice
from app.templating import cop, templates

router = APIRouter(tags=["catálogo"])
logger = logging.getLogger("pedidofacil.catalog_page")

SessionDep = Annotated[Session, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_app_settings)]

CHANNEL_LABELS = {"telegram": "Telegram", "whatsapp": "WhatsApp"}
_TOKEN_BYTES = 32  # el order_key: tan difícil de adivinar como el enlace (research R5)
# Cada mensaje dice qué pasó y qué hacer (FR-025).
CHANNEL_UNAVAILABLE_TEXT = "Este canal todavía no está disponible. Vuelve al chat y escríbenos."
EMPTY_TEXT = "Tu pedido está vacío. Toca «Seguir eligiendo» para agregar productos."
LIMIT_TEXT = (
    "Ya pediste 5 cotizaciones con este enlace. Vuelve al chat y escríbenos para recibir uno nuevo."
)


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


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


def _invalid(request: Request) -> Response:
    """Vencido, inexistente o con un formato inválido: la misma respuesta (contrato)."""
    return templates.TemplateResponse(
        request, "catalog_page/invalid.html", status_code=status.HTTP_404_NOT_FOUND
    )


def _sender(request: Request, link: CatalogLink) -> ChannelSender | None:
    senders: dict[str, ChannelSender] = request.app.state.channel_senders
    return senders.get(link.channel)


def _message(request: Request, text: str, status_code: int) -> Response:
    return templates.TemplateResponse(
        request, "catalog_page/message.html", {"text": text}, status_code=status_code
    )


def _channel_unavailable(request: Request, link: CatalogLink) -> Response | None:
    """503 si el canal del enlace no tiene sender registrado (research R3); si no, None.

    Cada ruta llama a `resolve_link` ella misma: es la fuente del negocio que reconoce la guarda
    de PED-112 (T025b).
    """
    if _sender(request, link) is None:
        return _message(request, CHANNEL_UNAVAILABLE_TEXT, status.HTTP_503_SERVICE_UNAVAILABLE)
    return None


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
    link = resolve_link(session, token, now=_now())
    if link is None:
        return _invalid(request)
    if (unavailable := _channel_unavailable(request, link)) is not None:
        return unavailable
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


def _summary(  # noqa: PLR0913  (todo por nombre)
    request: Request,
    token: str,
    priced: PricedSelection,
    *,
    alert: str | None = None,
    delivery: DeliveryInput | None = None,
    status_code: int = status.HTTP_200_OK,
) -> Response:
    """El resumen listo para «Pedir cotización», con un `order_key` nuevo (research R5).

    Lleva solo lo que se puede cotizar, con el total del catálogo vigente como `seen_total`.
    """
    values = [f"{line.item_key}x{line.quantity}" for line in priced.lines]
    query = urlencode({"s": values}, doseq=True)
    return templates.TemplateResponse(
        request,
        "catalog_page/summary.html",
        {
            "token": token,
            "priced": priced,
            "values": values,
            "order_key": secrets.token_urlsafe(_TOKEN_BYTES),
            "catalog_url": f"/pedir/{token}" + (f"?{query}" if query else ""),
            "alert": alert,
            "delivery": delivery or DeliveryInput(),
        },
        status_code=status_code,
    )


@router.get("/pedir/{token}/pedido")
def order_summary(
    request: Request,
    token: str,
    session: SessionDep,
    s: Annotated[list[str] | None, Query()] = None,
) -> Response:
    """El resumen con la entrega opcional y «Pedir cotización» (escenario 5)."""
    link = resolve_link(session, token, now=_now())
    if link is None:
        return _invalid(request)
    if (unavailable := _channel_unavailable(request, link)) is not None:
        return unavailable
    selection = parse_selection(s or [])
    if not selection.items:
        return RedirectResponse(_page_url(token, selection), status_code=status.HTTP_303_SEE_OTHER)
    priced = price_selection(session, selection, business_id=link.business_id)
    return _summary(request, token, priced)


@router.post("/pedir/{token}/pedido")
def place_order(  # noqa: PLR0913, PLR0917  (dependencias y campos del formulario)
    request: Request,
    token: str,
    session: SessionDep,
    settings: SettingsDep,
    background: BackgroundTasks,
    s: Annotated[list[str] | None, Form()] = None,
    seen_total: Annotated[int, Form()] = 0,
    order_key: Annotated[str, Form()] = "",
    delivery_mode: Annotated[str, Form()] = "",
    delivery_address: Annotated[str, Form()] = "",
    delivery_date: Annotated[str, Form()] = "",
) -> Response:
    """Guarda la cotización y redirige a la confirmación (escenarios 6 y 7, FR-011)."""
    link = resolve_link(session, token, now=_now())
    if link is None:
        return _invalid(request)
    if (unavailable := _channel_unavailable(request, link)) is not None:
        return unavailable
    selection = parse_selection(s or [])
    delivery = DeliveryInput(mode=delivery_mode, address=delivery_address, date=delivery_date)
    result = place_catalog_order(
        session,
        link,
        selection,
        business_id=link.business_id,
        seen_total=seen_total,
        order_key=order_key,
        delivery=delivery,
        now=_now(),
    )
    done = f"/pedir/{token}/listo/{order_key}"
    match result:
        case CatalogQuoteSaved(quote=quote):
            notice = owner_notice(
                quote,
                (settings.public_base_url or "").rstrip("/"),
                customer_username=link.customer_username,
                channel_label=CHANNEL_LABELS.get(link.channel, link.channel),
            )
            senders: dict[str, ChannelSender] = request.app.state.channel_senders
            background.add_task(
                _deliver,
                senders,
                link.channel,
                link.chat_ref,
                catalog_summary_text(quote),
                settings.owner_telegram_chat_id,
                notice,
            )
            return RedirectResponse(done, status_code=status.HTTP_303_SEE_OTHER)
        case AlreadyPlaced():
            return RedirectResponse(done, status_code=status.HTTP_303_SEE_OTHER)
        case LinkLimitReached():
            return _message(request, LIMIT_TEXT, status.HTTP_429_TOO_MANY_REQUESTS)
        case PriceChanged(total=total):
            alert = (
                f"El precio cambió: ahora el total es {cop(total)}. "
                "Revisa tu pedido y toca «Pedir cotización»."
            )
            code = status.HTTP_409_CONFLICT
        case ItemsUnavailable(labels=labels):
            alert = (
                f"Ya no está disponible: {', '.join(labels)}. Lo quitamos de tu pedido; "
                "revisa el total y toca «Pedir cotización»."
            )
            code = status.HTTP_422_UNPROCESSABLE_CONTENT
        case EmptySelection():
            alert, code = EMPTY_TEXT, status.HTTP_422_UNPROCESSABLE_CONTENT
        case _:  # pragma: no cover - mypy exige cubrir cada caso
            assert_never(result)
    # No se guardó nada: el resumen otra vez, con los precios vigentes y listo para pedir.
    priced = price_selection(session, selection, business_id=link.business_id)
    return _summary(request, token, priced, alert=alert, delivery=delivery, status_code=code)


async def _deliver(  # noqa: PLR0913, PLR0917  (lo que se envía, ya calculado)
    senders: dict[str, ChannelSender],
    channel: str,
    chat_ref: str,
    summary: str,
    owner_chat: int | None,
    notice: str | None,
) -> None:
    """Envía el resumen al chat del cliente y el aviso al dueño, después de la respuesta.

    Si un envío falla, la cotización ya está guardada: se registra solo el tipo de error, nunca
    el chat, el texto ni el enlace (principio VI).
    """
    await _send(senders[channel], chat_ref, summary)
    # El dueño recibe su aviso por Telegram, como hoy, sea cual sea el canal del cliente.
    if notice is not None and owner_chat is not None:
        await _send(senders["telegram"], str(owner_chat), notice)


async def _send(sender: ChannelSender, chat_ref: str, text: str) -> None:
    """Envía; si el canal falla, registra solo el tipo de error, nunca el chat ni el texto."""
    try:
        await sender.send_text(chat_ref, text)
    except httpx2.HTTPError as error:
        logger.warning("No se pudo enviar por el canal: error=%s", type(error).__name__)


@router.get("/pedir/{token}/listo/{order_key}")
def order_done(request: Request, token: str, order_key: str, session: SessionDep) -> Response:
    """La confirmación: el mismo resumen que llegó al chat (SC-004)."""
    link = resolve_link(session, token, now=_now())
    if link is None:
        return _invalid(request)
    if (unavailable := _channel_unavailable(request, link)) is not None:
        return unavailable
    quote = find_placed_quote(session, link, order_key, business_id=link.business_id)
    if quote is None:
        return _invalid(request)
    return templates.TemplateResponse(
        request, "catalog_page/done.html", {"summary": catalog_summary_text(quote)}
    )
