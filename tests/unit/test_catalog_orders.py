"""Selección y precios del catálogo (PED-118, ciclo A3; research R4 y R6)."""

import pytest
from sqlmodel import Session

from app.models.catalog import Product, ProductInput, ProductVariant
from app.services import catalog
from app.services.catalog_orders import (
    UNAVAILABLE_FALLBACK,
    CatalogSelection,
    SelectedItem,
    parse_selection,
    price_selection,
)
from tests.doubles import ReferenceCatalog, add_business, seed_reference_catalog

MEDIANA = "Torta de chocolate — Tamaño: Mediana"
GRANDE = "Torta de chocolate — Tamaño: Grande"


@pytest.fixture
def ref(session: Session) -> ReferenceCatalog:
    return seed_reference_catalog(session)


def _selection(*items: tuple[str, int]) -> CatalogSelection:
    return CatalogSelection(tuple(SelectedItem(key, quantity) for key, quantity in items))


# (a) Leer la selección de la dirección


def test_lee_productos_y_presentaciones_con_su_cantidad() -> None:
    selection = parse_selection(["7x2", "7:3x1"])

    assert selection == _selection(("7", 2), ("7:3", 1))


@pytest.mark.parametrize(
    "value",
    [
        "7",
        "x2",
        "7x",
        "7x0",
        "7x1000",
        "7x-1",
        "a:3x1",
        "7:x1",
        "7:3:4x1",
        " 7x1",
        "7x1 ",
        "\u0667x1",
    ],
)
def test_descarta_lo_invalido_y_las_cantidades_fuera_de_1_a_999(value: str) -> None:
    """Sensibilidad verificada por mutación el 2026-12-23: con `\\d` en lugar de `[0-9]` en la
    expresión de la selección, falla el caso del dígito árabe («\\u0667x1») con
    `AssertionError: assert CatalogSelect... == CatalogSelect...`.
    """
    assert parse_selection([value, "5x1"]) == _selection(("5", 1))


def test_un_item_repetido_queda_una_vez_con_la_primera_cantidad() -> None:
    """Sensibilidad verificada por mutación el 2026-12-23: sin descartar los repetidos, falla con
    `AssertionError: assert CatalogSelect... == CatalogSelect...`.
    """
    assert parse_selection(["7x2", "5x1", "7x9"]) == _selection(("7", 2), ("5", 1))


def test_se_queda_con_los_primeros_30_items() -> None:
    """Sensibilidad verificada por mutación el 2026-12-23: sin el corte a 30, falla con
    `AssertionError: assert ['1', '2', ...] == ['1', '2', ...]`.
    """
    selection = parse_selection([f"{n}x1" for n in range(1, 41)])

    assert [item.item_key for item in selection.items] == [str(n) for n in range(1, 31)]


def test_cantidades_limite_1_y_999_son_validas() -> None:
    assert parse_selection(["7x1", "8x999"]) == _selection(("7", 1), ("8", 999))


# (b) y (c) Precios del catálogo vigente


def test_pone_la_etiqueta_y_el_precio_del_catalogo_y_suma_el_total(
    session: Session, ref: ReferenceCatalog
) -> None:
    selection = _selection((f"{ref.torta_id}:{ref.mediana_id}", 2), (str(ref.cafe_id), 3))

    priced = price_selection(session, selection, business_id=1)

    assert [(line.label, line.unit_price, line.quantity) for line in priced.lines] == [
        (MEDIANA, 45000, 2),
        ("Café", 3500, 3),
    ]
    assert priced.total == 2 * 45000 + 3 * 3500
    assert priced.count == 5
    assert priced.unavailable == ()


def test_una_presentacion_con_precio_propio_usa_ese_precio(
    session: Session, ref: ReferenceCatalog
) -> None:
    priced = price_selection(
        session, _selection((f"{ref.torta_id}:{ref.grande_id}", 1)), business_id=1
    )

    assert [(line.label, line.unit_price) for line in priced.lines] == [(GRANDE, 60000)]


def test_una_presentacion_sin_precio_propio_usa_el_precio_vigente_de_su_producto(
    session: Session, ref: ReferenceCatalog
) -> None:
    # Regla de hoy, effective_price (app/services/catalog.py): sin precio propio, el del producto.
    torta = session.get(Product, ref.torta_id)
    assert torta is not None
    torta.price = 47000
    session.add(torta)
    session.commit()

    priced = price_selection(
        session, _selection((f"{ref.torta_id}:{ref.mediana_id}", 1)), business_id=1
    )

    assert [(line.label, line.unit_price) for line in priced.lines] == [(MEDIANA, 47000)]


def test_un_producto_con_presentaciones_no_se_cotiza_sin_elegir_una(
    session: Session, ref: ReferenceCatalog
) -> None:
    priced = price_selection(session, _selection((str(ref.torta_id), 1)), business_id=1)

    assert priced.lines == ()
    assert priced.unavailable == ("Torta de chocolate",)


# (d) Lo que ya no está, y lo de otro negocio (FR-021)


def test_un_producto_desactivado_queda_como_no_disponible_con_su_nombre(
    session: Session, ref: ReferenceCatalog
) -> None:
    cafe = session.get(Product, ref.cafe_id)
    assert cafe is not None
    cafe.is_active = False
    session.add(cafe)
    session.commit()
    selection = _selection((str(ref.cafe_id), 1), (f"{ref.torta_id}:{ref.mediana_id}", 1))

    priced = price_selection(session, selection, business_id=1)

    assert [line.label for line in priced.lines] == [MEDIANA]
    assert priced.unavailable == ("Café",)
    assert priced.total == 45000


def test_una_presentacion_desactivada_queda_como_no_disponible_con_su_nombre(
    session: Session, ref: ReferenceCatalog
) -> None:
    mediana = session.get(ProductVariant, ref.mediana_id)
    assert mediana is not None
    mediana.is_active = False
    session.add(mediana)
    session.commit()

    priced = price_selection(
        session, _selection((f"{ref.torta_id}:{ref.mediana_id}", 1)), business_id=1
    )

    assert priced.lines == ()
    assert priced.unavailable == (MEDIANA,)


def test_un_producto_de_otro_negocio_no_se_cotiza_ni_revela_su_nombre(
    session: Session, ref: ReferenceCatalog
) -> None:
    """Sensibilidad verificada por mutación el 2026-12-23: buscando el nombre sin filtrar por
    negocio (`session.get(Product, …)`), falla con `AssertionError: assert ('Producto secreto de
    B',) == ('Un producto... disponible',)`.
    """
    other = add_business(session, "Negocio B")
    secret = catalog.create_product(
        session, ProductInput(name="Producto secreto de B", price=9900), business_id=other
    )

    priced = price_selection(session, _selection((str(secret.id), 1)), business_id=1)

    assert priced.lines == ()
    assert priced.unavailable == (UNAVAILABLE_FALLBACK,)
    assert priced.total == 0


def test_una_seleccion_vacia_no_tiene_lineas_ni_total(
    session: Session, ref: ReferenceCatalog
) -> None:
    priced = price_selection(session, _selection(), business_id=1)

    assert priced.lines == ()
    assert priced.unavailable == ()
    assert priced.total == 0
