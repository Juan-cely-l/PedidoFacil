"""Enlace del catálogo: permiso temporal para pedir en nombre de un chat (PED-118).

specs/007-catalogo-con-fotos/data-model.md y research R1. Solo se guarda el hash del token, nunca
el token. La fila entera, con el chat y el @usuario, se borra al vencer (FR-005).
"""

import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, Column, DateTime, ForeignKeyConstraint, UniqueConstraint
from sqlmodel import Field, SQLModel

TOKEN_HASH_LENGTH = 64  # sha256 en hexadecimal
CHAT_REF_MAX_LENGTH = 64
USERNAME_MAX_LENGTH = 64
MAX_QUOTES_PER_LINK = 5  # FR-012


class Channel(StrEnum):
    """Canal del que salió el enlace y por el que vuelve el resumen (ADR 0006)."""

    TELEGRAM = "telegram"
    WHATSAPP = "whatsapp"


def _sql_values(enum: type[StrEnum]) -> str:
    return ", ".join(f"'{member.value}'" for member in enum)


class CatalogLink(SQLModel, table=True):
    """Un enlace vigente del catálogo: negocio, canal, chat, vencimiento y cotizaciones hechas."""

    __tablename__ = "catalog_link"
    __table_args__ = (
        CheckConstraint(f"channel IN ({_sql_values(Channel)})", name="ck_catalog_link_channel"),
        CheckConstraint(
            f"quote_count BETWEEN 0 AND {MAX_QUOTES_PER_LINK}", name="ck_catalog_link_quote_count"
        ),
        ForeignKeyConstraint(
            ["business_id"], ["business.id"], name="fk_catalog_link_business", ondelete="RESTRICT"
        ),
        UniqueConstraint("id", "business_id", name="uq_catalog_link_id_business"),
        UniqueConstraint("token_hash", name="uq_catalog_link_token_hash"),
    )

    id: int | None = Field(default=None, primary_key=True)
    business_id: int
    token_hash: str = Field(max_length=TOKEN_HASH_LENGTH)
    channel: str = Field(max_length=16)
    chat_ref: str = Field(max_length=CHAT_REF_MAX_LENGTH)
    customer_username: str | None = Field(default=None, max_length=USERNAME_MAX_LENGTH)
    created_at: datetime.datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False))
    expires_at: datetime.datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False, index=True)
    )
    quote_count: int = 0
