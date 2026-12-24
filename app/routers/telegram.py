"""Webhook del bot de Telegram (PED-93, HU-20; specs/005-bot-telegram/spec.md).

Lo protege el token secreto de Telegram, no la sesión del dueño (constitución, principio VI).
Responde 200 de inmediato y atiende el mensaje en segundo plano (D4): si tardara o fallara,
Telegram reintentaría la misma actualización.

Desde PED-118 envía por `app.state.channel_senders["telegram"]` (research R3) y adjunta el botón
«Ver catálogo», con un enlace nuevo para ese chat, a la bienvenida, la guía, `/catalogo`, el
pedido en el que nada se reconoció y la respuesta con la IA caída (FR-001, R10). Nunca con el
catálogo vacío, ni a una cotización reconocida (FR-014), ni al aviso al dueño.
"""

import datetime
import hmac
import logging
from dataclasses import dataclass
from typing import Annotated, Any, assert_never

import httpx2
from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request, status
from fastapi.responses import Response
from sqlalchemy import Engine
from sqlmodel import Session

from app.config import Settings, get_app_settings
from app.dependencies import QuoteExtractor, get_quote_extractor
from app.models.catalog_link import Channel
from app.models.quote import LineStatus
from app.services import quotes
from app.services.business import provisional_business_id
from app.services.catalog import list_quotable_items
from app.services.catalog_links import issue_link
from app.services.channels import ChannelSender
from app.services.telegram import TelegramBot
from app.services.telegram_replies import (
    EMPTY_CATALOG_TEXT,
    NO_ORDER_TEXT,
    TOO_LONG_TEXT,
    catalog_text,
    owner_notice,
    quote_reply,
    split_messages,
    start_text,
)
from app.templating import COLOMBIA

SECRET_HEADER = "X-Telegram-Bot-Api-Secret-Token"  # noqa: S105  (nombre de la cabecera)
WEBHOOK_PATH = "/telegram/webhook"
NOT_CONFIGURED_MESSAGE = "El bot de Telegram no está configurado"
INVALID_SECRET_MESSAGE = "Token secreto inválido"  # noqa: S105  (mensaje de error)
CATALOG_COMMAND = "/catalogo"

router = APIRouter(tags=["telegram"])
logger = logging.getLogger("pedidofacil.telegram")


def get_telegram_bot(request: Request) -> TelegramBot | None:
    """Dependencia: el cliente de la Bot API construido al arrancar, o `None` sin bot."""
    bot: TelegramBot | None = request.app.state.telegram_bot
    return bot


@router.post(
    WEBHOOK_PATH,
    status_code=status.HTTP_200_OK,
    responses={
        status.HTTP_401_UNAUTHORIZED: {"description": INVALID_SECRET_MESSAGE},
        status.HTTP_404_NOT_FOUND: {"description": NOT_CONFIGURED_MESSAGE},
    },
)
async def telegram_webhook(  # noqa: PLR0913, PLR0917  (dependencias de FastAPI)
    request: Request,
    background: BackgroundTasks,
    settings: Annotated[Settings, Depends(get_app_settings)],
    bot: Annotated[TelegramBot | None, Depends(get_telegram_bot)],
    extractor: Annotated[QuoteExtractor | None, Depends(get_quote_extractor)],
    secret: Annotated[str | None, Header(alias=SECRET_HEADER)] = None,
) -> Response:
    """Recibe una actualización de Telegram, solo con el secreto correcto."""
    if not settings.telegram_enabled or settings.telegram_webhook_secret is None or bot is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_CONFIGURED_MESSAGE)
    expected = settings.telegram_webhook_secret.get_secret_value()
    # Comparación en tiempo constante: no revela cuántos caracteres coinciden.
    if secret is None or not hmac.compare_digest(secret.encode(), expected.encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, INVALID_SECRET_MESSAGE)
    # El cuerpo se lee solo después de validar el secreto.
    message = _text_message(await request.json())
    if message is not None:
        sender: ChannelSender = request.app.state.channel_senders[Channel.TELEGRAM]
        reply = _Reply(sender, request.app.state.engine, settings, extractor)
        background.add_task(reply.answer, message)
    return Response(status_code=status.HTTP_200_OK)


@dataclass(frozen=True)
class _Message:
    """Lo que el bot usa de un mensaje: el chat, si es privado, el texto y el @usuario."""

    chat_id: int
    private: bool
    text: str
    username: str | None


def _text_message(update: Any) -> _Message | None:
    """El mensaje nuevo de una actualización; `None` para otra actualización."""
    message = update.get("message") if isinstance(update, dict) else None
    if not isinstance(message, dict):
        return None
    text, chat = message.get("text"), message.get("chat")
    if not isinstance(text, str) or not isinstance(chat, dict):
        return None
    chat_id = chat.get("id")
    sender = message.get("from")
    username = sender.get("username") if isinstance(sender, dict) else None
    if not isinstance(chat_id, int):
        return None
    return _Message(
        chat_id=chat_id,
        private=chat.get("type") == "private",
        text=text,
        username=username if isinstance(username, str) else None,
    )


