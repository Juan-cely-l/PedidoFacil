"""Enlaces del catálogo y origen de la cotización (PED-118, parte A).

Aditiva (specs/007-catalogo-con-fotos/research.md R11): crea `catalog_link` y agrega a `quote`
el origen (`mensaje` por defecto, para las cotizaciones existentes), la llave del pedido y el
enlace del que salió, y amplía el `CHECK` de `ai_outcome` con `not_used` (research R7).

La reversión pierde información: las cotizaciones del catálogo pasan de `not_used` a `disabled`
(el `CHECK` anterior no admite el valor nuevo) y dejan de distinguirse de las de mensaje.

Revision ID: 5d0c3e7a9b21
Revises: 281a92525a72
Create Date: 2026-12-23 20:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5d0c3e7a9b21"
down_revision: str | Sequence[str] | None = "281a92525a72"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

AI_OUTCOMES = ("ok", "timeout", "provider_error", "invalid_output", "disabled")
NOT_USED = "not_used"


def _in(values: Sequence[str]) -> str:
    return ", ".join(f"'{value}'" for value in values)


def upgrade() -> None:
    """Crea los enlaces y amplía la cotización."""
    op.create_table(
        "catalog_link",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("business_id", sa.Integer(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("channel", sa.String(length=16), nullable=False),
        sa.Column("chat_ref", sa.String(length=64), nullable=False),
        sa.Column("customer_username", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("quote_count", sa.Integer(), nullable=False, server_default="0"),
        sa.CheckConstraint("channel IN ('telegram', 'whatsapp')", name="ck_catalog_link_channel"),
        sa.CheckConstraint("quote_count BETWEEN 0 AND 5", name="ck_catalog_link_quote_count"),
        sa.ForeignKeyConstraint(
            ["business_id"], ["business.id"], name="fk_catalog_link_business", ondelete="RESTRICT"
        ),
        sa.UniqueConstraint("id", "business_id", name="uq_catalog_link_id_business"),
        sa.UniqueConstraint("token_hash", name="uq_catalog_link_token_hash"),
    )
    op.create_index("ix_catalog_link_expires_at", "catalog_link", ["expires_at"])

    with op.batch_alter_table("quote") as batch:
        batch.add_column(
            sa.Column("origin", sa.String(length=10), nullable=False, server_default="mensaje")
        )
        batch.add_column(sa.Column("order_key", sa.String(length=32), nullable=True))
        batch.add_column(sa.Column("catalog_link_id", sa.Integer(), nullable=True))
        batch.drop_constraint("ck_quote_ai_outcome", type_="check")
        batch.create_check_constraint(
            "ck_quote_ai_outcome", f"ai_outcome IN ({_in((*AI_OUTCOMES, NOT_USED))})"
        )
        batch.create_check_constraint("ck_quote_origin", "origin IN ('mensaje', 'catalogo')")
        batch.create_unique_constraint("uq_quote_business_order_key", ["business_id", "order_key"])


def downgrade() -> None:
    """Revierte. Las cotizaciones del catálogo quedan como `disabled` y sin origen."""
    op.execute(
        sa.text("UPDATE quote SET ai_outcome = 'disabled' WHERE ai_outcome = :old").bindparams(
            old=NOT_USED
        )
    )
    with op.batch_alter_table("quote") as batch:
        batch.drop_constraint("uq_quote_business_order_key", type_="unique")
        batch.drop_constraint("ck_quote_origin", type_="check")
        batch.drop_constraint("ck_quote_ai_outcome", type_="check")
        batch.create_check_constraint("ck_quote_ai_outcome", f"ai_outcome IN ({_in(AI_OUTCOMES)})")
        batch.drop_column("catalog_link_id")
        batch.drop_column("order_key")
        batch.drop_column("origin")
    op.drop_index("ix_catalog_link_expires_at", table_name="catalog_link")
    op.drop_table("catalog_link")
