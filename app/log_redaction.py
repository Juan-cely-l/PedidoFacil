"""Rutas del catálogo sin credenciales en los registros (PED-118, research R12, principio VI).

El token del enlace (`/pedir/<token>`) y la llave del pedido (`/listo/<order_key>`) abren
páginas sin sesión: son credenciales y nunca se escriben en un registro. uvicorn escribe la ruta
de cada petición en su registro de accesos y puede incluirla en el de errores; este filtro las
oculta antes de que lleguen a la salida que Render captura.
"""

import logging
import re

# Hasta el siguiente separador de la ruta o de la línea del registro.
_TOKEN = re.compile(r"/pedir/[^/?#\s\"']+")
_ORDER_KEY = re.compile(r"/listo/[^/?#\s\"']+")


def redact_catalog_paths(text: str) -> str:
    """Cambia `/pedir/<token>` por `/pedir/***` y `/listo/<order_key>` por `/listo/***`."""
    return _ORDER_KEY.sub("/listo/***", _TOKEN.sub("/pedir/***", text))


class CatalogPathFilter(logging.Filter):
    """Filtro de los registros de uvicorn: oculta las credenciales de las rutas del catálogo."""

    def filter(self, record: logging.LogRecord) -> bool:
        """Reescribe el mensaje, sus argumentos y la traza; nunca descarta el registro."""
        # El mensaje ya formateado, con sus argumentos: sirve para cualquier forma de registro.
        record.msg = redact_catalog_paths(record.getMessage())
        record.args = None
        if record.exc_info and not record.exc_text:
            # El formateador usa `exc_text` si ya existe: la traza sale sin las credenciales.
            record.exc_text = redact_catalog_paths(
                logging.Formatter().formatException(record.exc_info)
            )
        return True
