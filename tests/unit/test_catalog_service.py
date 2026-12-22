"""Servicio del catálogo sobre SQLite en memoria (contracts/catalog-service.md)."""

import pytest
from sqlmodel import Session, select

from app.models.catalog import Product, ProductInput, ProductVariant, VariantInput
from app.repositories import catalog as catalog_repository
from app.services import catalog
from app.services.catalog import (
    DuplicateProductError,
    DuplicateVariantError,
    ProductNotFoundError,
)
from tests.doubles import BOTH_WAYS, TwoBusinesses, add_business


def product_input(
    name: str = "Brownie",
    *,
    price: str = "5000",
    description: str = "",
    tracks_inventory: bool = False,
) -> ProductInput:
    return ProductInput.model_validate(
        {
            "name": name,
            "price": price,
            "description": description,
            "tracks_inventory": tracks_inventory,
        }
    )


def test_crear_producto_guarda_la_clave_normalizada_y_queda_activo(session: Session) -> None:
    product = catalog.create_product(
        session,
        product_input("  Brownie  de Chocolate ", price="5.000", tracks_inventory=True),
        business_id=1,
    )

    assert product.id is not None
    assert product.name == "Brownie de Chocolate"
    assert product.name_key == "brownie de chocolate"
    assert product.price == 5000
    assert product.tracks_inventory is True
    assert product.is_active is True


def test_crear_producto_con_nombre_activo_repetido_falla(session: Session) -> None:
    catalog.create_product(session, product_input("Brownie"), business_id=1)

    with pytest.raises(DuplicateProductError):
        catalog.create_product(session, product_input("brownie "), business_id=1)


def test_crear_producto_distingue_la_enie(session: Session) -> None:
    catalog.create_product(session, product_input("Piña"), business_id=1)

    product = catalog.create_product(session, product_input("Pina"), business_id=1)

    assert product.name == "Pina"


def test_producto_inactivo_no_impide_crear_otro_con_el_mismo_nombre(session: Session) -> None:
    old = catalog.create_product(session, product_input("Brownie"), business_id=1)
    old.is_active = False
    session.add(old)
    session.commit()

    new = catalog.create_product(session, product_input("Brownie"), business_id=1)

    assert new.id != old.id
    assert new.is_active is True


def test_listar_productos_ordena_por_nombre_y_oculta_inactivos(session: Session) -> None:
    for name in ["torta", "Arequipe", "brownie"]:
        catalog.create_product(session, product_input(name), business_id=1)
    inactive = catalog.create_product(session, product_input("Bocadillo"), business_id=1)
    inactive.is_active = False
    session.add(inactive)
    session.commit()

    active_names = [product.name for product in catalog.list_products(session, business_id=1)]
    all_names = [
        product.name
        for product in catalog.list_products(session, include_inactive=True, business_id=1)
    ]

    assert active_names == ["Arequipe", "brownie", "torta"]
    assert all_names == ["Arequipe", "Bocadillo", "brownie", "torta"]


def test_obtener_producto_existente(session: Session) -> None:
    created = catalog.create_product(session, product_input("Brownie"), business_id=1)
    assert created.id is not None

    assert catalog.get_product(session, created.id, business_id=1).name == "Brownie"


def test_obtener_producto_inexistente_falla(session: Session) -> None:
    with pytest.raises(ProductNotFoundError):
        catalog.get_product(session, 999, business_id=1)


