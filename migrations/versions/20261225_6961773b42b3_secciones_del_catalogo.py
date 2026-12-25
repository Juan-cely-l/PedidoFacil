"""Secciones del catálogo (PED-118, parte B).

Aditiva (specs/007-catalogo-con-fotos/research.md R13): crea `catalog_section` y agrega a
`product` la sección, nula, con la llave compuesta `(section_id, business_id)` hacia
`catalog_section (id, business_id)`: un producto solo puede estar en una sección de su negocio.
Los productos existentes quedan sin sección. Sin `ON DELETE SET NULL`: al borrar una sección, sus
productos pasan a `NULL` por código (R13). En SQLite, `product` cambia con `batch_alter_table`.

La reversión pierde las secciones y la sección de cada producto; los productos se conservan.

Revision ID: 6961773b42b3
Revises: 5d0c3e7a9b21
Create Date: 2026-12-25 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "6961773b42b3"
down_revision: str | Sequence[str] | None = "5d0c3e7a9b21"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Crea las secciones y la sección de cada producto."""
    op.create_table(
        "catalog_section",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("business_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=50), nullable=False),
        sa.Column("name_key", sa.String(length=50), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["business_id"],
            ["business.id"],
            name="fk_catalog_section_business",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("business_id", "name_key", name="uq_catalog_section_name"),
        sa.UniqueConstraint("id", "business_id", name="uq_catalog_section_id_business"),
    )
    with op.batch_alter_table("product") as batch:
        batch.add_column(sa.Column("section_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(
            "fk_product_section",
            "catalog_section",
            ["section_id", "business_id"],
            ["id", "business_id"],
        )


def downgrade() -> None:
    """Revierte. Los productos se conservan, sin sección."""
    with op.batch_alter_table("product") as batch:
        batch.drop_constraint("fk_product_section", type_="foreignkey")
        batch.drop_column("section_id")
    op.drop_table("catalog_section")
