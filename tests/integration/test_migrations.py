"""Las migraciones de Alembic crean exactamente el esquema de los modelos.

Se ejecutan sobre SQLite en memoria (constitución, principio II): la conexión se le pasa a
Alembic en `config.attributes`, y `migrations/env.py` la usa en lugar de leer la configuración.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from sqlalchemy import Connection, LargeBinary, TextClause, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlmodel import SQLModel

import app.models  # noqa: F401  (registra las tablas en SQLModel.metadata)
from app.db import build_engine

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"
VARIANTS_REVISION = "e9fd0f23227f"
QUOTES_REVISION = "614686bd97d9"
BUSINESS_REVISION = "281a92525a72"


@pytest.fixture
def alembic_config() -> Config:
    return Config(str(ALEMBIC_INI))


@pytest.fixture
def connection(alembic_config: Config) -> Iterator[Connection]:
    """Conexión en memoria con todas las migraciones aplicadas."""
    engine = build_engine("sqlite://")
    with engine.begin() as conn:
        alembic_config.attributes["connection"] = conn
        command.upgrade(alembic_config, "head")
        yield conn
    engine.dispose()


def test_migraciones_crean_la_tabla_de_productos(connection: Connection) -> None:
    assert "product" in inspect(connection).get_table_names()


def test_migraciones_coinciden_con_los_modelos(connection: Connection) -> None:
    differences = compare_metadata(MigrationContext.configure(connection), SQLModel.metadata)

    assert differences == []


def test_la_base_rechaza_un_producto_con_precio_cero(connection: Connection) -> None:
    # En SQLite, una sentencia fallida no invalida la transacción en curso.
    with pytest.raises(IntegrityError):
        connection.execute(
            text(
                "INSERT INTO product (business_id, name, name_key, description, price, "
                "tracks_inventory, is_active) VALUES (1, 'Brownie', 'brownie', '', 0, 0, 1)"
            )
        )


def test_la_base_rechaza_dos_productos_activos_con_la_misma_clave(
    connection: Connection,
) -> None:
    insert = text(
        "INSERT INTO product (business_id, name, name_key, description, price, tracks_inventory, "
        "is_active) VALUES (1, :name, 'brownie', '', 5000, 0, :active)"
    )
    connection.execute(insert, {"name": "Brownie", "active": False})
    connection.execute(insert, {"name": "Brownie", "active": True})

    with pytest.raises(IntegrityError):
        connection.execute(insert, {"name": "brownie", "active": True})


def test_migraciones_crean_la_tabla_de_variantes(connection: Connection) -> None:
    assert "product_variant" in inspect(connection).get_table_names()


def _insert_coffee(connection: Connection) -> None:
    connection.execute(
        text(
            "INSERT INTO product (id, business_id, name, name_key, description, price, "
            "tracks_inventory, is_active) VALUES (1, 1, 'Café', 'cafe', '', 18000, 0, 1)"
        )
    )


INSERT_VARIANT = text(
    "INSERT INTO product_variant (business_id, product_id, kind, value, value_key, price, "
    "is_active) VALUES (1, 1, :kind, '500 g', '500 g', :price, :active)"
)


def test_la_base_rechaza_un_tipo_de_variante_desconocido(connection: Connection) -> None:
    _insert_coffee(connection)

    # En SQLite, una sentencia fallida no invalida la transacción en curso (como en T010).
    with pytest.raises(IntegrityError):
        connection.execute(INSERT_VARIANT, {"kind": "talla", "price": None, "active": True})


def test_la_base_rechaza_una_variante_con_precio_cero(connection: Connection) -> None:
    _insert_coffee(connection)

    with pytest.raises(IntegrityError):
        connection.execute(INSERT_VARIANT, {"kind": "peso", "price": 0, "active": True})


def test_la_base_rechaza_dos_variantes_activas_iguales_del_mismo_producto(
    connection: Connection,
) -> None:
    _insert_coffee(connection)
    connection.execute(INSERT_VARIANT, {"kind": "peso", "price": None, "active": False})
    connection.execute(INSERT_VARIANT, {"kind": "peso", "price": None, "active": True})

    with pytest.raises(IntegrityError):
        connection.execute(INSERT_VARIANT, {"kind": "peso", "price": 32000, "active": True})


def test_downgrade_elimina_las_tablas_del_catalogo(
    alembic_config: Config, connection: Connection
) -> None:
    command.downgrade(alembic_config, "base")

    tables = inspect(connection).get_table_names()
    assert "product" not in tables
    assert "product_variant" not in tables


# PED-16: tablas de cotización (data-model.md «Tablas nuevas»)

QUOTE_TABLES = ("quote", "quote_line")

INSERT_QUOTE = text(
    "INSERT INTO quote (id, business_id, number, status, customer_message, created_at, "
    "ai_outcome, delivery_date_needs_review, delivery_time_needs_review, delivery_mode, "
    "delivery_mode_needs_review) "
    "VALUES (1, 1, 1, :status, 'dos tortas', '2026-11-21 15:00:00', :ai_outcome, 0, 0, :mode, 0)"
)
VALID_QUOTE = {"status": "borrador", "ai_outcome": "ok", "mode": None}

INSERT_LINE = text(
    "INSERT INTO quote_line (business_id, quote_id, position, customer_text, status, "
    "review_reason, product_id, variant_id, label, unit_price, quantity, quantity_assumed) "
    "VALUES (1, 1, 1, 'dos tortas', :status, :reason, :product_id, NULL, :label, :price, "
    ":quantity, 0)"
)
VALID_LINE = {
    "status": "lista",
    "reason": None,
    "product_id": 1,
    "label": "Café",
    "price": 18000,
    "quantity": 2,
}


def _require_quote_tables(connection: Connection) -> None:
    """Falla con una aserción clara si la migración de cotizaciones no se ha aplicado."""
    tables = inspect(connection).get_table_names()
    missing = [table for table in QUOTE_TABLES if table not in tables]
    assert missing == [], f"faltan las tablas {missing}"


def _insert_quote(connection: Connection, **overrides: object) -> None:
    _require_quote_tables(connection)
    connection.execute(INSERT_QUOTE, {**VALID_QUOTE, **overrides})


def _insert_quote_with_coffee(connection: Connection) -> None:
    _insert_coffee(connection)
    _insert_quote(connection)


def test_migraciones_crean_las_tablas_de_cotizacion(connection: Connection) -> None:
    _require_quote_tables(connection)


def test_una_cotizacion_y_una_linea_validas_se_guardan(connection: Connection) -> None:
    _insert_quote_with_coffee(connection)

    connection.execute(INSERT_LINE, VALID_LINE)

    assert connection.execute(text("SELECT count(*) FROM quote_line")).scalar_one() == 1


@pytest.mark.parametrize(
    "overrides",
    [
        {"status": "enviada"},
        {"ai_outcome": "desconocido"},
        {"mode": "envio"},
    ],
    ids=["estado", "resultado-de-la-ia", "modalidad"],
)
def test_la_base_rechaza_una_cotizacion_con_valores_fuera_del_dominio(
    connection: Connection, overrides: dict[str, object]
) -> None:
    _require_quote_tables(connection)

    with pytest.raises(IntegrityError):
        _insert_quote(connection, **overrides)


@pytest.mark.parametrize(
    "overrides",
    [
        {"status": "aprobada"},
        {"quantity": 0},
        {"quantity": 1000},
        {"price": 0},
        {"product_id": None},
        {"price": None},
        {"quantity": None},
        {"label": None},
        {"reason": "no_reconocido"},
        {"status": "por_revisar", "price": None, "label": None, "reason": None},
        {"status": "por_revisar", "price": 18000, "reason": "falta_variante"},
        {"status": "por_revisar", "price": None, "reason": "otro_motivo"},
    ],
    ids=[
        "estado-desconocido",
        "cantidad-cero",
        "cantidad-mayor-que-999",
        "precio-cero",
        "lista-sin-producto",
        "lista-sin-precio",
        "lista-sin-cantidad",
        "lista-sin-etiqueta",
        "lista-con-motivo",
        "por-revisar-sin-motivo",
        "por-revisar-con-precio",
        "motivo-desconocido",
    ],
)
def test_la_base_rechaza_una_linea_que_rompe_su_invariante(
    connection: Connection, overrides: dict[str, object]
) -> None:
    _insert_quote_with_coffee(connection)

    with pytest.raises(IntegrityError):
        connection.execute(INSERT_LINE, {**VALID_LINE, **overrides})


def test_una_linea_por_revisar_sin_producto_ni_precio_se_guarda(connection: Connection) -> None:
    _insert_quote_with_coffee(connection)

    connection.execute(
        INSERT_LINE,
        {
            "status": "por_revisar",
            "reason": "no_reconocido",
            "product_id": None,
            "label": None,
            "price": None,
            "quantity": None,
        },
    )

    assert connection.execute(text("SELECT count(*) FROM quote_line")).scalar_one() == 1


def test_las_claves_foraneas_de_las_lineas_tienen_sus_acciones(connection: Connection) -> None:
    # SQLite no aplica las claves foráneas sin PRAGMA; se verifica el esquema declarado, que es
    # el que PostgreSQL sí aplica en producción.
    _require_quote_tables(connection)

    actions = {
        fk["name"]: (fk["referred_table"], fk["options"].get("ondelete"))
        for fk in inspect(connection).get_foreign_keys("quote_line")
    }

    # PED-112 (FR-003): llaves compuestas (id, business_id) en lugar de las simples.
    assert actions == {
        "fk_quote_line_business": ("business", "RESTRICT"),
        "fk_quote_line_quote_business": ("quote", "CASCADE"),
        "fk_quote_line_product_business": ("product", "RESTRICT"),
        "fk_quote_line_variant_business": ("product_variant", "RESTRICT"),
    }


def test_la_lista_de_cotizaciones_tiene_indice_por_fecha(connection: Connection) -> None:
    _require_quote_tables(connection)

    indexed = [index["column_names"] for index in inspect(connection).get_indexes("quote")]

    assert ["created_at"] in indexed


def test_downgrade_hasta_las_variantes_elimina_solo_las_tablas_de_cotizacion(
    alembic_config: Config, connection: Connection
) -> None:
    _require_quote_tables(connection)

    # Por nombre y no "-1": desde PED-112 el último paso es la migración de negocios.
    command.downgrade(alembic_config, VARIANTS_REVISION)

    tables = inspect(connection).get_table_names()
    assert not set(QUOTE_TABLES) & set(tables)
    assert "product" in tables
    assert "product_variant" in tables


# PED-112: negocios (specs/006-aislamiento-entre-negocios, data-model.md y plan.md, ciclo 1)

BUSINESS_TABLES = ("product", "product_variant", "quote", "quote_line")

# Datos con la estructura anterior a PED-112. Las cotizaciones tienen id 1 y 3 (sin 2), para
# que «número = id» no coincida por casualidad con un conteo.
LEGACY_ROWS = (
    "INSERT INTO product (id, name, name_key, description, price, tracks_inventory, is_active) "
    "VALUES (1, 'Torta de chocolate', 'torta de chocolate', '', 45000, 0, 1), "
    "(2, 'Café', 'cafe', '', 3500, 0, 1)",
    "INSERT INTO product_variant (id, product_id, kind, value, value_key, price, is_active) "
    "VALUES (1, 1, 'tamano', 'Mediana', 'mediana', NULL, 1)",
    "INSERT INTO quote (id, status, customer_message, created_at, ai_outcome, "
    "delivery_date_needs_review, delivery_time_needs_review, delivery_mode_needs_review) "
    "VALUES (1, 'borrador', 'dos tortas medianas', '2026-11-21 15:00:00', 'ok', 0, 0, 0), "
    "(3, 'borrador', 'unas empanadas', '2026-11-22 10:00:00', 'ok', 0, 0, 0)",
    "INSERT INTO quote_line (id, quote_id, position, customer_text, status, review_reason, "
    "product_id, variant_id, label, unit_price, quantity, quantity_assumed) VALUES "
    "(1, 1, 1, 'dos tortas medianas', 'lista', NULL, 1, 1, "
    "'Torta de chocolate — Tamaño: Mediana', 45000, 2, 0), "
    "(2, 3, 1, 'unas empanadas', 'por_revisar', 'no_reconocido', NULL, NULL, NULL, NULL, "
    "NULL, 0)",
)

Snapshot = dict[str, tuple[list[str], list[tuple[object, ...]]]]


def _require_business_table(connection: Connection) -> None:
    """Falla con una aserción clara si la migración de negocios no se ha aplicado."""
    assert "business" in inspect(connection).get_table_names(), "falta la tabla business"


def _take_snapshot(connection: Connection, columns: dict[str, list[str]] | None = None) -> Snapshot:
    """Filas de cada tabla de negocio, ordenadas por id, solo con las columnas dadas.

    Sin `columns`, toma las que la tabla tiene ahora: así la foto de antes de migrar sirve
    después para comparar solo las columnas que ya existían.
    """
    snapshot: Snapshot = {}
    for table in BUSINESS_TABLES:
        names = (
            columns[table]
            if columns is not None
            else [column["name"] for column in inspect(connection).get_columns(table)]
        )
        rows = connection.execute(
            text(f"SELECT {', '.join(names)} FROM {table} ORDER BY id")  # noqa: S608
        ).all()
        snapshot[table] = (names, [tuple(row) for row in rows])
    return snapshot


def _same_columns(snapshot: Snapshot) -> dict[str, list[str]]:
    return {table: names for table, (names, _rows) in snapshot.items()}


@dataclass(frozen=True)
class Legacy:
    """Base migrada desde datos con la estructura anterior, y la foto de esos datos."""

    connection: Connection
    before: Snapshot


@pytest.fixture
def legacy(alembic_config: Config) -> Iterator[Legacy]:
    """Migra hasta las cotizaciones, inserta datos «de producción», toma la foto y migra a head."""
    engine = build_engine("sqlite://")
    with engine.begin() as conn:
        alembic_config.attributes["connection"] = conn
        command.upgrade(alembic_config, QUOTES_REVISION)
        for statement in LEGACY_ROWS:
            conn.execute(text(statement))
        before = _take_snapshot(conn)
        command.upgrade(alembic_config, "head")
        yield Legacy(conn, before)
    engine.dispose()


def test_la_migracion_asigna_los_datos_existentes_al_negocio_1(legacy: Legacy) -> None:
    conn = legacy.connection
    _require_business_table(conn)

    assert conn.execute(text("SELECT id, name FROM business")).all() == [(1, "Negocio principal")]
    for table in BUSINESS_TABLES:
        outside = conn.execute(
            text(f"SELECT count(*) FROM {table} WHERE business_id IS NULL OR business_id <> 1")  # noqa: S608
        ).scalar_one()
        assert outside == 0, f"{table}: {outside} filas fuera del negocio 1"


def test_la_migracion_conserva_conteos_y_contenido(legacy: Legacy) -> None:
    _require_business_table(legacy.connection)

    after = _take_snapshot(legacy.connection, _same_columns(legacy.before))

    assert after == legacy.before


def test_la_migracion_conserva_el_numero_de_las_cotizaciones_existentes(legacy: Legacy) -> None:
    conn = legacy.connection
    _require_business_table(conn)

    numbers = conn.execute(text("SELECT id, number FROM quote ORDER BY id")).all()
    counter = conn.execute(text("SELECT last_quote_number FROM business WHERE id = 1"))

    # Los enlaces ya enviados por Telegram (/cotizaciones/<n>) siguen valiendo (FR-005).
    assert numbers == [(1, 1), (3, 3)]
    assert counter.scalar_one() == 3


# Datos mínimos por negocio para las pruebas de restricciones: el negocio 1 tiene el producto,
# la variante y la cotización 1; el negocio 2, los número 2. Cada cotización es la n.º 1 de su
# negocio.
BUSINESS_ROWS = (
    "INSERT INTO product (id, business_id, name, name_key, description, price, "
    "tracks_inventory, is_active) VALUES (:id, :business_id, 'Café', 'cafe', '', 3500, 0, 1)",
    "INSERT INTO product_variant (id, business_id, product_id, kind, value, value_key, price, "
    "is_active) VALUES (:id, :business_id, :id, 'peso', '500 g', '500 g', NULL, 1)",
    "INSERT INTO quote (id, business_id, number, status, customer_message, created_at, "
    "ai_outcome, delivery_date_needs_review, delivery_time_needs_review, "
    "delivery_mode_needs_review) VALUES (:id, :business_id, 1, 'borrador', 'un café', "
    "'2026-12-08 10:00:00', 'ok', 0, 0, 0)",
)

INSERT_PRODUCT = text(
    "INSERT INTO product (business_id, name, name_key, description, price, tracks_inventory, "
    "is_active) VALUES (:business_id, :name, :name_key, '', 5000, 0, 1)"
)
INSERT_VARIANT_OF = text(
    "INSERT INTO product_variant (business_id, product_id, kind, value, value_key, price, "
    "is_active) VALUES (:business_id, :product_id, 'peso', '1 kg', '1 kg', NULL, 1)"
)
INSERT_QUOTE_OF = text(
    "INSERT INTO quote (business_id, number, status, customer_message, created_at, ai_outcome, "
    "delivery_date_needs_review, delivery_time_needs_review, delivery_mode_needs_review) "
    "VALUES (:business_id, :number, 'borrador', 'otro', '2026-12-08 11:00:00', 'ok', 0, 0, 0)"
)
INSERT_LINE_OF = text(
    "INSERT INTO quote_line (business_id, quote_id, position, customer_text, status, "
    "review_reason, product_id, variant_id, label, unit_price, quantity, quantity_assumed) "
    "VALUES (:business_id, :quote_id, 9, 'un café', :status, :reason, :product_id, "
    ":variant_id, :label, :price, :quantity, 0)"
)
READY = {"status": "lista", "reason": None, "label": "Café", "price": 3500, "quantity": 1}
PENDING = {
    "status": "por_revisar",
    "reason": "no_reconocido",
    "product_id": None,
    "variant_id": None,
    "label": None,
    "price": None,
    "quantity": None,
}


@pytest.fixture
def fk_connection(alembic_config: Config) -> Iterator[Connection]:
    """Base migrada con las llaves foráneas activas y un negocio 2 (research R2).

    SQLite no aplica llaves foráneas sin el pragma, y el pragma no tiene efecto dentro de una
    transacción: se activa después de migrar, en una conexión nueva, antes de cualquier
    escritura. Nunca en `build_engine`: con las llaves activas, recrear tablas al migrar
    dispararía el ON DELETE CASCADE de las líneas.
    """
    engine = build_engine("sqlite://")
    with engine.begin() as conn:
        alembic_config.attributes["connection"] = conn
        command.upgrade(alembic_config, "head")
    with engine.connect() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys = ON")
        _require_business_table(conn)
        conn.execute(
            text("INSERT INTO business (id, name, last_quote_number) VALUES (2, 'Negocio B', 1)")
        )
        for business_id in (1, 2):
            for statement in BUSINESS_ROWS:
                conn.execute(text(statement), {"id": business_id, "business_id": business_id})
        yield conn
    engine.dispose()


def test_las_llaves_foraneas_estan_activas_en_la_fixture(fk_connection: Connection) -> None:
    # Cordura: sin esto, una prueba de rechazo por llave foránea podría pasar por accidente.
    assert fk_connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1


@pytest.mark.parametrize(
    ("statement", "params"),
    [
        (INSERT_PRODUCT, {"business_id": None, "name": "Pan", "name_key": "pan"}),
        (INSERT_VARIANT_OF, {"business_id": None, "product_id": 1}),
        (INSERT_QUOTE_OF, {"business_id": None, "number": 2}),
        (INSERT_LINE_OF, {"business_id": None, "quote_id": 1, **PENDING}),
    ],
    ids=["producto", "variante", "cotizacion", "linea"],
)
def test_la_base_rechaza_filas_sin_negocio(
    fk_connection: Connection, statement: TextClause, params: dict[str, object]
) -> None:
    with pytest.raises(IntegrityError):
        fk_connection.execute(statement, params)


def test_la_base_rechaza_un_negocio_inexistente(fk_connection: Connection) -> None:
    with pytest.raises(IntegrityError):
        fk_connection.execute(INSERT_PRODUCT, {"business_id": 99, "name": "Pan", "name_key": "pan"})


@pytest.mark.parametrize(
    ("statement", "params"),
    [
        # Variante del negocio 2 colgando del producto 1, que es del negocio 1.
        (INSERT_VARIANT_OF, {"business_id": 2, "product_id": 1}),
        # Línea del negocio 2 dentro de la cotización 1, que es del negocio 1.
        (INSERT_LINE_OF, {"business_id": 2, "quote_id": 1, **PENDING}),
        # Línea de la cotización 2 (negocio 2) que apunta al producto del negocio 1.
        (
            INSERT_LINE_OF,
            {"business_id": 2, "quote_id": 2, "product_id": 1, "variant_id": None, **READY},
        ),
        # Línea de la cotización 2 con su producto, pero con la variante del negocio 1.
        (
            INSERT_LINE_OF,
            {"business_id": 2, "quote_id": 2, "product_id": 2, "variant_id": 1, **READY},
        ),
    ],
    ids=[
        "variante-sobre-producto-ajeno",
        "linea-en-cotizacion-ajena",
        "linea-con-producto-ajeno",
        "linea-con-variante-ajena",
    ],
)
def test_la_base_rechaza_referencias_entre_negocios(
    fk_connection: Connection, statement: TextClause, params: dict[str, object]
) -> None:
    # FR-003: lo impone la base con llaves compuestas, aunque el código no lo verifique.
    with pytest.raises(IntegrityError):
        fk_connection.execute(statement, params)


def test_una_linea_por_revisar_sin_producto_se_guarda_con_llaves_activas(
    fk_connection: Connection,
) -> None:
    # Con product_id y variant_id nulos, la llave compuesta no se verifica (MATCH SIMPLE).
    fk_connection.execute(INSERT_LINE_OF, {"business_id": 2, "quote_id": 2, **PENDING})

    count = fk_connection.execute(text("SELECT count(*) FROM quote_line WHERE quote_id = 2"))
    assert count.scalar_one() == 1


def test_el_mismo_nombre_activo_se_permite_en_dos_negocios_y_no_en_uno(
    fk_connection: Connection,
) -> None:
    brownie = {"name": "Brownie", "name_key": "brownie"}
    fk_connection.execute(INSERT_PRODUCT, {"business_id": 1, **brownie})
    fk_connection.execute(INSERT_PRODUCT, {"business_id": 2, **brownie})

    with pytest.raises(IntegrityError):
        fk_connection.execute(INSERT_PRODUCT, {"business_id": 1, **brownie})


def test_el_mismo_numero_de_cotizacion_se_permite_en_dos_negocios_y_no_en_uno(
    fk_connection: Connection,
) -> None:
    # La fixture ya dejó la n.º 1 en el negocio 1 y la n.º 1 en el negocio 2.
    numbers = fk_connection.execute(text("SELECT business_id, number FROM quote ORDER BY id"))
    assert numbers.all() == [(1, 1), (2, 1)]

    with pytest.raises(IntegrityError):
        fk_connection.execute(INSERT_QUOTE_OF, {"business_id": 1, "number": 1})


def test_la_reversion_con_un_negocio_conserva_los_datos(
    alembic_config: Config, legacy: Legacy
) -> None:
    conn = legacy.connection
    _require_business_table(conn)

    command.downgrade(alembic_config, QUOTES_REVISION)

    assert "business" not in inspect(conn).get_table_names()
    for table in BUSINESS_TABLES:
        columns = {column["name"] for column in inspect(conn).get_columns(table)}
        assert "business_id" not in columns, table
    assert "number" not in {column["name"] for column in inspect(conn).get_columns("quote")}
    assert _take_snapshot(conn, _same_columns(legacy.before)) == legacy.before


def test_la_reversion_con_dos_negocios_falla_y_no_cambia_nada(
    alembic_config: Config, legacy: Legacy
) -> None:
    """La reversión de PED-112 se niega con dos negocios y deja la base como estaba.

    Desde PED-118 (2026-12-23) hay una migración encima, y bajar a `QUOTES_REVISION` la revierte
    primero, lo que sí está permitido y quita sus columnas de `quote`. Por eso la prueba baja
    antes a la revisión de PED-112 (`281a92525a72`), toma ahí la foto de «antes» y, desde ese
    punto, comprueba que bajar a `QUOTES_REVISION` se niega sin cambiar nada. La comparación es la
    misma de siempre: todas las columnas y todas las filas.
    """
    conn = legacy.connection
    _require_business_table(conn)
    conn.execute(text("INSERT INTO business (name, last_quote_number) VALUES ('Negocio B', 0)"))
    command.downgrade(alembic_config, BUSINESS_REVISION)
    before = _take_snapshot(conn)

    # FR-010: revertir mezclaría los datos de los dos negocios en uno solo.
    with pytest.raises(RuntimeError, match="hay 2 negocios"):
        command.downgrade(alembic_config, QUOTES_REVISION)

    assert conn.execute(text("SELECT count(*) FROM business")).scalar_one() == 2
    assert _take_snapshot(conn) == before


BUSINESS_KEYS = {
    "product": "fk_product_business",
    "product_variant": "fk_variant_business",
    "quote": "fk_quote_business",
    "quote_line": "fk_quote_line_business",
}


@pytest.mark.parametrize(("table", "key"), BUSINESS_KEYS.items(), ids=BUSINESS_KEYS)
def test_la_llave_al_negocio_restringe_el_borrado(
    connection: Connection, table: str, key: str
) -> None:
    # data-model.md: eliminar los datos de un negocio debe ser una operación deliberada, no el
    # efecto colateral de borrar una fila de `business`.
    _require_business_table(connection)

    keys = {fk["name"]: fk for fk in inspect(connection).get_foreign_keys(table)}

    assert key in keys, f"{table}: falta la llave {key}"
    assert keys[key]["referred_table"] == "business"
    assert keys[key]["options"].get("ondelete") == "RESTRICT"


def test_borrar_un_negocio_con_datos_falla(fk_connection: Connection) -> None:
    # El negocio 2 de la fixture tiene producto, variante y cotización.
    with pytest.raises(IntegrityError):
        fk_connection.execute(text("DELETE FROM business WHERE id = 2"))


# PED-118, parte A: enlaces del catálogo y origen de la cotización (research R7 y R11)

CATALOG_LINK_COLUMNS = {
    "id",
    "business_id",
    "token_hash",
    "channel",
    "chat_ref",
    "customer_username",
    "created_at",
    "expires_at",
    "quote_count",
}
NEW_QUOTE_COLUMNS = {"origin", "order_key", "catalog_link_id"}


def _insert_numbered_quote(connection: Connection, number: int, ai_outcome: str) -> None:
    connection.execute(
        text(
            "INSERT INTO quote (business_id, number, status, customer_message, created_at, "
            "ai_outcome, delivery_date_needs_review, delivery_time_needs_review, "
            "delivery_mode_needs_review) VALUES (1, :number, 'borrador', 'mensaje', "
            "'2026-12-23 10:00:00', :ai_outcome, 0, 0, 0)"
        ),
        {"number": number, "ai_outcome": ai_outcome},
    )


def _insert_link(connection: Connection, **values: object) -> None:
    row = {
        "token_hash": "a" * 64,
        "channel": "telegram",
        "chat_ref": "555",
        "quote_count": 0,
        **values,
    }
    connection.execute(
        text(
            "INSERT INTO catalog_link (business_id, token_hash, channel, chat_ref, "
            "customer_username, created_at, expires_at, quote_count) VALUES (1, :token_hash, "
            ":channel, :chat_ref, NULL, '2026-12-23 10:00:00', '2026-12-24 09:00:00', "
            ":quote_count)"
        ),
        row,
    )


def test_la_migracion_crea_los_enlaces_del_catalogo(connection: Connection) -> None:
    inspector = inspect(connection)

    assert "catalog_link" in inspector.get_table_names()
    columns = {column["name"] for column in inspector.get_columns("catalog_link")}
    assert columns == CATALOG_LINK_COLUMNS
    keys = {fk["name"]: fk for fk in inspector.get_foreign_keys("catalog_link")}
    assert keys["fk_catalog_link_business"]["referred_table"] == "business"
    assert keys["fk_catalog_link_business"]["options"].get("ondelete") == "RESTRICT"


def test_la_migracion_agrega_el_origen_y_la_llave_del_pedido(connection: Connection) -> None:
    columns = {column["name"] for column in inspect(connection).get_columns("quote")}

    assert columns >= NEW_QUOTE_COLUMNS


def test_las_cotizaciones_existentes_quedan_con_origen_mensaje(legacy: Legacy) -> None:
    origins = legacy.connection.execute(text("SELECT origin FROM quote ORDER BY id")).scalars()

    assert list(origins) == ["mensaje", "mensaje"]


def test_la_base_admite_not_used_y_rechaza_un_resultado_desconocido(
    connection: Connection,
) -> None:
    _insert_numbered_quote(connection, 1, "not_used")

    with pytest.raises(IntegrityError):
        _insert_numbered_quote(connection, 2, "desconocido")


def test_la_base_rechaza_un_origen_desconocido(connection: Connection) -> None:
    _insert_numbered_quote(connection, 1, "ok")

    with pytest.raises(IntegrityError):
        connection.execute(text("UPDATE quote SET origin = 'web' WHERE number = 1"))


def test_la_base_rechaza_dos_cotizaciones_con_la_misma_llave_de_pedido(
    connection: Connection,
) -> None:
    _insert_numbered_quote(connection, 1, "not_used")
    _insert_numbered_quote(connection, 2, "not_used")
    connection.execute(text("UPDATE quote SET order_key = 'llave' WHERE number = 1"))

    with pytest.raises(IntegrityError):
        connection.execute(text("UPDATE quote SET order_key = 'llave' WHERE number = 2"))


@pytest.mark.parametrize("quote_count", [-1, 6])
def test_la_base_rechaza_un_contador_del_enlace_fuera_de_0_a_5(
    connection: Connection, quote_count: int
) -> None:
    with pytest.raises(IntegrityError):
        _insert_link(connection, quote_count=quote_count)


def test_la_base_rechaza_un_canal_desconocido(connection: Connection) -> None:
    _insert_link(connection, channel="whatsapp")

    with pytest.raises(IntegrityError):
        _insert_link(connection, token_hash="b" * 64, channel="correo")


def test_la_base_rechaza_dos_enlaces_con_el_mismo_hash(connection: Connection) -> None:
    _insert_link(connection)

    with pytest.raises(IntegrityError):
        _insert_link(connection, chat_ref="777")


def test_downgrade_de_la_parte_a_borra_lo_nuevo_y_convierte_not_used(
    alembic_config: Config, connection: Connection
) -> None:
    assert "catalog_link" in inspect(connection).get_table_names(), "falta la migración"
    _insert_numbered_quote(connection, 1, "not_used")
    _insert_numbered_quote(connection, 2, "ok")

    command.downgrade(alembic_config, BUSINESS_REVISION)

    inspector = inspect(connection)
    assert "catalog_link" not in inspector.get_table_names()
    columns = {column["name"] for column in inspector.get_columns("quote")}
    assert not columns & NEW_QUOTE_COLUMNS
    outcomes = connection.execute(text("SELECT ai_outcome FROM quote ORDER BY number")).scalars()
    # El CHECK anterior no admite not_used: la cotización del catálogo queda como «disabled».
    assert list(outcomes) == ["disabled", "ok"]


# PED-118, parte B, ciclo B1 (research R13, data-model parte B): las secciones del catálogo.

CATALOG_LINK_REVISION = "5d0c3e7a9b21"
CATALOG_SECTION_COLUMNS = {"id", "business_id", "name", "name_key", "position"}
INSERT_SECTION = text(
    "INSERT INTO catalog_section (id, business_id, name, name_key, position) "
    "VALUES (:id, :business_id, :name, :name_key, :position)"
)


def _require_sections(connection: Connection) -> None:
    assert "catalog_section" in inspect(connection).get_table_names(), "falta la migración"


def _insert_section(connection: Connection, section_id: int, business_id: int, name: str) -> None:
    connection.execute(
        INSERT_SECTION,
        {
            "id": section_id,
            "business_id": business_id,
            "name": name,
            "name_key": name.lower(),
            "position": section_id,
        },
    )


def test_la_migracion_crea_las_secciones_y_la_seccion_del_producto(connection: Connection) -> None:
    inspector = inspect(connection)

    _require_sections(connection)
    columns = {column["name"] for column in inspector.get_columns("catalog_section")}
    assert columns == CATALOG_SECTION_COLUMNS
    uniques = {
        u["name"]: u["column_names"] for u in inspector.get_unique_constraints("catalog_section")
    }
    assert uniques["uq_catalog_section_name"] == ["business_id", "name_key"]
    assert uniques["uq_catalog_section_id_business"] == ["id", "business_id"]
    section_id = next(c for c in inspector.get_columns("product") if c["name"] == "section_id")
    assert section_id["nullable"] is True
    keys = {fk["name"]: fk for fk in inspector.get_foreign_keys("product")}
    assert keys["fk_product_section"]["constrained_columns"] == ["section_id", "business_id"]
    assert keys["fk_product_section"]["referred_table"] == "catalog_section"
    assert keys["fk_product_section"]["referred_columns"] == ["id", "business_id"]
    # Sin ON DELETE SET NULL: pondría en NULL también business_id (research R13).
    assert keys["fk_product_section"]["options"].get("ondelete") is None


def test_los_productos_existentes_quedan_sin_seccion(legacy: Legacy) -> None:
    conn = legacy.connection
    _require_sections(conn)

    sections = conn.execute(text("SELECT section_id FROM product ORDER BY id")).scalars().all()

    assert sections
    assert set(sections) == {None}


def test_el_mismo_nombre_de_seccion_se_permite_en_dos_negocios_y_no_en_uno(
    fk_connection: Connection,
) -> None:
    _require_sections(fk_connection)
    _insert_section(fk_connection, 1, 1, "Tortas")
    _insert_section(fk_connection, 2, 2, "Tortas")  # otro negocio: se admite

    with pytest.raises(IntegrityError):
        _insert_section(fk_connection, 3, 1, "Tortas")


def test_un_producto_no_puede_estar_en_una_seccion_de_otro_negocio(
    fk_connection: Connection,
) -> None:
    _require_sections(fk_connection)
    _insert_section(fk_connection, 1, 1, "Tortas")
    _insert_section(fk_connection, 2, 2, "Panes")
    assign = text("UPDATE product SET section_id = :section_id WHERE id = 1")

    fk_connection.execute(assign, {"section_id": 1})  # la sección de su negocio: se admite
    with pytest.raises(IntegrityError):
        fk_connection.execute(assign, {"section_id": 2})


def test_downgrade_de_la_parte_b_borra_las_secciones_y_conserva_los_productos(
    alembic_config: Config, connection: Connection
) -> None:
    _require_sections(connection)
    _insert_coffee(connection)
    _insert_section(connection, 1, 1, "Bebidas")
    connection.execute(text("UPDATE product SET section_id = 1"))

    command.downgrade(alembic_config, CATALOG_LINK_REVISION)

    inspector = inspect(connection)
    assert "catalog_section" not in inspector.get_table_names()
    assert "section_id" not in {column["name"] for column in inspector.get_columns("product")}
    assert connection.execute(text("SELECT name FROM product")).scalars().all() == ["Café"]


# PED-118, parte C, ciclo C1 (research R14, data-model parte C): la foto de cada producto.

SECTIONS_REVISION = "6961773b42b3"
PRODUCT_PHOTO_COLUMNS = {
    "id",
    "business_id",
    "product_id",
    "photo_key",
    "media_type",
    "content",
    "updated_at",
}
INSERT_PHOTO = text(
    "INSERT INTO product_photo (business_id, product_id, photo_key, media_type, content, "
    "updated_at) VALUES (:business_id, :product_id, :photo_key, 'image/webp', :content, "
    "'2026-12-26 10:00:00')"
)


def _require_photos(connection: Connection) -> None:
    assert "product_photo" in inspect(connection).get_table_names(), "falta la migración"


def _insert_photo(
    connection: Connection, business_id: int, product_id: int, photo_key: str
) -> None:
    connection.execute(
        INSERT_PHOTO,
        {
            "business_id": business_id,
            "product_id": product_id,
            "photo_key": photo_key,
            "content": b"RIFF",
        },
    )


def test_la_migracion_crea_la_tabla_de_fotos(connection: Connection) -> None:
    inspector = inspect(connection)

    _require_photos(connection)
    columns = {column["name"]: column for column in inspector.get_columns("product_photo")}
    assert set(columns) == PRODUCT_PHOTO_COLUMNS
    assert isinstance(columns["content"]["type"], LargeBinary)
    assert not any(column["nullable"] for name, column in columns.items() if name != "id")
    uniques = {
        u["name"]: u["column_names"] for u in inspector.get_unique_constraints("product_photo")
    }
    assert uniques["uq_product_photo_product"] == ["product_id", "business_id"]
    assert uniques["uq_product_photo_key"] == ["photo_key"]
    keys = {fk["name"]: fk for fk in inspector.get_foreign_keys("product_photo")}
    assert keys["fk_product_photo_product"]["constrained_columns"] == ["product_id", "business_id"]
    assert keys["fk_product_photo_product"]["referred_table"] == "product"
    assert keys["fk_product_photo_product"]["referred_columns"] == ["id", "business_id"]
    assert keys["fk_product_photo_business"]["referred_table"] == "business"


def test_un_producto_tiene_como_maximo_una_foto(fk_connection: Connection) -> None:
    _require_photos(fk_connection)
    _insert_photo(fk_connection, 1, 1, "a" * 22)

    with pytest.raises(IntegrityError):
        _insert_photo(fk_connection, 1, 1, "b" * 22)


def test_dos_fotos_no_comparten_la_llave(fk_connection: Connection) -> None:
    _require_photos(fk_connection)
    _insert_photo(fk_connection, 1, 1, "a" * 22)

    with pytest.raises(IntegrityError):
        _insert_photo(fk_connection, 2, 2, "a" * 22)


def test_la_foto_no_puede_ser_de_un_producto_de_otro_negocio(fk_connection: Connection) -> None:
    _require_photos(fk_connection)

    _insert_photo(fk_connection, 2, 2, "a" * 22)  # el producto 2 es del negocio 2: se admite
    with pytest.raises(IntegrityError):
        _insert_photo(fk_connection, 2, 1, "b" * 22)  # el producto 1 es del negocio 1


def test_downgrade_de_la_parte_c_borra_las_fotos_y_conserva_los_productos(
    alembic_config: Config, connection: Connection
) -> None:
    _require_photos(connection)
    _insert_coffee(connection)
    _insert_photo(connection, 1, 1, "a" * 22)

    command.downgrade(alembic_config, SECTIONS_REVISION)

    assert "product_photo" not in inspect(connection).get_table_names()
    assert connection.execute(text("SELECT name FROM product")).scalars().all() == ["Café"]
