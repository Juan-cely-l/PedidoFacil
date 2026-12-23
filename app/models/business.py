"""Negocio dueño de los datos (PED-112, specs/006-aislamiento-entre-negocios/data-model.md)."""

from sqlalchemy import CheckConstraint
from sqlmodel import Field, SQLModel

BUSINESS_NAME_MAX_LENGTH = 100


class Business(SQLModel, table=True):
    """Negocio que usa PedidoFácil; dueño de su catálogo y sus cotizaciones.

    `last_quote_number` es el contador de la numeración por negocio (FR-005): se incrementa con
    una sola instrucción atómica al cotizar (`app.repositories.quotes.next_quote_number`).
    """

    __table_args__ = (
        CheckConstraint("last_quote_number >= 0", name="ck_business_last_quote_number"),
    )

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(max_length=BUSINESS_NAME_MAX_LENGTH)
    last_quote_number: int = 0
