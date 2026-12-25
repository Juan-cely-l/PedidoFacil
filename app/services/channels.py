"""Canales de mensajería: envían el botón del catálogo y el resumen (PED-118, research R3).

La página y la cotización no dependen del canal (FR-020, ADR 0006): cada canal solo sabe enviar
un texto y un texto con el botón «Ver catálogo». La aplicación de producción registra solo
Telegram; el canal de prueba de SC-005 vive en `tests/`.
"""

from typing import Protocol

from app.services.telegram import TelegramBot

CATALOG_BUTTON_TEXT = "Ver catálogo"


class ChannelSender(Protocol):
    """Lo único que la página y el bot le piden a un canal."""

    async def send_text(self, chat_ref: str, text: str) -> None:
        """Envía un texto al chat."""
        ...

    async def send_with_catalog_button(
        self, chat_ref: str, text: str, url: str, *, private: bool
    ) -> None:
        """Envía un texto con el botón «Ver catálogo» que abre `url`."""
        ...


class TelegramSender:
    """Telegram como canal: botón `web_app` en un chat privado con `https`, `url` si no (R2)."""

    def __init__(self, bot: TelegramBot) -> None:
        self._bot = bot

    async def send_text(self, chat_ref: str, text: str) -> None:
        """Envía un texto al chat de Telegram."""
        await self._bot.send_message(int(chat_ref), text)

    async def send_with_catalog_button(
        self, chat_ref: str, text: str, url: str, *, private: bool
    ) -> None:
        """Envía un texto con el botón «Ver catálogo».

        `web_app` está «Available only in private chats between a user and the bot» y su URL debe
        ser «An HTTPS URL»; `url` admite «HTTP or tg:// URL»
        (https://core.telegram.org/bots/api, consultado el 2026-12-23).
        """
        opens = (
            {"web_app": {"url": url}} if private and url.startswith("https://") else {"url": url}
        )
        button = {"text": CATALOG_BUTTON_TEXT, **opens}
        await self._bot.send_message(
            int(chat_ref), text, reply_markup={"inline_keyboard": [[button]]}
        )
