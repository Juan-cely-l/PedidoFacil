"""Pedido desde el catálogo: la selección del cliente, sus precios y la cotización (PED-118).

Contrato: specs/007-catalogo-con-fotos/contracts/catalog-links.md. Los precios salen solo de
`list_quotable_items` del negocio del enlace (FR-009, FR-021); la selección solo dice qué ítem y
cuántos. Nunca consulta la IA (FR-010).

No importa FastAPI, Starlette, Jinja2, `app.config` ni `app.db` (ADR 0006).
"""

import datetime
import logging
import re
from dataclasses import dataclass, replace
from itertools import groupby
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from app.models.catalog import QuotableItem, VariantKind, item_key
from app.models.catalog_link import CatalogLink
from app.models.quote import (
    MAX_LINES,
    MAX_QUANTITY,
    AiOutcome,
    DeliveryInput,
    LineStatus,
    Quote,
    QuoteLine,
    QuoteOrigin,
    QuoteStatus,
)
from app.repositories import catalog_links as link_repository
from app.repositories import quotes as quote_repository
from app.repositories import sections as section_repository
from app.services import catalog, photos

logger = logging.getLogger("pedidofacil.catalog_orders")

MAX_ITEMS = MAX_LINES  # FR-008: hasta 30 ítems distintos
# «Hoy» para la fecha de entrega es el día en Colombia, como en la regla de la IA. Sin depender de
# `app.templating`, que carga la capa web.
_COLOMBIA = ZoneInfo("America/Bogota")
UNAVAILABLE_FALLBACK = "Un producto que ya no está disponible"
# «producto» o «producto:variante», «x» y la cantidad. [0-9] y no \d, que acepta dígitos no latinos.
_SELECTED = re.compile(r"(?P<key>[0-9]{1,10}(?::[0-9]{1,10})?)x(?P<quantity>[0-9]{1,3})")
# Un toque en la página (research R4): «mas» es «Agregar» y «+», «menos» resta uno.
_OPERATION = re.compile(r"(?P<action>mas|menos|quitar):(?P<key>[0-9]{1,10}(?::[0-9]{1,10})?)")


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


def is_well_formed(values: list[str]) -> bool:
    """La selección que vuelve del resumen se entiende entera: «7x2» o «7:3x1», cantidades de 1 a
    999, sin repetidos y hasta 30 ítems.

    El resumen la arma el servidor, así que algo malformado es manipulación: el pedido se rechaza
    en lugar de ignorar en silencio lo que no se entiende (FR-025).
    """
    keys: set[str] = set()
    for value in values:
        match = _SELECTED.fullmatch(value)
        if match is None or match["key"] in keys or not 1 <= int(match["quantity"]) <= MAX_QUANTITY:
            return False
        keys.add(match["key"])
    return len(keys) <= MAX_ITEMS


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


@dataclass(frozen=True)
class CatalogOption:
    """Algo que se agrega con su propio botón: un producto sin presentaciones o una presentación."""

    item_key: str
    label: str
    variant: str | None
    unit_price: int
    quantity: int

    @property
    def kind(self) -> str | None:
        """El tipo de la presentación («Tamaño»), del rótulo de `ProductVariant.label`."""
        return self.variant.partition(": ")[0] if self.variant else None

    @property
    def value(self) -> str | None:
        """El valor de la presentación sin su tipo («Mediana»)."""
        return self.variant.partition(": ")[2] if self.variant else None


@dataclass(frozen=True)
class CatalogProduct:
    """Una tarjeta del catálogo: el producto y lo que se puede agregar de él."""

    product_id: int
    name: str
    options: tuple[CatalogOption, ...]
    # La llave de su foto, o None para la imagen genérica; las presentaciones la comparten (FR-016).
    photo_key: str | None = None

    @property
    def single_kind(self) -> bool:
        """Todas sus presentaciones son del mismo tipo: cada fila puede decir solo su valor."""
        return len({option.kind for option in self.options}) == 1

    @property
    def prompt(self) -> str | None:
        """«Elige el tamaño», o el texto de su tipo, sobre sus presentaciones.

        Con presentaciones de varios tipos, «Elige una opción» (research R15 h).
        """
        if self.options[0].variant is None:
            return None
        kind = self.options[0].kind
        return _CHOOSE.get(kind or "", CHOOSE_ANY) if self.single_kind else CHOOSE_ANY


CHOOSE_ANY = "Elige una opción"
_CHOOSE = {
    VariantKind.TAMANO.label: "Elige el tamaño",
    VariantKind.SABOR.label: "Elige el sabor",
    VariantKind.PESO.label: "Elige el peso",
    VariantKind.COLOR.label: "Elige el color",
    VariantKind.MARCA.label: "Elige la marca",
}


# Las primeras tarjetas cargan su foto de inmediato; las demás, al acercarse (research R14 f).
EAGER_PHOTOS = 4
OTHERS_ANCHOR = "s-otros"
OTHERS_TITLE = "Otros"


