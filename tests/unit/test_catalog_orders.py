"""Selección y precios del catálogo (PED-118, ciclo A3; research R4 y R6)."""

import datetime

import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.models.business import Business
from app.models.catalog import Product, ProductInput, ProductVariant
from app.models.catalog_link import CatalogLink, Channel
from app.models.quote import AiOutcome, DeliveryInput, LineStatus, Quote, QuoteOrigin
from app.repositories import quotes as quote_repository
from app.services import catalog, catalog_links
from app.services.catalog_orders import (
    UNAVAILABLE_FALLBACK,
    AlreadyPlaced,
    CatalogOrderResult,
    CatalogQuoteSaved,
    CatalogSelection,
    EmptySelection,
    ItemsUnavailable,
    LinkLimitReached,
    PriceChanged,
    SelectedItem,
    apply_operation,
    is_well_formed,
    parse_selection,
    place_catalog_order,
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
    expresión de la selección, falla el caso del dígito árabe («\\u0667x1») con `AssertionError:
    assert CatalogSelect... == CatalogSelect...`.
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


# Ciclo A4: el pedido (FR-009 a FR-012, SC-002, SC-003; research R5 a R7)

NOW = datetime.datetime(2026, 12, 23, 20, 0, tzinfo=datetime.UTC)
NO_DELIVERY = DeliveryInput()


def _link(session: Session, *, business_id: int = 1, chat_ref: str = "555") -> CatalogLink:
    token = catalog_links.issue_link(
        session,
        business_id=business_id,
        channel=Channel.TELEGRAM,
        chat_ref=chat_ref,
        customer_username="ana_reposteria",
        now=NOW,
    )
    link = catalog_links.resolve_link(session, token, now=NOW)
    assert link is not None
    return link


def _two_items(ref: ReferenceCatalog) -> CatalogSelection:
    return _selection((f"{ref.torta_id}:{ref.mediana_id}", 2), (str(ref.cafe_id), 1))


TWO_ITEMS_TOTAL = 2 * 45000 + 3500


def _order(  # noqa: PLR0913  (valores por defecto para cada prueba)
    session: Session,
    link: CatalogLink,
    selection: CatalogSelection,
    *,
    seen_total: int,
    order_key: str = "llave-1",
    delivery: DeliveryInput = NO_DELIVERY,
) -> CatalogOrderResult:
    return place_catalog_order(
        session,
        link,
        selection,
        business_id=link.business_id,
        seen_total=seen_total,
        order_key=order_key,
        delivery=delivery,
        now=NOW,
    )


def _quotes(session: Session) -> list[Quote]:
    return list(session.exec(select(Quote)).all())


def _counter(session: Session, business_id: int = 1) -> int:
    return session.exec(select(Business.last_quote_number).where(Business.id == business_id)).one()


def _link_count(session: Session, link: CatalogLink) -> int:
    return session.exec(select(CatalogLink.quote_count).where(CatalogLink.id == link.id)).one()


def test_escenario_6_se_guarda_sin_ia_con_precios_vigentes_y_todo_listo(
    session: Session, ref: ReferenceCatalog
) -> None:
    link = _link(session)
    delivery = DeliveryInput(date="2026-12-26", mode="domicilio", address="Calle 10 # 5-20")

    result = _order(session, link, _two_items(ref), seen_total=TWO_ITEMS_TOTAL, delivery=delivery)

    assert isinstance(result, CatalogQuoteSaved)
    quote = result.quote
    assert quote.origin == QuoteOrigin.CATALOGO
    assert quote.ai_outcome == AiOutcome.NOT_USED
    assert quote.ai_duration_ms is None
    assert quote.number == 1
    assert quote.order_key == "llave-1"
    assert quote.catalog_link_id == link.id
    assert [(line.label, line.unit_price, line.quantity, line.status) for line in quote.lines] == [
        ("Torta de chocolate — Tamaño: Mediana", 45000, 2, LineStatus.LISTA),
        ("Café", 3500, 1, LineStatus.LISTA),
    ]
    assert all(line.review_reason is None for line in quote.lines)  # SC-002
    assert quote.delivery_date == datetime.date(2026, 12, 26)
    assert quote.delivery_mode == "domicilio"
    assert quote.delivery_address == "Calle 10 # 5-20"
    assert (result.channel, result.chat_ref, result.customer_username) == (
        "telegram",
        "555",
        "ana_reposteria",
    )
    assert _link_count(session, link) == 1


def test_sin_datos_de_entrega_tambien_se_guarda(session: Session, ref: ReferenceCatalog) -> None:
    result = _order(session, _link(session), _two_items(ref), seen_total=TWO_ITEMS_TOTAL)

    assert isinstance(result, CatalogQuoteSaved)
    assert result.quote.delivery_date is None
    assert result.quote.delivery_mode is None


def test_si_el_precio_cambio_no_se_guarda_ni_gasta_numero_ni_contador(
    session: Session, ref: ReferenceCatalog
) -> None:
    """Sensibilidad verificada por mutación el 2026-12-23: sin comparar el total vigente con
    `seen_total`, falla con `AssertionError: assert CatalogQuoteSaved(...) ==
    PriceChanged(total=93500)`.
    """
    link = _link(session)

    result = _order(session, link, _two_items(ref), seen_total=TWO_ITEMS_TOTAL - 1000)

    assert result == PriceChanged(total=TWO_ITEMS_TOTAL)
    assert _quotes(session) == []
    assert _counter(session) == 0
    assert _link_count(session, link) == 0


def test_si_un_item_ya_no_esta_no_se_guarda_y_se_nombra(
    session: Session, ref: ReferenceCatalog
) -> None:
    link = _link(session)
    cafe = session.get(Product, ref.cafe_id)
    assert cafe is not None
    cafe.is_active = False
    session.add(cafe)
    session.commit()

    result = _order(session, link, _two_items(ref), seen_total=TWO_ITEMS_TOTAL)

    assert result == ItemsUnavailable(labels=("Café",))
    assert _quotes(session) == []
    assert _counter(session) == 0
    assert _link_count(session, link) == 0


def test_el_mismo_pedir_cotizacion_dos_veces_deja_una_sola(
    session: Session, ref: ReferenceCatalog
) -> None:
    """Sensibilidad verificada por mutación el 2026-12-23: sin buscar el `order_key` primero y sin
    capturar `IntegrityError`, falla con `sqlite3.IntegrityError: UNIQUE constraint failed:
    quote.business_id, quote.order_key`.
    """
    link = _link(session)

    first = _order(session, link, _two_items(ref), seen_total=TWO_ITEMS_TOTAL)
    second = _order(session, link, _two_items(ref), seen_total=TWO_ITEMS_TOTAL)

    assert isinstance(first, CatalogQuoteSaved)
    assert isinstance(second, AlreadyPlaced)
    assert second.quote.id == first.quote.id
    assert len(_quotes(session)) == 1
    assert _counter(session) == 1
    assert _link_count(session, link) == 1


def test_el_sexto_pedido_con_el_mismo_enlace_se_rechaza(
    session: Session, ref: ReferenceCatalog
) -> None:
    """Sensibilidad verificada por mutación el 2026-12-23: sin `quote_count < 5` en
    `claim_quote_slot`, falla con `sqlite3.IntegrityError: CHECK constraint failed:
    ck_catalog_link_quote_count`.
    """
    link = _link(session)
    for n in range(5):
        result = _order(
            session, link, _two_items(ref), seen_total=TWO_ITEMS_TOTAL, order_key=f"k{n}"
        )
        assert isinstance(result, CatalogQuoteSaved)

    sixth = _order(session, link, _two_items(ref), seen_total=TWO_ITEMS_TOTAL, order_key="k5")

    assert sixth == LinkLimitReached()
    assert len(_quotes(session)) == 5
    assert _counter(session) == 5
    assert _link_count(session, link) == 5


def test_el_doble_toque_del_quinto_pedido_da_la_misma_cotizacion_y_no_el_limite(
    session: Session, ref: ReferenceCatalog
) -> None:
    """Sensibilidad verificada por mutación el 2026-12-23: con el `order_key` comprobado después del
    límite, falla con `assert False` (`isinstance(LinkLimitReached(), AlreadyPlaced)`).
    """
    # El order_key se comprueba antes que el límite: el reintento del quinto no es un sexto.
    link = _link(session)
    for n in range(5):
        result = _order(
            session, link, _two_items(ref), seen_total=TWO_ITEMS_TOTAL, order_key=f"k{n}"
        )
        assert isinstance(result, CatalogQuoteSaved)
    fifth = result
    assert isinstance(fifth, CatalogQuoteSaved)

    retry = _order(session, link, _two_items(ref), seen_total=TWO_ITEMS_TOTAL, order_key="k4")

    assert isinstance(retry, AlreadyPlaced)
    assert retry.quote.id == fifth.quote.id
    assert len(_quotes(session)) == 5
    assert _link_count(session, link) == 5


def test_reintentar_un_pedido_guardado_tras_un_cambio_de_precio_da_la_cotizacion_original(
    session: Session, ref: ReferenceCatalog
) -> None:
    """Sensibilidad verificada por mutación el 2026-12-23: con el `order_key` comprobado después del
    precio, falla con `assert False` (`isinstance(PriceChanged(total=94000), AlreadyPlaced)`).
    """
    # El order_key se comprueba antes que el precio: el pedido ya existe con el precio de entonces.
    link = _link(session)
    first = _order(session, link, _two_items(ref), seen_total=TWO_ITEMS_TOTAL)
    assert isinstance(first, CatalogQuoteSaved)
    cafe = session.get(Product, ref.cafe_id)
    assert cafe is not None
    cafe.price = 4000
    session.add(cafe)
    session.commit()

    retry = _order(session, link, _two_items(ref), seen_total=TWO_ITEMS_TOTAL)

    assert isinstance(retry, AlreadyPlaced)
    assert retry.quote.id == first.quote.id
    assert [line.unit_price for line in retry.quote.lines] == [45000, 3500]
    assert len(_quotes(session)) == 1
    assert _counter(session) == 1


def test_una_seleccion_vacia_no_guarda_nada(session: Session, ref: ReferenceCatalog) -> None:
    link = _link(session)

    result = _order(session, link, _selection(), seen_total=0)

    assert result == EmptySelection()
    assert _quotes(session) == []
    assert _link_count(session, link) == 0


def test_un_enlace_de_otro_negocio_no_cotiza_productos_ajenos(
    session: Session, ref: ReferenceCatalog
) -> None:
    other = add_business(session, "Negocio B")
    link = _link(session, business_id=other)

    result = _order(session, link, _selection((str(ref.cafe_id), 1)), seen_total=3500)

    assert result == ItemsUnavailable(labels=(UNAVAILABLE_FALLBACK,))
    assert _quotes(session) == []


def test_la_cotizacion_queda_en_el_negocio_del_enlace_con_su_numero(
    session: Session, ref: ReferenceCatalog
) -> None:
    other = add_business(session, "Negocio B", last_quote_number=40)
    other_ref = seed_reference_catalog(session, business_id=other)
    link = _link(session, business_id=other)

    result = _order(session, link, _selection((str(other_ref.cafe_id), 1)), seen_total=3500)

    assert isinstance(result, CatalogQuoteSaved)
    assert result.quote.business_id == other
    assert result.quote.number == 41
    assert [line.business_id for line in result.quote.lines] == [other]


def test_un_negocio_distinto_del_del_enlace_es_un_error_de_programacion(
    session: Session, ref: ReferenceCatalog
) -> None:
    """Sensibilidad verificada por mutación el 2026-12-23: sin comparar `business_id` con el del
    enlace, falla con `Failed: DID NOT RAISE ValueError`.
    """
    other = add_business(session, "Negocio B")
    link = _link(session)

    with pytest.raises(ValueError, match="negocio"):
        place_catalog_order(
            session,
            link,
            _two_items(ref),
            business_id=other,
            seen_total=TWO_ITEMS_TOTAL,
            order_key="llave-1",
            delivery=NO_DELIVERY,
            now=NOW,
        )

    assert _quotes(session) == []
    assert _link_count(session, link) == 0


def test_un_error_de_integridad_que_no_es_la_llave_repetida_no_se_disfraza(
    session: Session, ref: ReferenceCatalog, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sensibilidad verificada por mutación el 2026-12-23: devolviendo un resultado en lugar de
    volver a lanzar el error cuando no hay cotización con ese `order_key`, falla con `Failed: DID
    NOT RAISE IntegrityError`.
    """
    # Solo una cotización existente con ese order_key justifica responder AlreadyPlaced.
    link = _link(session)

    def failing_save(*_args: object, **_kwargs: object) -> Quote:
        raise IntegrityError("INSERT INTO quote", {}, Exception("otra restricción"))

    monkeypatch.setattr(quote_repository, "save_quote", failing_save)

    with pytest.raises(IntegrityError):
        _order(session, link, _two_items(ref), seen_total=TWO_ITEMS_TOTAL)

    assert _quotes(session) == []
    assert _link_count(session, link) == 0


# Patrones acotados (alerta de CodeQL «Polynomial regular expression» del PR #40). Con fullmatch
# el costo ya era lineal; acotar las repeticiones es defensa en profundidad y alinea el patrón con
# lo que genera el servidor: ids de hasta 10 cifras (el entero de PostgreSQL llega a 2 147 483 647)
# y cantidades de hasta 3 (MAX_QUANTITY = 999).

LONG_ID = 12345678901  # 11 cifras: más que cualquier id de PostgreSQL


def test_una_cantidad_de_mas_de_3_cifras_se_descarta_aunque_valga_menos_de_999() -> None:
    """El límite viene de la alerta de CodeQL del PR #40. El servidor nunca genera «7x0002»: la
    cantidad va sin ceros a la izquierda y llega como mucho a 999."""
    assert parse_selection(["7x0002"]).items == ()
    assert is_well_formed(["7x0002"]) is False


def test_una_clave_de_11_cifras_se_descarta_al_leer_y_al_validar() -> None:
    """El límite viene de la alerta de CodeQL del PR #40. El servidor nunca genera una clave de 11
    cifras: los ids de PostgreSQL no pasan de 2 147 483 647 (10 cifras)."""
    assert parse_selection([f"{LONG_ID}x1"]).items == ()
    assert is_well_formed([f"{LONG_ID}x1"]) is False


def test_una_operacion_con_una_clave_de_11_cifras_no_agrega_nada(session: Session) -> None:
    """El límite viene de la alerta de CodeQL del PR #40; el servidor nunca genera esa clave.

    El producto existe con ese id (SQLite admite enteros de 64 bits): así la prueba falla por el
    patrón y no porque el ítem no esté en el catálogo.
    """
    session.add(Product(id=LONG_ID, business_id=1, name="Pan", name_key="pan", price=1500))
    session.commit()

    selection, product_id = apply_operation(
        session, CatalogSelection(()), f"mas:{LONG_ID}", business_id=1
    )

    assert selection.items == ()
    assert product_id is None
