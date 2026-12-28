"""Fotos de los productos (PED-118, parte C; ADR 0008).

Aditiva (specs/007-catalogo-con-fotos/research.md R14): solo crea `product_photo`, con la llave
compuesta `(product_id, business_id)` hacia `product (id, business_id)`, una foto por producto y
`photo_key` única. No cambia ninguna tabla existente, así que no necesita `batch_alter_table`.
`content` es `BYTEA` en PostgreSQL y `BLOB` en SQLite.

La reversión borra todas las fotos; los productos se conservan.

Revision ID: b7c41e9d2a50
Revises: 6961773b42b3
Create Date: 2026-12-26 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b7c41e9d2a50"
down_revision: str | Sequence[str] | None = "6961773b42b3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Crea la tabla de las fotos."""
    op.create_table(
        "product_photo",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("business_id", sa.Integer(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("photo_key", sa.String(length=32), nullable=False),
        sa.Column("media_type", sa.String(length=16), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["business_id"],
            ["business.id"],
            name="fk_product_photo_business",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["product_id", "business_id"],
            ["product.id", "product.business_id"],
            name="fk_product_photo_product",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("product_id", "business_id", name="uq_product_photo_product"),
        sa.UniqueConstraint("photo_key", name="uq_product_photo_key"),
    )


def downgrade() -> None:
    """Revierte. Se pierden las fotos; los productos se conservan."""
    op.drop_table("product_photo")
