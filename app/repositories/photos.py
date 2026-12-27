"""Consultas y persistencia de las fotos de los productos (PED-118, parte C, research R14).

Todas filtran por negocio (principio VIII). Ninguna consulta de listado nombra `content`: solo
`get_photo_by_key` lo lee, para servir una foto (ADR 0008).
"""

from sqlmodel import Session

from app.models.photo import ProductPhoto


def find_photo(session: Session, product_id: int, *, business_id: int) -> ProductPhoto | None:
    """La foto del producto del negocio, o None."""
    raise NotImplementedError


def get_photo_by_key(session: Session, photo_key: str, *, business_id: int) -> ProductPhoto | None:
    """La foto del negocio con esa llave, o None si no existe o es de otro negocio."""
    raise NotImplementedError


def list_photo_keys(session: Session, *, business_id: int) -> dict[int, str]:
    """`{product_id: photo_key}` con una sola consulta que no lee el contenido."""
    raise NotImplementedError