def test_guardados_simultaneos_con_el_mismo_nombre_los_frena_la_base(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Simula dos peticiones que pasan la verificación previa a la vez: solo queda el índice.
    monkeypatch.setattr(
        catalog_repository, "find_active_product_by_key", lambda *_args, **_kwargs: None
    )
    catalog.create_product(session, product_input("Brownie"), business_id=1)

    with pytest.raises(DuplicateProductError):
        catalog.create_product(session, product_input("Brownie"), business_id=1)

    # Tras el rollback la sesión sigue usable.
    assert [product.name for product in catalog.list_products(session, business_id=1)] == [
        "Brownie"
    ]


# Variantes y fuente de precios (T020)


def variant_input(kind: str = "peso", value: str = "500 g", price: str = "") -> VariantInput:
    return VariantInput.model_validate({"kind": kind, "value": value, "price": price})


def create(session: Session, name: str, price: str = "18000") -> Product:
    return catalog.create_product(session, product_input(name, price=price), business_id=1)


def product_id(product: Product) -> int:
    assert product.id is not None
    return product.id


def deactivate(session: Session, item: Product | ProductVariant) -> None:
    item.is_active = False
    session.add(item)
    session.commit()


def test_agregar_variante_guarda_valor_limpio_y_clave_normalizada(session: Session) -> None:
    coffee = create(session, "Café")

    variant = catalog.add_variant(
        session, product_id(coffee), variant_input("peso", "  500   G ", "32.000"), business_id=1
    )

    assert variant.id is not None
    assert variant.product_id == coffee.id
    assert variant.kind == "peso"
    assert variant.value == "500 G"
    assert variant.value_key == "500 g"
    assert variant.price == 32000
    assert variant.is_active is True


def test_variante_repetida_en_el_mismo_producto_falla(session: Session) -> None:
    coffee = create(session, "Café")
    catalog.add_variant(session, product_id(coffee), variant_input("peso", "500 g"), business_id=1)

    with pytest.raises(DuplicateVariantError):
        catalog.add_variant(
            session, product_id(coffee), variant_input("peso", "500 G "), business_id=1
        )


def test_mismo_valor_con_distinto_tipo_se_permite(session: Session) -> None:
    shirt = create(session, "Camiseta")
    catalog.add_variant(session, product_id(shirt), variant_input("color", "Negro"), business_id=1)

    variant = catalog.add_variant(
        session, product_id(shirt), variant_input("marca", "Negro"), business_id=1
    )

    assert variant.kind == "marca"


def test_misma_variante_en_otro_producto_se_permite(session: Session) -> None:
    coffee = create(session, "Café")
    sugar = create(session, "Azúcar")
    catalog.add_variant(session, product_id(coffee), variant_input("peso", "500 g"), business_id=1)

    variant = catalog.add_variant(
        session, product_id(sugar), variant_input("peso", "500 g"), business_id=1
    )

    assert variant.product_id == sugar.id


def test_variante_inactiva_no_impide_agregar_otra_igual(session: Session) -> None:
    coffee = create(session, "Café")
    old = catalog.add_variant(
        session, product_id(coffee), variant_input("peso", "500 g"), business_id=1
    )
    deactivate(session, old)

    new = catalog.add_variant(
        session, product_id(coffee), variant_input("peso", "500 g"), business_id=1
    )

    assert new.id != old.id


def test_agregar_variante_a_producto_inexistente_falla(session: Session) -> None:
    with pytest.raises(ProductNotFoundError):
        catalog.add_variant(session, 999, variant_input(), business_id=1)


def test_variantes_simultaneas_iguales_las_frena_la_base(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(catalog_repository, "find_active_variant", lambda *_args, **_kwargs: None)
    coffee = create(session, "Café")
    catalog.add_variant(session, product_id(coffee), variant_input("peso", "500 g"), business_id=1)

    with pytest.raises(DuplicateVariantError):
        catalog.add_variant(
            session, product_id(coffee), variant_input("peso", "500 g"), business_id=1
        )

    # Tras el rollback la sesión sigue usable.
    assert catalog.get_product(session, product_id(coffee), business_id=1).name == "Café"


def test_cotizables_producto_sin_variantes_se_cotiza_con_su_precio(session: Session) -> None:
    brownie = create(session, "Brownie", price="5.000")

    items = catalog.list_quotable_items(session, business_id=1)

    assert [(i.product_id, i.variant_id, i.label, i.unit_price) for i in items] == [
        (brownie.id, None, "Brownie", 5000)
    ]


def test_cotizables_producto_con_variantes_se_cotiza_solo_por_variante(
    session: Session,
) -> None:
    coffee = create(session, "Café", price="18.000")
    small = catalog.add_variant(
        session, product_id(coffee), variant_input("peso", "250 g"), business_id=1
    )
    large = catalog.add_variant(
        session, product_id(coffee), variant_input("peso", "500 g", "32.000"), business_id=1
    )

    items = catalog.list_quotable_items(session, business_id=1)

    assert [(i.product_id, i.variant_id, i.label, i.unit_price) for i in items] == [
        (coffee.id, small.id, "Café — Peso: 250 g", 18000),
        (coffee.id, large.id, "Café — Peso: 500 g", 32000),
    ]


def test_cotizables_excluyen_inactivos_y_ordenan_por_etiqueta(session: Session) -> None:
    coffee = create(session, "Café", price="18.000")
    catalog.add_variant(
        session, product_id(coffee), variant_input("peso", "500 g", "32.000"), business_id=1
    )
    kilo = catalog.add_variant(
        session, product_id(coffee), variant_input("peso", "1 kg"), business_id=1
    )
    deactivate(session, kilo)

    arequipe = create(session, "Arequipe", price="9.000")
    catalog.add_variant(
        session, product_id(arequipe), variant_input("tamano", "Grande"), business_id=1
    )
    deactivate(session, arequipe)

    cake = create(session, "Torta", price="40.000")
    chocolate = catalog.add_variant(
        session, product_id(cake), variant_input("sabor", "Chocolate"), business_id=1
    )
    deactivate(session, chocolate)

    create(session, "Brownie", price="5.000")

    labels = [(i.label, i.unit_price) for i in catalog.list_quotable_items(session, business_id=1)]

    assert labels == [
        ("Brownie", 5000),
        ("Café — Peso: 500 g", 32000),
        # Sin variantes activas, la torta vuelve a cotizarse como producto.
        ("Torta", 40000),
    ]


# PED-112: las escrituras registran el negocio indicado (FR-002).


def test_crear_producto_y_variante_los_registra_en_el_negocio_indicado(session: Session) -> None:
    business = add_business(session, "Negocio B")

    product = catalog.create_product(session, product_input("Brownie"), business_id=business)
    variant = catalog.add_variant(
        session, product_id(product), variant_input(), business_id=business
    )

    assert product.business_id == business
    assert variant.business_id == business


# PED-112, ciclo 2 (T033): las lecturas del catálogo se limitan al negocio (FR-011, FR-013).
# Cada prueba va en los dos sentidos: A no ve lo de B y B no ve lo de A.

# Lo que cada negocio de `two_businesses` tiene activo, por nombre y con su precio cotizable.
ACTIVE_NAMES = {
    "a": ["Café", "Torta de chocolate"],
    "b": ["Pan de bono grande", "Pandebono", "Torta de chocolate"],
}
QUOTABLE = {
    "a": {("Café", 3500), ("Torta de chocolate — Tamaño: Mediana", 45000)},
    "b": {
        ("Pan de bono grande", 4000),
        ("Pandebono", 2200),
        ("Torta de chocolate — Tamaño: Mediana", 52000),
    },
}


@BOTH_WAYS
def test_la_lista_de_productos_de_un_negocio_no_trae_los_de_otro(
    session: Session, two_businesses: TwoBusinesses, viewer: str
) -> None:
    own, _other = two_businesses.seen_from(viewer)

    products = catalog.list_products(session, business_id=own.business_id)

    assert [product.name for product in products] == ACTIVE_NAMES[viewer]
    assert {product.business_id for product in products} == {own.business_id}


@BOTH_WAYS
def test_la_lista_con_inactivos_tampoco_trae_los_de_otro(
    session: Session, two_businesses: TwoBusinesses, viewer: str
) -> None:
    own, other = two_businesses.seen_from(viewer)
    for side in (own, other):
        product = session.get(Product, side.own_product_id)
        assert product is not None
        deactivate(session, product)

    products = catalog.list_products(session, business_id=own.business_id, include_inactive=True)

    assert sorted(product.name for product in products) == sorted(ACTIVE_NAMES[viewer])
    assert [product.is_active for product in products if product.id == own.own_product_id] == [
        False
    ]
    assert {product.business_id for product in products} == {own.business_id}


@BOTH_WAYS
def test_un_producto_de_otro_negocio_responde_como_inexistente(
    session: Session, two_businesses: TwoBusinesses, viewer: str
) -> None:
    own, other = two_businesses.seen_from(viewer)

    found = catalog.get_product(session, own.torta_id, business_id=own.business_id)

    assert (found.id, found.price) == (own.torta_id, own.torta_price)
    with pytest.raises(ProductNotFoundError):
        catalog.get_product(session, other.torta_id, business_id=own.business_id)


@BOTH_WAYS
def test_no_se_agrega_una_variante_a_un_producto_de_otro_negocio(
    session: Session, two_businesses: TwoBusinesses, viewer: str
) -> None:
    own, other = two_businesses.seen_from(viewer)

    with pytest.raises(ProductNotFoundError):
        catalog.add_variant(
            session,
            other.torta_id,
            variant_input("tamano", "Grande"),
            business_id=own.business_id,
        )

    variants = session.exec(
        select(ProductVariant).where(ProductVariant.product_id == other.torta_id)
    ).all()
    assert [variant.value for variant in variants] == ["Mediana"]


def test_el_mismo_nombre_activo_se_crea_en_dos_negocios(session: Session) -> None:
    """La unicidad del nombre entre activos se verifica dentro de cada negocio (FR-004).

    Sin rojo natural; lo cubrió el verde del ciclo 1 (7a472e0). Queda como regresión del
    servicio: `test_el_mismo_nombre_activo_se_permite_en_dos_negocios_y_no_en_uno` prueba el
    índice de la base, no la verificación previa de `create_product`. No usa `two_businesses`,
    que ya crea «Torta de chocolate» en los dos negocios: con esa fixture, una mutación la
    detectaría la preparación y no esta prueba.

    Verificada por mutación el 2026-12-22: sin el filtro por `business_id` en
    `find_active_product_by_key`, falla con
    `app.services.catalog.DuplicateProductError: galleta`.
    """
    business_b = add_business(session, "Negocio B")
    business_a = add_business(session, "Negocio A")

    in_b = catalog.create_product(session, product_input("Galleta"), business_id=business_b)
    in_a = catalog.create_product(session, product_input("Galleta"), business_id=business_a)

    assert in_a.id != in_b.id
    assert (in_a.business_id, in_b.business_id) == (business_a, business_b)


@BOTH_WAYS
def test_lo_cotizable_de_un_negocio_no_trae_items_ni_precios_de_otro(
    session: Session, two_businesses: TwoBusinesses, viewer: str
) -> None:
    own, other = two_businesses.seen_from(viewer)

    items = catalog.list_quotable_items(session, business_id=own.business_id)

    assert {(item.label, item.unit_price) for item in items} == QUOTABLE[viewer]
    assert other.torta_id not in {item.product_id for item in items}
    assert other.own_product_id not in {item.product_id for item in items}
