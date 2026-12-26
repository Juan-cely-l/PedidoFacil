"""Servicio de secciones del catálogo (PED-118, parte B, ciclo B2; historia 3, FR-019, FR-021).

Escenarios 5 y 6, el nombre (FR-019), el orden, el límite de 20 por negocio y el aislamiento
entre negocios. SQLite en memoria; el largo de la clave en PostgreSQL está en
`tests/integration/test_sections_postgres.py`.
"""

from collections.abc import Callable

import pytest
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.models.catalog import Product, ProductInput, normalize_key
from app.models.section import (
    MAX_SECTIONS_PER_BUSINESS,
    SECTION_NAME_REQUIRED_MESSAGE,
    SECTION_NAME_TOO_LONG_MESSAGE,
    CatalogSection,
    SectionInput,
)
from app.repositories import sections as section_repository
from app.services import catalog
from app.services.catalog import ProductNotFoundError
from app.services.sections import (
    SECTION_LIMIT_MESSAGE,
    Direction,
    DuplicateSectionError,
    SectionLimitError,
    SectionNotFoundError,
    assign_section,
    count_products,
    create_section,
    delete_section,
    get_section,
    list_sections,
    move_section,
    rename_section,
)
from tests.doubles import add_business

# 50 caracteres con tildes: cabe, y su clave también.
LONGEST_NAME = ("Árbol de Navidad, ñame y café de Pitalito " * 2)[:50]


def _create(session: Session, name: str, *, business_id: int = 1) -> CatalogSection:
    return create_section(session, SectionInput(name=name), business_id=business_id)


def _names(session: Session, *, business_id: int = 1) -> list[str]:
    return [section.name for section in list_sections(session, business_id=business_id)]


def _positions(session: Session, *, business_id: int = 1) -> list[int]:
    return [section.position for section in list_sections(session, business_id=business_id)]


def _id(section: CatalogSection) -> int:
    assert section.id is not None
    return section.id


def _product(session: Session, name: str, *, business_id: int = 1) -> int:
    product = catalog.create_product(
        session, ProductInput(name=name, price=1000), business_id=business_id
    )
    assert product.id is not None
    return product.id


def _section_of(session: Session, product_id: int) -> int | None:
    session.expire_all()
    product = session.get(Product, product_id)
    assert product is not None
    return product.section_id


# FR-019: el nombre


def test_el_nombre_se_limpia_de_espacios_y_su_clave_sale_de_normalize_key() -> None:
    data = SectionInput(name="  Tortas   de  la  Casa ")

    assert data.name == "Tortas de la Casa"
    assert data.name_key == normalize_key("Tortas de la Casa")


@pytest.mark.parametrize(
    "name",
    [pytest.param("x" * 50, id="50_caracteres"), pytest.param(LONGEST_NAME, id="50_con_tildes")],
)
def test_un_nombre_de_50_caracteres_se_admite(name: str) -> None:
    assert len(name) == 50

    assert SectionInput(name=name).name == name


@pytest.mark.parametrize(
    ("name", "message"),
    [
        pytest.param("", SECTION_NAME_REQUIRED_MESSAGE, id="vacio"),
        pytest.param("    ", SECTION_NAME_REQUIRED_MESSAGE, id="solo_espacios"),
        pytest.param("x" * 51, SECTION_NAME_TOO_LONG_MESSAGE, id="51_caracteres"),
        # 50 «ß» caben en el nombre, pero su clave tiene 100 «s» (casefold): no cabe en la base.
        pytest.param("ß" * 50, SECTION_NAME_TOO_LONG_MESSAGE, id="clave_de_100"),
    ],
)
def test_un_nombre_invalido_se_rechaza_con_su_mensaje(name: str, message: str) -> None:
    """Crear y renombrar reciben el mismo `SectionInput`: lo inválido no llega al servicio."""
    with pytest.raises(ValidationError) as error:
        SectionInput(name=name)

    assert error.value.errors()[0]["msg"] == message


def test_crear_pone_la_seccion_al_final_del_orden(session: Session) -> None:
    first = _create(session, "  Tortas ")
    second = _create(session, "Panes")

    assert (first.name, first.name_key, first.position) == ("Tortas", "tortas", 1)
    assert (second.name, second.position) == ("Panes", 2)
    assert _names(session) == ["Tortas", "Panes"]