@dataclass(frozen=True)
class CatalogGroup:
    """Un grupo del catálogo agrupado: una sección con productos disponibles, u «Otros» (R13)."""

    anchor: str
    title: str
    products: tuple[CatalogProduct, ...]


@dataclass(frozen=True)
class CatalogView:
    """Lo que muestra la página: el catálogo con las cantidades elegidas, y la selección con su
    total del catálogo vigente (escenario 4).

    `groups` vacío es una sola lista sin títulos (historia 3, escenario 3).
    """

    products: tuple[CatalogProduct, ...]
    selection: CatalogSelection
    priced: PricedSelection
    # El negocio del enlace: la dirección de cada foto lo lleva (/fotos/{negocio}/{llave}).
    business_id: int
    groups: tuple[CatalogGroup, ...] = ()

    @property
    def eager_photo_ids(self) -> frozenset[int]:
        """Las tarjetas que cargan su foto de inmediato: las primeras, en el orden de la página."""
        shown = [p for g in self.groups for p in g.products] if self.groups else self.products
        return frozenset(product.product_id for product in shown[:EAGER_PHOTOS])

    @property
    def at_limit(self) -> bool:
        """Ya hay 30 ítems distintos: no se puede agregar otro (FR-008)."""
        return len(self.selection.items) >= MAX_ITEMS


def selection_values(selection: CatalogSelection) -> list[str]:
    """La selección como va en la dirección: «7x2», «7:3x1» (research R4)."""
    return [f"{selected.item_key}x{selected.quantity}" for selected in selection.items]


def apply_operation(
    session: Session, selection: CatalogSelection, operation: str, *, business_id: int
) -> tuple[CatalogSelection, int | None]:
    """Aplica un toque a la selección y devuelve la nueva y el producto tocado.

    Una operación inválida, de un ítem que no es cotizable en el negocio o que pasaría de 30
    ítems distintos no cambia nada; la cantidad no pasa de 999 (FR-008, FR-021). El producto es
    `None` si la operación no nombra un ítem del negocio.
    """
    match = _OPERATION.fullmatch(operation)
    if match is None:
        return selection, None
    quotable = {
        item_key(item): item
        for item in catalog.list_quotable_items(session, business_id=business_id)
    }
    key, action = match["key"], match["action"]
    item = quotable.get(key)
    if item is None:
        return selection, None
    items = list(selection.items)
    index = next((n for n, selected in enumerate(items) if selected.item_key == key), None)
    if index is None:
        if action == "mas" and len(items) < MAX_ITEMS:
            items.append(SelectedItem(key, 1))
    elif action == "mas":
        items[index] = replace(items[index], quantity=min(items[index].quantity + 1, MAX_QUANTITY))
    elif action == "menos" and items[index].quantity > 1:
        items[index] = replace(items[index], quantity=items[index].quantity - 1)
    else:  # «quitar», o «menos» con cantidad 1
        del items[index]
    return CatalogSelection(tuple(items)), item.product_id


def catalog_view(session: Session, selection: CatalogSelection, *, business_id: int) -> CatalogView:
    """El catálogo del negocio con lo elegido, en el orden de `list_quotable_items`.

    Lo que no es cotizable en el negocio no aparece ni suma (FR-021).
    """
    quantities = {selected.item_key: selected.quantity for selected in selection.items}
    items = catalog.list_quotable_items(session, business_id=business_id)
    keys = photos.photo_keys(session, business_id=business_id)  # sin el contenido (ADR 0008)
    products: list[CatalogProduct] = []
    for product_id, group in groupby(items, key=lambda item: item.product_id):
        options = tuple(_option(item, quantities) for item in group)
        name = options[0].label.partition(" — ")[0]
        products.append(CatalogProduct(product_id, name, options, keys.get(product_id)))
    priced = price_selection(session, selection, business_id=business_id)
    groups = _groups(session, products, business_id=business_id)
    return CatalogView(tuple(products), selection, priced, business_id, groups)


def _groups(
    session: Session, products: list[CatalogProduct], *, business_id: int
) -> tuple[CatalogGroup, ...]:
    """Las secciones del negocio en su orden, solo con productos disponibles, y «Otros» al final.

    Solo cuenta lo que ya es cotizable (escenario 4, C1): una sección sin productos disponibles
    no aparece. Sin ningún producto disponible con sección, ningún grupo (escenario 3).
    """
    placed = section_repository.product_sections(session, business_id=business_id)
    by_section: dict[int, list[CatalogProduct]] = {}
    others: list[CatalogProduct] = []
    for product in products:
        section_id = placed.get(product.product_id)
        if section_id is None:
            others.append(product)
        else:
            by_section.setdefault(section_id, []).append(product)
    if not by_section:
        return ()
    groups = [
        CatalogGroup(f"s-{section.id}", section.name, tuple(by_section[section.id]))
        for section in section_repository.list_sections(session, business_id=business_id)
        if section.id in by_section
    ]
    if others:
        groups.append(CatalogGroup(OTHERS_ANCHOR, OTHERS_TITLE, tuple(others)))
    return tuple(groups)


