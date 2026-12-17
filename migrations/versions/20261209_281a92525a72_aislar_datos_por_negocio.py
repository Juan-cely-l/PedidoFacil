"""Aislar los datos por negocio (PED-112, HU-23).

Crea la tabla de negocios, asigna todo lo existente al negocio 1 y agrega `business_id` a
productos, variantes, cotizaciones y líneas, con llaves compuestas que la base impone (FR-003) y
el número de cotización por negocio (FR-005).

Funciona sobre una base que ya tiene datos, en cinco pasos (spec RD-1, plan «Secuencia de la
migración»). De un tirón falla: agregar una columna obligatoria sin valor rompe sobre tablas con
filas. Todo corre en la transacción de `migrations/env.py`: en PostgreSQL, un fallo en
cualquier paso deshace la migración entera (research R9).

Revision ID: 281a92525a72
Revises: 614686bd97d9
Create Date: 2026-12-09 08:43:16.725798
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "281a92525a72"
down_revision: str | Sequence[str] | None = "614686bd97d9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CURRENT_BUSINESS_ID = 1
# Provisional: se cambiará cuando exista el alta de negocios.
CURRENT_BUSINESS_NAME = "Negocio principal"

# En el orden en que se enlazan: cada tabla apunta solo a las anteriores.
BUSINESS_TABLES = ("product", "product_variant", "quote", "quote_line")
BUSINESS_KEYS = {
    "product": "fk_product_business",
    "product_variant": "fk_variant_business",
    "quote": "fk_quote_business",
    "quote_line": "fk_quote_line_business",
}
# Destinos de las llaves compuestas.
ID_BUSINESS_UNIQUES = {
    "product": "uq_product_id_business",
    "product_variant": "uq_variant_id_business",
    "quote": "uq_quote_id_business",
}
# (tabla, columna, tabla referida, nombre de la llave compuesta, acción al borrar)
COMPOSITE_KEYS = (
    ("product_variant", "product_id", "product", "fk_variant_product_business", "RESTRICT"),
    ("quote_line", "quote_id", "quote", "fk_quote_line_quote_business", "CASCADE"),
    ("quote_line", "product_id", "product", "fk_quote_line_product_business", "RESTRICT"),
    ("quote_line", "variant_id", "product_variant", "fk_quote_line_variant_business", "RESTRICT"),
)

# Las llaves simples anteriores se crearon sin nombre (research R3). En SQLite el modo por lotes
# les pone este nombre al reflejarlas; en PostgreSQL se usa el nombre que les puso la base.
LEGACY_NAMING = {"fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s"}


def upgrade() -> None:
    """Aplica la migración en cinco pasos."""
    # Paso 1: la tabla de negocios.
    op.create_table(
        "business",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("last_quote_number", sa.Integer(), nullable=False),
        sa.CheckConstraint("last_quote_number >= 0", name="ck_business_last_quote_number"),
        sa.PrimaryKeyConstraint("id"),
    )

    # Paso 2: el negocio actual. En PostgreSQL, un id explícito no avanza la secuencia: sin
    # ajustarla, el próximo negocio pediría el 1 y chocaría (research R10).
    op.execute(
        sa.text(
            "INSERT INTO business (id, name, last_quote_number) VALUES (:id, :name, 0)"
        ).bindparams(id=CURRENT_BUSINESS_ID, name=CURRENT_BUSINESS_NAME)
    )
    if op.get_bind().dialect.name == "postgresql":
        op.execute("SELECT setval(pg_get_serial_sequence('business', 'id'), 1)")

    # Paso 3: columnas opcionales, para que existan antes de tener valor.
    for table in BUSINESS_TABLES:
        op.add_column(table, sa.Column("business_id", sa.Integer(), nullable=True))
    op.add_column("quote", sa.Column("number", sa.Integer(), nullable=True))

    # Paso 4: rellenar. Cada cotización conserva como número su id: los enlaces ya enviados por
    # Telegram (/cotizaciones/<n>) siguen apuntando a la misma cotización.
    for table in BUSINESS_TABLES:
        op.execute(
            sa.text(f"UPDATE {table} SET business_id = :id").bindparams(  # noqa: S608
                id=CURRENT_BUSINESS_ID
            )
        )
    op.execute("UPDATE quote SET number = id")
    op.execute(
        sa.text(
            "UPDATE business SET last_quote_number = "
            "(SELECT COALESCE(max(id), 0) FROM quote) WHERE id = :id"
        ).bindparams(id=CURRENT_BUSINESS_ID)
    )

    # Paso 5: exigir y enlazar, recién con todo relleno. Los índices parciales se quitan antes
    # y se recrean después: así no dependen de que el modo por lotes de SQLite los refleje.
    op.drop_index("ux_product_active_name", table_name="product")
    op.drop_index("ux_variant_active_kind_value", table_name="product_variant")
    legacy_names = {
        (table, column): _legacy_key_name(table, column, referred)
        for table, column, referred, _name, _ondelete in COMPOSITE_KEYS
    }
    for table in BUSINESS_TABLES:
        with op.batch_alter_table(table, naming_convention=LEGACY_NAMING) as batch:
            batch.alter_column("business_id", existing_type=sa.Integer(), nullable=False)
            batch.create_foreign_key(
                BUSINESS_KEYS[table], "business", ["business_id"], ["id"], ondelete="RESTRICT"
            )
            if table in ID_BUSINESS_UNIQUES:
                batch.create_unique_constraint(ID_BUSINESS_UNIQUES[table], ["id", "business_id"])
            if table == "quote":
                batch.alter_column("number", existing_type=sa.Integer(), nullable=False)
                batch.create_unique_constraint(
                    "uq_quote_business_number", ["business_id", "number"]
                )
            for key_table, column, referred, name, ondelete in COMPOSITE_KEYS:
                if key_table != table:
                    continue
                batch.drop_constraint(legacy_names[(table, column)], type_="foreignkey")
                batch.create_foreign_key(
                    name,
                    referred,
                    [column, "business_id"],
                    ["id", "business_id"],
                    ondelete=ondelete,
                )
    _create_active_name_index(["business_id", "name_key"])
    _create_active_variant_index()


def downgrade() -> None:
    """Revierte, solo si hay un único negocio (FR-010).

    Con varios negocios, revertir quitaría `business_id` y mezclaría los datos de todos en uno
    solo: se niega antes de tocar nada.
    """
    count = op.get_bind().execute(sa.text("SELECT count(*) FROM business")).scalar_one()
    if count > 1:
        message = (
            f"No se puede revertir PED-112: hay {count} negocios. Revertir quitaría la columna "
            "business_id y mezclaría los datos de todos en uno solo. Deja un único negocio "
            "antes de revertir."
        )
        raise RuntimeError(message)

    op.drop_index("ux_product_active_name", table_name="product")
    op.drop_index("ux_variant_active_kind_value", table_name="product_variant")
    for table in reversed(BUSINESS_TABLES):
        with op.batch_alter_table(table) as batch:
            for key_table, column, referred, name, ondelete in COMPOSITE_KEYS:
                if key_table != table:
                    continue
                batch.drop_constraint(name, type_="foreignkey")
                # El nombre que PostgreSQL les dio al crearlas sin nombre: así la reversión lo
                # deja como estaba (en SQLite no tenían nombre; tenerlo no cambia nada).
                batch.create_foreign_key(
                    f"{table}_{column}_fkey", referred, [column], ["id"], ondelete=ondelete
                )
            if table == "quote":
                batch.drop_constraint("uq_quote_business_number", type_="unique")
                batch.drop_column("number")
            if table in ID_BUSINESS_UNIQUES:
                batch.drop_constraint(ID_BUSINESS_UNIQUES[table], type_="unique")
            batch.drop_constraint(BUSINESS_KEYS[table], type_="foreignkey")
            batch.drop_column("business_id")
    _create_active_name_index(["name_key"])
    _create_active_variant_index()
    op.drop_table("business")


def _legacy_key_name(table: str, column: str, referred: str) -> str:
    """Nombre de la llave simple anterior: el real en PostgreSQL, el convenido en SQLite."""
    for key in sa.inspect(op.get_bind()).get_foreign_keys(table):
        if key["constrained_columns"] == [column] and key["referred_table"] == referred:
            name = key["name"]
            return name if name else f"fk_{table}_{column}_{referred}"
    message = f"No se encontró la llave de {table}.{column} hacia {referred}"
    raise RuntimeError(message)


def _create_active_name_index(columns: list[str]) -> None:
    """Nombre único entre productos activos (dentro de cada negocio desde PED-112)."""
    op.create_index(
        "ux_product_active_name",
        "product",
        columns,
        unique=True,
        sqlite_where=sa.text("is_active"),
        postgresql_where=sa.text("is_active"),
    )


def _create_active_variant_index() -> None:
    """Variante única entre activas del mismo producto (sin cambios en PED-112)."""
    op.create_index(
        "ux_variant_active_kind_value",
        "product_variant",
        ["product_id", "kind", "value_key"],
        unique=True,
        sqlite_where=sa.text("is_active"),
        postgresql_where=sa.text("is_active"),
    )