# Escenario 6: el nombre repetido sin contar mayúsculas ni tildes, y lo garantiza la base


@pytest.mark.parametrize("repeated", ["Tortas", "tortas", "TÓRTAS", "  Tórtas "])
def test_escenario_6_crear_una_seccion_repetida_se_rechaza(session: Session, repeated: str) -> None:
    _create(session, "Tortas")

    with pytest.raises(DuplicateSectionError):
        _create(session, repeated)

    assert _names(session) == ["Tortas"]


def test_escenario_6_renombrar_al_nombre_de_otra_se_rechaza(session: Session) -> None:
    _create(session, "Tortas")
    panes = _create(session, "Panes")

    with pytest.raises(DuplicateSectionError):
        rename_section(session, _id(panes), SectionInput(name="Tórtas"), business_id=1)

    assert _names(session) == ["Tortas", "Panes"]


def test_renombrar_a_su_mismo_nombre_con_otras_mayusculas_se_permite(session: Session) -> None:
    tortas = _create(session, "Tortas")

    renamed = rename_section(session, _id(tortas), SectionInput(name="TORTAS"), business_id=1)

    assert (renamed.name, renamed.name_key) == ("TORTAS", "tortas")
    assert _names(session) == ["TORTAS"]


def test_tras_un_nombre_repetido_la_sesion_sigue_usable(session: Session) -> None:
    """El choque lo detecta la base: el servicio hace rollback y la sesión sirve para lo demás."""
    _create(session, "Tortas")
    with pytest.raises(DuplicateSectionError):
        _create(session, "tortas")

    _create(session, "Panes")

    assert _names(session) == ["Tortas", "Panes"]


