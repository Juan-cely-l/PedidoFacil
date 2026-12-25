"""Arquitectura de los canales (PED-117, FR-005 y FR-008; ADR 0006).

La regla de qué se guarda vive en el servicio. Un adaptador de canal solo llama a
`quote_channel_message` y elige el texto según el caso: no reconoce saludos, no revisa los datos
de entrega ni usa la entrada de la web, que guarda siempre. Se lee el código con `ast`, así que un
comentario o un texto que mencione esos nombres no cuenta, y un alias en el import sí.
"""

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

# Un adaptador por línea. El de WhatsApp (ADR 0006) se agrega aquí cuando exista.
CHANNEL_ADAPTERS = [
    "app/routers/telegram.py",
    # PED-118 (research R3): la página del catálogo y los canales que envían su resumen.
    "app/routers/catalog_page.py",
    "app/services/channels.py",
]

# Lo que decide la regla o vuelve a analizar el mensaje: solo lo usa el servicio. Desde PED-118,
# también lo que calcula precios, numera o lee el catálogo por su cuenta (research R3).
FORBIDDEN_NAMES = frozenset(
    {
        "is_greeting",
        "has_delivery_data",
        "quote_message",
        "effective_price",
        "next_quote_number",
        "list_active_products_with_variants",
    }
)
FORBIDDEN_MODULES = frozenset({"app.services.greetings"})


def _used_names(tree: ast.Module) -> set[str]:
    """Nombres importados, llamados o leídos como atributo (`quotes.quote_message`)."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
    return names


def _imported_modules(tree: ast.Module) -> set[str]:
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module is not None:
            modules.add(node.module)
            modules.update(f"{node.module}.{alias.name}" for alias in node.names)
        elif isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
    return modules


@pytest.mark.parametrize("adapter", CHANNEL_ADAPTERS)
def test_un_adaptador_de_canal_no_decide_la_regla_ni_reanaliza_el_mensaje(adapter: str) -> None:
    """Pasa sin código nuevo: el adaptador ya cumple. Sensibilidad verificada por mutación el
    2026-12-23 en `app/routers/telegram.py`:

    - con `from app.services.greetings import is_greeting` y `if is_greeting(text) or ...` en
      `_Reply.answer`, falla con `AssertionError: assert {'is_greeting'} == set()`;
    - con `quotes.quote_message(` en lugar de `quotes.quote_channel_message(`, falla con
      `AssertionError: assert {'quote_message'} == set()`;
    - PED-118, A8: con `from app.services.catalog import effective_price` en
      `app/routers/catalog_page.py`, falla con `AssertionError: assert {'effective_price'} ==
      set()`.
    """
    tree = ast.parse((ROOT / adapter).read_text(encoding="utf-8"), filename=adapter)

    assert _used_names(tree) & FORBIDDEN_NAMES == set()
    assert _imported_modules(tree) & FORBIDDEN_MODULES == set()


# PED-118 (FR-010, SC-003): el pedido del catálogo no puede consultar la IA. No basta con que
# no reciba un extractor: tampoco importa nada desde donde pudiera llegar a ella.

AI_FREE_MODULES = [
    "app/services/catalog_orders.py",
]
# El cliente de la IA y los servicios que la consultan (`quote_message` y `quote_channel_message`
# viven en `app.services.quotes`).
AI_MODULES = ("pydantic_ai", "app.services.quote_ai", "app.services.quotes")


def _touches_ai(module: str) -> bool:
    return any(module == ai or module.startswith(f"{ai}.") for ai in AI_MODULES)


@pytest.mark.parametrize("path", AI_FREE_MODULES)
def test_el_pedido_del_catalogo_no_importa_nada_que_consulte_la_ia(path: str) -> None:
    """Sensibilidad verificada por mutación el 2026-12-23: con `from app.services import catalog,
    quotes` en `catalog_orders.py`, falla con `AssertionError: assert ['app.services.quotes'] ==
    []`.
    """
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"), filename=path)

    assert sorted(m for m in _imported_modules(tree) if _touches_ai(m)) == []


@pytest.mark.parametrize("adapter", CHANNEL_ADAPTERS)
def test_ningun_adaptador_de_canal_lee_los_repositorios(adapter: str) -> None:
    """PED-118, ciclo A8 (k), research R3: los adaptadores pasan por los servicios.

    Regresión: pasaba desde A6. Sensibilidad verificada por mutación el 2026-12-24: con `from
    app.repositories import quotes` en `app/services/channels.py`, falla con `AssertionError:
    assert ['app.reposit...ories.quotes'] == []`.
    """
    tree = ast.parse((ROOT / adapter).read_text(encoding="utf-8"), filename=adapter)

    assert sorted(m for m in _imported_modules(tree) if m.startswith("app.repositories")) == []