def _option(item: QuotableItem, quantities: dict[str, int]) -> CatalogOption:
    key = item_key(item)
    return CatalogOption(
        item_key=key,
        label=item.label,
        variant=item.label.partition(" — ")[2] or None,
        unit_price=item.unit_price,
        quantity=quantities.get(key, 0),
    )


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
    if business_id != link.business_id:
        raise ValueError("el negocio no es el del enlace")
    existing = quote_repository.find_quote_by_order_key(session, order_key, business_id=business_id)
    if existing is not None:
        return AlreadyPlaced(existing)
    priced = price_selection(session, selection, business_id=business_id)
    refusal = _refusal(selection, priced, seen_total=seen_total)
    if refusal is not None:
        return refusal
    link_id = link.id
    if link_id is None or not link_repository.claim_quote_slot(session, link_id, now=now):
        session.rollback()
        return LinkLimitReached()
    quote = _new_quote(
        link, priced, business_id=business_id, order_key=order_key, delivery=delivery, now=now
    )
    try:
        # En la misma transacción que el contador: si guardar falla, se deshacen los dos.
        quote.number = quote_repository.next_quote_number(session, business_id=business_id)
        saved = quote_repository.save_quote(session, quote)
    except IntegrityError:
        session.rollback()
        # Dos toques que llegaron a la vez: la restricción única dejó pasar solo al primero.
        existing = quote_repository.find_quote_by_order_key(
            session, order_key, business_id=business_id
        )
        if existing is None:
            raise
        return AlreadyPlaced(existing)
    # Solo conteos y el canal: nunca el token, el chat, el usuario ni el contenido (principio VI).
    logger.info(
        "Cotización del catálogo guardada: cotización=%s líneas=%s canal=%s",
        saved.number,
        len(saved.lines),
        link.channel,
    )
    return CatalogQuoteSaved(saved, link.channel, link.chat_ref, link.customer_username)


def _refusal(
    selection: CatalogSelection, priced: PricedSelection, *, seen_total: int
) -> EmptySelection | ItemsUnavailable | PriceChanged | None:
    """Por qué no se puede guardar todavía, en el orden del contrato; None si se puede."""
    if not selection.items:
        return EmptySelection()
    if priced.unavailable:
        return ItemsUnavailable(priced.unavailable)
    if priced.total != seen_total:
        return PriceChanged(priced.total)
    return None


def _new_quote(  # noqa: PLR0913  (todo por nombre)
    link: CatalogLink,
    priced: PricedSelection,
    *,
    business_id: int,
    order_key: str,
    delivery: DeliveryInput,
    now: datetime.datetime,
) -> Quote:
    """La cotización con todas sus líneas listas y la entrega que eligió el cliente."""
    return Quote(
        business_id=business_id,
        number=0,  # lo asigna next_quote_number antes de guardar
        status=QuoteStatus.BORRADOR,
        customer_message="",
        created_at=now,
        ai_outcome=AiOutcome.NOT_USED,
        origin=QuoteOrigin.CATALOGO,
        order_key=order_key,
        catalog_link_id=link.id,
        delivery_date=delivery.parsed_date,
        # Una fecha anterior a hoy queda por confirmar, como `resolve_delivery_date` para la IA.
        delivery_date_needs_review=_is_past(delivery.parsed_date, now),
        delivery_time=delivery.parsed_time,
        delivery_mode=delivery.parsed_mode,
        delivery_address=delivery.parsed_address,
        # quote_id lo pone la relación al guardar, como en quote_message.
        lines=[
            QuoteLine(**_line_fields(line, business_id=business_id, position=position))
            for position, line in enumerate(priced.lines, start=1)
        ],
    )


def _is_past(date: datetime.date | None, now: datetime.datetime) -> bool:
    """La fecha ya pasó en Colombia: el cliente pudo equivocarse y el dueño la confirma."""
    return date is not None and date < now.astimezone(_COLOMBIA).date()


def find_placed_quote(
    session: Session, link: CatalogLink, order_key: str, *, business_id: int
) -> Quote | None:
    """La cotización que guardó este enlace con ese `order_key`, o None (research R5).

    Un `order_key` de otro enlace o inventado da None: la confirmación no revela cotizaciones
    ajenas. `business_id` va por nombre, como en todo servicio desde PED-112: la cotización tiene
    que ser de ese negocio y de este enlace.
    """
    quote = quote_repository.find_quote_by_order_key(session, order_key, business_id=business_id)
    if quote is None or quote.catalog_link_id != link.id:
        return None
    return quote


def _line_fields(line: PricedLine, *, business_id: int, position: int) -> dict[str, Any]:
    """Una línea lista, con la etiqueta y el precio vigentes: nunca por revisar (SC-002)."""
    return {
        "business_id": business_id,
        "position": position,
        "status": LineStatus.LISTA,
        "product_id": line.product_id,
        "variant_id": line.variant_id,
        "label": line.label,
        "unit_price": line.unit_price,
        "quantity": line.quantity,
    }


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
    "find_placed_quote",
    "is_well_formed",
    "parse_selection",
    "place_catalog_order",
    "price_selection",
]