def test_un_error_de_integridad_que_no_es_el_nombre_repetido_no_se_disfraza(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing_save(*_args: object, **_kwargs: object) -> CatalogSection:
        raise IntegrityError("INSERT INTO catalog_section", {}, Exception("otra restricción"))

    monkeypatch.setattr(section_repository, "save_section", failing_save)

    with pytest.raises(IntegrityError):
        _create(session, "Tortas")

    monkeypatch.undo()
    assert _names(session) == []


# El orden: «Subir» y «Bajar»


def _three(session: Session) -> list[int]:
    """Tortas, Panes y Bebidas, en ese orden; devuelve sus ids."""
    return [_id(_create(session, name)) for name in ("Tortas", "Panes", "Bebidas")]


def test_subir_intercambia_con_la_anterior(session: Session) -> None:
    three = _three(session)
    move_section(session, three[1], "subir", business_id=1)

    assert _names(session) == ["Panes", "Tortas", "Bebidas"]
    assert _positions(session) == [1, 2, 3]


def test_bajar_intercambia_con_la_siguiente(session: Session) -> None:
    three = _three(session)
    move_section(session, three[1], "bajar", business_id=1)

    assert _names(session) == ["Tortas", "Bebidas", "Panes"]
    assert _positions(session) == [1, 2, 3]


@pytest.mark.parametrize(
    ("index", "direction"),
    [
        pytest.param(0, "subir", id="subir_la_primera"),
        pytest.param(2, "bajar", id="bajar_la_ultima"),
    ],
)
def test_subir_la_primera_y_bajar_la_ultima_no_cambian_nada(
    session: Session, index: int, direction: Direction
) -> None:
    three = _three(session)
    move_section(session, three[index], direction, business_id=1)

    assert _names(session) == ["Tortas", "Panes", "Bebidas"]
    assert _positions(session) == [1, 2, 3]


# Escenario 5: eliminar conserva los productos, sin sección, y el orden sin huecos


def test_escenario_5_eliminar_deja_sus_productos_sin_seccion(session: Session) -> None:
    three = _three(session)
    torta, pan, cafe = (
        _product(session, "Torta"),
        _product(session, "Pan"),
        _product(session, "Café"),
    )
    assign_section(session, torta, three[0], business_id=1)
    assign_section(session, pan, three[0], business_id=1)
    assign_section(session, cafe, three[2], business_id=1)
    assert count_products(session, three[0], business_id=1) == 2

    removed = delete_section(session, three[0], business_id=1)

    assert removed == 2
    assert (_section_of(session, torta), _section_of(session, pan)) == (None, None)
    assert _section_of(session, cafe) == three[2]  # las demás no cambian
    assert {p.name for p in session.exec(select(Product)).all()} == {"Torta", "Pan", "Café"}


def test_eliminar_conserva_el_orden_sin_huecos(session: Session) -> None:
    three = _three(session)
    delete_section(session, three[1], business_id=1)

    assert _names(session) == ["Tortas", "Bebidas"]
    assert _positions(session) == [1, 2]


# Asignar una sección a un producto (FR-015)


def test_asignar_y_quitar_la_seccion_de_un_producto(session: Session) -> None:
    three = _three(session)
    pan = _product(session, "Pan")

    assign_section(session, pan, three[1], business_id=1)
    assert _section_of(session, pan) == three[1]

    assign_section(session, pan, None, business_id=1)
    assert _section_of(session, pan) is None


# FR-019: como máximo 20 secciones por negocio


def test_la_seccion_20_se_admite_y_la_21_se_rechaza_con_su_mensaje(session: Session) -> None:
    for n in range(1, MAX_SECTIONS_PER_BUSINESS + 1):
        _create(session, f"Sección {n:02d}")  # la 20 se admite
    assert len(_names(session)) == MAX_SECTIONS_PER_BUSINESS

    with pytest.raises(SectionLimitError) as error:
        _create(session, "Sección 21")

    assert str(error.value) == SECTION_LIMIT_MESSAGE
    assert len(_names(session)) == MAX_SECTIONS_PER_BUSINESS


def test_el_limite_cuenta_solo_las_secciones_del_negocio_y_eliminar_libera_el_cupo(
    session: Session,
) -> None:
    other = add_business(session, "Panadería del barrio")
    for n in range(5):
        _create(session, f"Otra {n}", business_id=other)
    created = [_id(_create(session, f"Sección {n:02d}")) for n in range(20)]

    delete_section(session, created[0], business_id=1)
    _create(session, "Sección nueva")

    assert len(_names(session)) == MAX_SECTIONS_PER_BUSINESS


# FR-021: un negocio nunca ve, cambia ni asigna secciones de otro


def _foreign(session: Session) -> tuple[int, int, int]:
    """Un negocio 2 con una sección y un producto propios: (negocio, sección, producto)."""
    other = add_business(session, "Panadería del barrio")
    section = _id(_create(session, "Panes", business_id=other))
    return other, section, _product(session, "Pandebono", business_id=other)


def test_fr021_un_negocio_no_ve_las_secciones_de_otro(session: Session) -> None:
    _other, section, _product_id = _foreign(session)
    _create(session, "Tortas")

    assert _names(session) == ["Tortas"]
    with pytest.raises(SectionNotFoundError):
        get_section(session, section, business_id=1)


@pytest.mark.parametrize("action", ["renombrar", "subir", "bajar", "contar", "eliminar"])
def test_fr021_un_negocio_no_cambia_las_secciones_de_otro(session: Session, action: str) -> None:
    other, section, _product_id = _foreign(session)
    actions: dict[str, Callable[[], object]] = {
        "renombrar": lambda: rename_section(
            session, section, SectionInput(name="Mías"), business_id=1
        ),
        "subir": lambda: move_section(session, section, "subir", business_id=1),
        "bajar": lambda: move_section(session, section, "bajar", business_id=1),
        "contar": lambda: count_products(session, section, business_id=1),
        "eliminar": lambda: delete_section(session, section, business_id=1),
    }

    with pytest.raises(SectionNotFoundError):
        actions[action]()

    assert _names(session, business_id=other) == ["Panes"]


def test_fr021_no_se_asigna_la_seccion_de_otro_negocio_ni_a_un_producto_ajeno(
    session: Session,
) -> None:
    other, section, foreign_product = _foreign(session)
    tortas = _id(_create(session, "Tortas"))
    pan = _product(session, "Pan")

    with pytest.raises(SectionNotFoundError):
        assign_section(session, pan, section, business_id=1)  # sección ajena
    with pytest.raises(ProductNotFoundError):
        assign_section(session, foreign_product, tortas, business_id=1)  # producto ajeno
    with pytest.raises(SectionNotFoundError):
        assign_section(session, foreign_product, tortas, business_id=other)  # cruzado

    assert (_section_of(session, pan), _section_of(session, foreign_product)) == (None, None)
