"""Rutas del catálogo sin credenciales en los registros (PED-118, research R12, principio VI).

El token del enlace (`/pedir/<token>`) y la llave del pedido (`/listo/<order_key>`) abren
páginas sin sesión: son credenciales y nunca se escriben en un registro. uvicorn escribe la ruta
de cada petición en su registro de accesos y puede incluirla en el de errores; este filtro las
oculta antes de que lleguen a la salida que Render captura.
"""

import logging


def redact_catalog_paths(text: str) -> str:
    """Cambia `/pedir/<token>` por `/pedir/***` y `/listo/<order_key>` por `/listo/***`."""
    raise NotImplementedError


class CatalogPathFilter(logging.Filter):
    """Filtro de los registros de uvicorn: oculta las credenciales de las rutas del catálogo."""

    def filter(self, record: logging.LogRecord) -> bool:
        """Reescribe el mensaje, sus argumentos y la traza; nunca descarta el registro."""
        raise NotImplementedError