class _Reply:
    """Atiende un mensaje después de responder 200 a Telegram, con su propia sesión."""

    def __init__(
        self,
        sender: ChannelSender,
        engine: Engine,
        settings: Settings,
        extractor: QuoteExtractor | None,
    ) -> None:
        self.sender, self.engine, self.settings, self.extractor = (
            sender,
            engine,
            settings,
            extractor,
        )

    async def answer(self, message: _Message) -> None:
        """Responde un comando o cotiza el mensaje. El @usuario va en el aviso y en el enlace."""
        notice: str | None = None
        if message.text.startswith("/"):
            reply, offers_catalog = self._command(message.text)
        else:
            reply, notice, offers_catalog = await self._quote(message.text, message.username)
        url = self._catalog_url(message) if offers_catalog else None
        await self._send(message.chat_id, reply, catalog_url=url, private=message.private)
        owner_chat = self.settings.owner_telegram_chat_id
        if notice is not None and owner_chat is not None:
            await self._send(owner_chat, notice)

    def _command(self, text: str) -> tuple[str, bool]:
        """El texto de un comando y si lleva el botón: solo con catálogo (FR-001)."""
        # En grupos, Telegram agrega el nombre del bot: «/catalogo@MiBot».
        command = text.split(maxsplit=1)[0].split("@", maxsplit=1)[0].lower()
        # Sesión propia: la de la petición ya se cerró cuando corre esta tarea.
        with Session(self.engine) as session:
            items = list_quotable_items(session, business_id=provisional_business_id())
        if command != CATALOG_COMMAND:
            return start_text(has_catalog=bool(items)), bool(items)
        return catalog_text(items), bool(items)

    def _catalog_url(self, message: _Message) -> str:
        """Emite un enlace nuevo para este chat y devuelve la URL del catálogo (research R1)."""
        with Session(self.engine) as session:
            token = issue_link(
                session,
                business_id=provisional_business_id(),
                channel=Channel.TELEGRAM,
                chat_ref=str(message.chat_id),
                customer_username=message.username,
                now=datetime.datetime.now(datetime.UTC),
            )
        base_url = (self.settings.public_base_url or "").rstrip("/")
        return f"{base_url}/pedir/{token}"

    async def _quote(self, text: str, username: str | None) -> tuple[str, str | None, bool]:
        """Cotiza con el servicio del canal; devuelve la respuesta, el aviso y si va el botón.

        El servicio decide si el mensaje se guarda (PED-117, FR-005); aquí solo se elige el
        texto según el caso, sin volver a analizar el mensaje (FR-008).
        """
        now = datetime.datetime.now(datetime.UTC)
        business_id = provisional_business_id()
        with Session(self.engine) as session:
            try:
                result = await quotes.quote_channel_message(
                    session,
                    text,
                    business_id=business_id,
                    extractor=self.extractor,
                    timeout_seconds=self.settings.ai_timeout_seconds,
                    today=now.astimezone(COLOMBIA).date(),
                    now=now,
                )
            except quotes.MessageTooLongError:
                return TOO_LONG_TEXT, None, False
            except quotes.NothingToQuoteError:
                return EMPTY_CATALOG_TEXT, None, False
            match result:
                case quotes.QuoteSaved(quote=quote):
                    items = list_quotable_items(session, business_id=business_id)
                    base_url = self.settings.public_base_url or ""
                    # Con alguna línea lista, la cotización ya responde el pedido (FR-014); si
                    # nada se reconoció o la IA falló, el catálogo es lo que más sirve (R10).
                    recognized = any(line.status == LineStatus.LISTA for line in quote.lines)
                    notice = owner_notice(quote, base_url, customer_username=username)
                    return quote_reply(quote, items), notice, not recognized
                case quotes.GreetingOnly():
                    return start_text(), None, True
                case quotes.NoOrder():
                    return NO_ORDER_TEXT, None, True
                case _:  # pragma: no cover - mypy exige cubrir cada caso
                    assert_never(result)

    async def _send(
        self, chat_id: int, text: str, *, catalog_url: str | None = None, private: bool = False
    ) -> None:
        """Envía en partes de hasta 4096 caracteres, con el botón en la última si hay URL.

        Si Telegram falla, registra solo el tipo de error.
        """
        parts = split_messages(text)
        for index, part in enumerate(parts, start=1):
            try:
                if catalog_url is not None and index == len(parts):
                    await self.sender.send_with_catalog_button(
                        str(chat_id), part, catalog_url, private=private
                    )
                else:
                    await self.sender.send_text(str(chat_id), part)
            except httpx2.HTTPError as error:
                # Ni el texto, ni el chat, ni la URL: la URL de la Bot API lleva el token.
                logger.warning("No se pudo enviar a Telegram: error=%s", type(error).__name__)
                return
