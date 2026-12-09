"""Negocio dueño de los datos (PED-112). Esqueleto del rojo: columnas sin restricciones."""

from sqlmodel import Field, SQLModel


class Business(SQLModel, table=True):
    """Esqueleto: se completa en el verde de PED-112 (data-model.md)."""

    id: int | None = Field(default=None, primary_key=True)
    name: str
    last_quote_number: int = 0
