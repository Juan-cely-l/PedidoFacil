"""Consultas y persistencia del catálogo."""

from sqlalchemy.orm import selectinload
from sqlmodel import Session, SQLModel, col, select

from app.models.catalog import Product, ProductVariant


def get_product(session: Session, product_id: int, *, business_id: int) -> Product | None:
    """Busca un producto del negocio por id; uno de otro negocio no se encuentra (FR-013)."""
    statement = select(Product).where(
        col(Product.id) == product_id, col(Product.business_id) == business_id
    )
    return session.exec(statement).first()


def list_products(session: Session, *, business_id: int, include_inactive: bool) -> list[Product]:
    """Productos del negocio ordenados por nombre; solo los activos salvo que se pidan todos."""
    statement = (
        select(Product)
        .where(col(Product.business_id) == business_id)
        .order_by(col(Product.name_key), col(Product.id))
    )
    if not include_inactive:
        statement = statement.where(col(Product.is_active))
    return list(session.exec(statement).all())


def find_active_product_by_key(
    session: Session, name_key: str, *, business_id: int
) -> Product | None:
    """Producto activo del negocio con esa clave de nombre."""
    statement = select(Product).where(
        col(Product.business_id) == business_id,
        col(Product.name_key) == name_key,
        col(Product.is_active),
    )
    return session.exec(statement).first()


def save[Model: SQLModel](session: Session, obj: Model) -> Model:
    """Guarda el registro y lo devuelve con su id."""
    session.add(obj)
    session.commit()
    session.refresh(obj)
    return obj


def find_active_variant(
    session: Session, product_id: int, kind: str, value_key: str, *, business_id: int
) -> ProductVariant | None:
    """Variante activa del producto del negocio con ese tipo y valor."""
    statement = select(ProductVariant).where(
        col(ProductVariant.business_id) == business_id,
        col(ProductVariant.product_id) == product_id,
        col(ProductVariant.kind) == kind,
        col(ProductVariant.value_key) == value_key,
        col(ProductVariant.is_active),
    )
    return session.exec(statement).first()


def list_active_products_with_variants(session: Session, *, business_id: int) -> list[Product]:
    """Productos activos del negocio con sus variantes, en una sola consulta extra (sin N+1).

    Las variantes cargadas son las del producto, que la llave compuesta mantiene en su mismo
    negocio (FR-003).
    """
    statement = (
        select(Product)
        .where(col(Product.business_id) == business_id, col(Product.is_active))
        .options(selectinload(Product.variants))  # type: ignore[arg-type]
    )
    return list(session.exec(statement).all())
