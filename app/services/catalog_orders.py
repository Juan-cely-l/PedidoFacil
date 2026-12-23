"""Pedido desde el catálogo: la selección del cliente, sus precios y la cotización (PED-118).

Contrato: specs/007-catalogo-con-fotos/contracts/catalog-links.md. Los precios salen solo de
`list_quotable_items` del negocio del enlace (FR-009, FR-021); la selección solo dice qué ítem y
cuántos. Nunca consulta la IA (FR-010).

No importa FastAPI, Starlette, Jinja2, `app.config` ni `app.db` (ADR 0006).
"""

from dataclasses import dataclass

from sqlmodel import Session

from app.models.quote import MAX_QUANTITY
from app.services.quote_ai import MAX_LINES

MAX_ITEMS = MAX_LINES  # FR-008: hasta 30 ítems distintos
UNAVAILABLE_FALLBACK = "Un producto que ya no está disponible"


@dataclass(frozen=True)
class SelectedItem:
    """Un ítem elegido: «producto» o «producto:variante», y su cantidad (1 a 999)."""

    item_key: str
    quantity: int


@dataclass(frozen=True)
class CatalogSelection:
    """Lo que eligió el cliente, en el orden en que lo eligió, sin repetidos."""

    items: tuple[SelectedItem, ...]


@dataclass(frozen=True)
class PricedLine:
    """Un ítem elegido con la etiqueta y el precio vigentes del catálogo."""

    item_key: str
    product_id: int
    variant_id: int | None
    label: str
    unit_price: int
    quantity: int

    @property
    def subtotal(self) -> int:
        """Precio por cantidad, en pesos enteros."""
        return self.unit_price * self.quantity


@dataclass(frozen=True)
class PricedSelection:
    """La selección con precios: las líneas cotizables, su total y las que ya no lo son."""

    lines: tuple[PricedLine, ...]
    unavailable: tuple[str, ...]

    @property
    def total(self) -> int:
        """Suma de los subtotales, en pesos enteros."""
        return sum(line.subtotal for line in self.lines)

    @property
    def count(self) -> int:
        """Cuántas unidades lleva el cliente."""
        return sum(line.quantity for line in self.lines)


def parse_selection(values: list[str]) -> CatalogSelection:
    """Lee la selección de la dirección: «7x2», «7:3x1».

    Descarta lo inválido, las cantidades fuera de 1 a 999 y los repetidos (queda el primero), y
    se queda con los primeros 30 ítems.
    """
    raise NotImplementedError


def price_selection(
    session: Session, selection: CatalogSelection, *, business_id: int
) -> PricedSelection:
    """Pone a cada ítem la etiqueta y el precio vigentes del catálogo del negocio.

    Un ítem que ya no es cotizable, o que es de otro negocio, va a `unavailable` con su nombre si
    es del negocio, o con un texto genérico si no lo es: nunca se revela un producto ajeno.
    """
    raise NotImplementedError


__all__ = [
    "MAX_ITEMS",
    "MAX_QUANTITY",
    "UNAVAILABLE_FALLBACK",
    "CatalogSelection",
    "PricedLine",
    "PricedSelection",
    "SelectedItem",
    "parse_selection",
    "price_selection",
]
