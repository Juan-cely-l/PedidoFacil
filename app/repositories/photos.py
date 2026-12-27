"""Consultas y persistencia de las fotos de los productos (PED-118, parte C, research R14).

Todas filtran por negocio (principio VIII). Ninguna consulta de listado nombra `content`: solo
`get_photo_by_key` lo lee, para servir una foto (ADR 0008). Solo `save_photo` y `delete_photo`
confirman la transacción.
"""

from sqlmodel import Session, col, select

from app.models.photo import ProductPhoto


def find_photo(session: Session, product_id: int, *, business_id: int) -> ProductPhoto | None:
    """La foto del producto del negocio, o None."""
    statement = select(ProductPhoto).where(
        col(ProductPhoto.product_id) == product_id, col(ProductPhoto.business_id) == business_id
    )
    return session.exec(statement).first()


def get_photo_by_key(session: Session, photo_key: str, *, business_id: int) -> ProductPhoto | None:
    """La foto del negocio con esa llave, o None si no existe o es de otro negocio."""
    statement = select(ProductPhoto).where(
        col(ProductPhoto.photo_key) == photo_key, col(ProductPhoto.business_id) == business_id
    )
    return session.exec(statement).first()


def list_photo_keys(session: Session, *, business_id: int) -> dict[int, str]:
    """`{product_id: photo_key}` con una sola consulta que no lee el contenido."""
    statement = select(col(ProductPhoto.product_id), col(ProductPhoto.photo_key)).where(
        col(ProductPhoto.business_id) == business_id
    )
    return dict(session.exec(statement).all())


def save_photo(session: Session, photo: ProductPhoto) -> None:
    """Guarda la foto, nueva o cambiada, y confirma la transacción."""
    session.add(photo)
    session.commit()


def delete_photo(session: Session, photo: ProductPhoto) -> None:
    """Borra la foto y confirma la transacción."""
    session.delete(photo)
    session.commit()
