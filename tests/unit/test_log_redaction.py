"""Los registros de uvicorn no llevan el token del enlace ni la llave del pedido (PED-118, A8 (l)).

research R12 y principio VI. Se usan los loggers reales de uvicorn (`uvicorn.access` y
`uvicorn.error`), con un registro de la misma forma que el de uvicorn 0.x
(`protocols/http/h11_impl.py`): `'%s - "%s %s HTTP/%s" %d'` con la ruta y la consulta como
argumentos. El filtro se instala al crear la aplicación (`_configure_logging`).
"""

import io
import logging
from collections.abc import Iterator

import pytest

from app.config import Settings
from app.log_redaction import CatalogPathFilter, redact_catalog_paths

TOKEN = "T" * 43  # la forma de token_urlsafe(32), sin entropía: no es un secreto
ORDER_KEY = "K" * 22  # la forma de token_urlsafe(16)
ACCESS_FORMAT = '%s - "%s %s HTTP/%s" %d'


@pytest.fixture
def uvicorn_output(test_settings: Settings) -> Iterator[io.StringIO]:
    """La salida de los loggers reales de uvicorn, después de crear la aplicación."""
    from app.main import create_app  # noqa: PLC0415  (app.main crea la app al importarse)

    create_app(test_settings)
    output = io.StringIO()
    handler = logging.StreamHandler(output)
    handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    loggers = [logging.getLogger("uvicorn.access"), logging.getLogger("uvicorn.error")]
    levels = [logger.level for logger in loggers]
    for logger in loggers:
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    yield output
    for logger, level in zip(loggers, levels, strict=True):
        logger.removeHandler(handler)
        logger.setLevel(level)


@pytest.mark.parametrize(
    ("method", "path", "expected"),
    [
        pytest.param("GET", f"/pedir/{TOKEN}", "/pedir/***", id="catalogo"),
        pytest.param("GET", f"/pedir/{TOKEN}?s=7x2&op=mas%3A3", "/pedir/***?s=7x2", id="toque"),
        pytest.param(
            "GET", f"/pedir/{TOKEN}/pedido?s=7x2", "/pedir/***/pedido?s=7x2", id="resumen"
        ),
        pytest.param("POST", f"/pedir/{TOKEN}/pedido", "/pedir/***/pedido", id="pedir"),
        pytest.param(
            "GET", f"/pedir/{TOKEN}/listo/{ORDER_KEY}", "/pedir/***/listo/***", id="confirmacion"
        ),
    ],
)
def test_el_registro_de_accesos_de_uvicorn_oculta_el_token_y_la_llave(
    uvicorn_output: io.StringIO, method: str, path: str, expected: str
) -> None:
    logging.getLogger("uvicorn.access").info(
        ACCESS_FORMAT, "203.0.113.7:51234", method, path, "1.1", 200
    )

    line = uvicorn_output.getvalue()
    assert TOKEN not in line
    assert ORDER_KEY not in line
    assert f'"{method} {expected}' in line  # la ruta sigue sirviendo para diagnosticar


def test_el_registro_de_errores_de_uvicorn_oculta_el_token_en_el_mensaje_y_en_la_traza(
    uvicorn_output: io.StringIO,
) -> None:
    error = RuntimeError(f"falló /pedir/{TOKEN}/listo/{ORDER_KEY}")

    try:
        raise error
    except RuntimeError:
        logging.getLogger("uvicorn.error").exception(
            "Exception in ASGI application %s", f"/pedir/{TOKEN}/pedido"
        )

    output = uvicorn_output.getvalue()
    assert "RuntimeError" in output  # la traza sigue ahí
    assert "/pedir/***" in output
    assert TOKEN not in output
    assert ORDER_KEY not in output


def test_las_demas_rutas_no_cambian() -> None:
    assert redact_catalog_paths('GET /cotizaciones/12?pagina=2 HTTP/1.1" 200') == (
        'GET /cotizaciones/12?pagina=2 HTTP/1.1" 200'
    )
    assert redact_catalog_paths(f'"GET /pedir/{TOKEN} HTTP/1.1"') == '"GET /pedir/*** HTTP/1.1"'


def test_el_filtro_nunca_descarta_un_registro() -> None:
    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        ACCESS_FORMAT,
        ("203.0.113.7:51234", "GET", f"/pedir/{TOKEN}", "1.1", 200),
        None,
    )

    assert CatalogPathFilter().filter(record) is True
    assert TOKEN not in record.getMessage()


# PED-118, parte C, ciclo F1: el filtro y el formateador real de uvicorn juntos.
#
# Con `fastapi run` y con `uvicorn`, el registro de accesos usa `uvicorn.logging.AccessFormatter`,
# que desempaca los 5 argumentos del registro (cliente, método, ruta, versión y estado). Si el
# filtro deja `record.args` en None, el formateador falla y la línea se pierde («Logging error»).

ACCESS_FMT = '%(levelprefix)s %(client_addr)s - "%(request_line)s" %(status_code)s'
CLIENT = "203.0.113.7:51234"


def _access_record(path: str) -> logging.LogRecord:
    return logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        ACCESS_FORMAT,
        (CLIENT, "GET", path, "1.1", 200),
        None,
    )


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        pytest.param(f"/pedir/{TOKEN}?s=7x2", "/pedir/***?s=7x2", id="token"),
        pytest.param(f"/pedir/{TOKEN}/listo/{ORDER_KEY}", "/pedir/***/listo/***", id="llave"),
    ],
)
def test_el_formateador_de_accesos_de_uvicorn_escribe_la_linea_completa_sin_credenciales(
    path: str, expected: str
) -> None:
    from uvicorn.logging import AccessFormatter  # noqa: PLC0415  (el de uvicorn, como en Render)

    record = _access_record(path)

    assert CatalogPathFilter().filter(record) is True
    line = AccessFormatter(fmt=ACCESS_FMT, use_colors=False).format(record)

    assert line.endswith(f'{CLIENT} - "GET {expected} HTTP/1.1" 200 OK')
    assert TOKEN not in line
    assert ORDER_KEY not in line


def test_el_formateador_de_errores_de_uvicorn_sigue_ocultando_el_token() -> None:
    """Pasaba desde el rojo. Sensibilidad verificada por mutación el 2026-12-28: con el filtro sin
    ocultar los argumentos de la tupla, falla con `assert False` (la línea trae el token)."""
    from uvicorn.logging import DefaultFormatter  # noqa: PLC0415

    record = logging.LogRecord(
        "uvicorn.error",
        logging.ERROR,
        __file__,
        1,
        "Exception in ASGI application %s",
        (f"/pedir/{TOKEN}/pedido",),
        None,
    )

    assert CatalogPathFilter().filter(record) is True
    line = DefaultFormatter(fmt="%(levelprefix)s %(message)s", use_colors=False).format(record)

    assert line.endswith("Exception in ASGI application /pedir/***/pedido")
    assert TOKEN not in line


def test_un_registro_sin_argumentos_tambien_oculta_el_token() -> None:
    """La rama sin argumentos del filtro (ciclo F1): el mensaje mismo trae la ruta.

    Pasaba al escribirla, después del verde. Sensibilidad verificada por mutación el 2026-12-28:
    sin ocultar el mensaje, falla con `assert 'falló /pedir...TTTTTT/pedido' == ...`.
    """
    record = logging.LogRecord(
        "uvicorn.error", logging.ERROR, __file__, 1, f"falló /pedir/{TOKEN}/pedido", None, None
    )

    assert CatalogPathFilter().filter(record) is True
    assert record.getMessage() == "falló /pedir/***/pedido"
