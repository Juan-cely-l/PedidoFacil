"""Pedido desde el catálogo: la selección del cliente, sus precios y la cotización (PED-118).

Contrato: specs/007-catalogo-con-fotos/contracts/catalog-links.md. Los precios salen solo de
`list_quotable_items` del negocio del enlace (FR-009, FR-021); la selección solo dice qué ítem y
cuántos. Nunca consulta la IA (FR-010).

No importa FastAPI, Starlette, Jinja2, `app.config` ni `app.db` (ADR 0006).
"""

import datetime
import re
from dataclasses import dataclass

from sqlmodel import Session

from app.models.catalog import QuotableItem
from app.models.catalog_link import CatalogLink
from app.models.quote import MAX_QUANTITY, DeliveryInput, Quote
from app.services import catalog
from app.services.quote_ai import MAX_LINES
from app.services.quotes import item_key

MAX_ITEMS = MAX_LINES  # FR-008: hasta 30 ítems distintos
UNAVAILABLE_FALLBACK = "Un producto que ya no está disponible"
# «producto» o «producto:variante», «x» y la cantidad. [0-9] y no \d, que acepta dígitos no latinos.
_SELECTED = re.compile(r"(?P<key>[0-9]+(?::[0-9]+)?)x(?P<quantity>[0-9]+)")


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


# Resultado del pedido (contracts/catalog-links.md, research R5 y R6). Solo los dos primeros
# llevan cotización; los demás no guardan nada.


@dataclass(frozen=True)
class CatalogQuoteSaved:
    """Se guardó la cotización; el resumen va por `channel` al chat `chat_ref`."""

    quote: Quote
    channel: str
    chat_ref: str
    customer_username: str | None


@dataclass(frozen=True)
class AlreadyPlaced:
    """El mismo «Pedir cotización» ya había guardado esta cotización (FR-011)."""

    quote: Quote


@dataclass(frozen=True)
class PriceChanged:
    """El total vigente no es el que vio el cliente: hay que confirmar otra vez (FR-009)."""

    total: int


@dataclass(frozen=True)
class ItemsUnavailable:
    """Algún ítem ya no se puede cotizar: se nombra y se quita (caso límite)."""

    labels: tuple[str, ...]


@dataclass(frozen=True)
class LinkLimitReached:
    """El enlace ya tiene 5 cotizaciones (FR-012)."""


@dataclass(frozen=True)
class EmptySelection:
    """No hay ningún ítem válido que pedir."""


CatalogOrderResult = (
    CatalogQuoteSaved
    | AlreadyPlaced
    | PriceChanged
    | ItemsUnavailable
    | LinkLimitReached
    | EmptySelection
)


def parse_selection(values: list[str]) -> CatalogSelection:
    """Lee la selección de la dirección: «7x2», «7:3x1».

    Descarta lo inválido, las cantidades fuera de 1 a 999 y los repetidos (queda el primero), y
    se queda con los primeros 30 ítems.
    """
    items: dict[str, SelectedItem] = {}
    for value in values:
        match = _SELECTED.fullmatch(value)
        if match is None or match["key"] in items:
            continue
        quantity = int(match["quantity"])
        if 1 <= quantity <= MAX_QUANTITY:
            items[match["key"]] = SelectedItem(match["key"], quantity)
        if len(items) == MAX_ITEMS:
            break
    return CatalogSelection(tuple(items.values()))


def price_selection(
    session: Session, selection: CatalogSelection, *, business_id: int
) -> PricedSelection:
    """Pone a cada ítem la etiqueta y el precio vigentes del catálogo del negocio.

    Un ítem que ya no es cotizable, o que es de otro negocio, va a `unavailable` con su nombre si
    es del negocio, o con un texto genérico si no lo es: nunca se revela un producto ajeno.
    """
    quotable = {
        item_key(item): item
        for item in catalog.list_quotable_items(session, business_id=business_id)
    }
    lines: list[PricedLine] = []
    unavailable: list[str] = []
    for selected in selection.items:
        item = quotable.get(selected.item_key)
        if item is None:
            unavailable.append(
                _unavailable_label(session, selected.item_key, business_id=business_id)
            )
        else:
            lines.append(_priced(item, selected))
    return PricedSelection(tuple(lines), tuple(unavailable))


def _priced(item: QuotableItem, selected: SelectedItem) -> PricedLine:
    return PricedLine(
        item_key=selected.item_key,
        product_id=item.product_id,
        variant_id=item.variant_id,
        label=item.label,
        unit_price=item.unit_price,
        quantity=selected.quantity,
    )


def _unavailable_label(session: Session, key: str, *, business_id: int) -> str:
    """El nombre de lo que ya no se puede cotizar, solo si es del negocio (FR-021)."""
    product_id, _, variant_id = key.partition(":")
    try:
        product = catalog.get_product(session, int(product_id), business_id=business_id)
    except catalog.ProductNotFoundError:
        return UNAVAILABLE_FALLBACK
    if not variant_id:
        return product.name
    variant = next((v for v in product.variants if v.id == int(variant_id)), None)
    return UNAVAILABLE_FALLBACK if variant is None else f"{product.name} — {variant.label}"


def place_catalog_order(  # noqa: PLR0913  (todo por nombre, como quote_message)
    session: Session,
    link: CatalogLink,
    selection: CatalogSelection,
    *,
    business_id: int,
    seen_total: int,
    order_key: str,
    delivery: DeliveryInput,
    now: datetime.datetime,
) -> CatalogOrderResult:
    """Guarda la cotización del catálogo en una sola transacción, sin consultar la IA.

    Orden (contracts/catalog-links.md): selección vacía, ítems no disponibles, precio cambiado,
    contador del enlace (atómico), número y guardado. Un `order_key` repetido devuelve la
    cotización que ya existía.

    `business_id` va por nombre, como en todo servicio desde PED-112, y debe ser el del enlace:
    otro valor es un error de programación (ValueError).
    """
    raise NotImplementedError


__all__ = [
    "MAX_ITEMS",
    "MAX_QUANTITY",
    "UNAVAILABLE_FALLBACK",
    "AlreadyPlaced",
    "CatalogOrderResult",
    "CatalogQuoteSaved",
    "CatalogSelection",
    "EmptySelection",
    "ItemsUnavailable",
    "LinkLimitReached",
    "PriceChanged",
    "PricedLine",
    "PricedSelection",
    "SelectedItem",
    "parse_selection",
    "place_catalog_order",
    "price_selection",
]
