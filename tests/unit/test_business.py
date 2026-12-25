"""El puente provisional del negocio y su guarda (PED-112, FR-015, research R7).

Mientras exista un solo negocio, la web, el bot y la siembra operan sobre el negocio 1 a través
de una única función con nombre, `provisional_business_id`. PED-114 la reemplaza al resolver de
dónde sale el negocio de cada petición (DA-1), y tiene que tener exactamente una cosa que
reemplazar.
"""

import ast
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import text

import app.models  # noqa: F401  (registra las tablas en SQLModel.metadata)
from app.db import build_engine
from app.services.business import provisional_business_id

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app"
BRIDGE = APP / "services" / "business.py"
# Capas que reciben el negocio como parámetro: de aquí se derivan las funciones por negocio.
SCOPED_LAYERS = (APP / "services", APP / "repositories")
# Lo que resuelve el negocio de una entrada: el puente o la dependencia web que lo envuelve, y
# el enlace del catálogo (PED-118, T025b): la ruta pública toma el negocio del enlace que lo fijó
# al emitirse, y no del puente (especificación 007, FR-021).
BRIDGE_NAMES = {"provisional_business_id", "BusinessIdDep", "resolve_link"}


def test_el_puente_devuelve_el_negocio_que_crea_la_migracion() -> None:
    # Primero el puente: en el rojo falla aquí, por el esqueleto, y no por la migración.
    business_id = provisional_business_id()

    engine = build_engine("sqlite://")
    config = Config(str(ROOT / "alembic.ini"))
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "head")
        ids = conn.execute(text("SELECT id FROM business")).scalars().all()
    engine.dispose()

    assert ids == [business_id]


def _is_one(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and node.value == 1 and not isinstance(node.value, bool)


def _mentions_business_id(node: ast.AST) -> bool:
    return (isinstance(node, ast.Name) and node.id == "business_id") or (
        isinstance(node, ast.Attribute) and node.attr == "business_id"
    )


def _literal_business_one(tree: ast.AST) -> list[int]:
    """Líneas donde el negocio 1 aparece como literal: argumento, comparación o constante."""
    lines: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg == "business_id" and _is_one(node.value):
            lines.append(node.value.lineno)
        elif isinstance(node, ast.Compare):
            operands = [node.left, *node.comparators]
            if any(_mentions_business_id(o) for o in operands) and any(map(_is_one, operands)):
                lines.append(node.lineno)
        elif isinstance(node, ast.Assign) and _is_one(node.value):
            names = [t.id for t in node.targets if isinstance(t, ast.Name)]
            if any("BUSINESS" in name.upper() for name in names):
                lines.append(node.lineno)
    return lines


def _names(node: ast.AST) -> set[str]:
    """Nombres que el nodo usa o importa (incluidas las anotaciones de sus parámetros)."""
    names: set[str] = set()
    for child in ast.walk(node):
        if isinstance(child, ast.Name):
            names.add(child.id)
        elif isinstance(child, ast.Attribute):
            names.add(child.attr)
        elif isinstance(child, ast.alias):
            names.add(child.asname or child.name)
    return names


def _functions(tree: ast.AST) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    return [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)]


def _parameters(function: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    arguments = function.args
    every = [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs]
    return {argument.arg for argument in every}


def _callees(function: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    callees: set[str] = set()
    for node in ast.walk(function):
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                callees.add(node.func.id)
            elif isinstance(node.func, ast.Attribute):
                callees.add(node.func.attr)
    return callees


def _parsed() -> dict[Path, ast.Module]:
    return {path: ast.parse(path.read_text(encoding="utf-8")) for path in sorted(APP.rglob("*.py"))}


def _scoped_functions(modules: dict[Path, ast.Module]) -> set[str]:
    """Funciones de servicios y repositorios que reciben `business_id`: operan por negocio."""
    return {
        function.name
        for path, tree in modules.items()
        if path.is_relative_to(SCOPED_LAYERS[0]) or path.is_relative_to(SCOPED_LAYERS[1])
        for function in _functions(tree)
        if "business_id" in _parameters(function)
    }


def test_solo_el_puente_conoce_el_negocio_1() -> None:
    """Guarda de FR-015: cada entrada obtiene el negocio del puente y nunca de un literal.

    Las entradas se **derivan del código**, no de una lista: toda función de `app/` que llama a
    una función por negocio (de servicios o repositorios, con parámetro `business_id`) debe, o
    bien recibir ella misma `business_id` (lo propaga a quien la llama, que se revisa igual), o
    bien resolverlo con el puente (`provisional_business_id`, o `BusinessIdDep` en la web). Así
    una ruta, un comando del bot o un script nuevos quedan cubiertos sin tocar esta prueba.

    La otra fuente admitida es el enlace del catálogo (`resolve_link`; ampliación aprobada por el
    autor el 2026-12-23, PED-118, T025b): la ruta pública `/pedir/…` no tiene sesión ni puente, y
    el negocio sale del enlace, que lo guardó al emitirse. Es la otra entrada que la
    especificación 007 le pide a DA-1 de la especificación 006.

    La ampliación se verificó por mutación el 2026-12-24: una función en
    `app/routers/catalog_page.py` que llama a `catalog_view(…, business_id=2)` sin recibir
    `business_id`, sin el puente y sin `resolve_link` → falla con «app/routers/catalog_page.py:87:
    _mutacion_t025b llama a ['catalog_view'] sin recibir business_id ni usar el puente». Sin la
    ampliación, el verde de A7a fallaba igual con `catalog_page` (`apply_operation` y
    `catalog_view`).

    Además, el negocio 1 no puede aparecer como literal en `app/` fuera del puente (la migración
    vive en `migrations/`), y `BusinessIdDep` tiene que construirse con el puente.

    Límites conocidos: no ve llamadas indirectas (`getattr`, funciones guardadas en variables) ni
    funciones por negocio cuyo parámetro no se llame `business_id`. Si en el rojo ninguna función
    recibe `business_id`, la guarda falla: sin funciones por negocio no hay nada que proteger.

    Verificada por mutación el 2026-12-17: una función en `app/routers/catalog.py` que llama a
    `catalog.create_product(…, business_id=7)` sin recibir `business_id` ni usar el puente →
    falla con `AssertionError` y el problema «app/routers/catalog.py:202: _mutacion_t026 llama a
    ['create_product'] sin recibir business_id ni usar el puente».
    """
    modules = _parsed()
    scoped = _scoped_functions(modules)
    problems: list[str] = [] if scoped else ["ninguna función de servicio recibe business_id"]

    for path, tree in modules.items():
        if path == BRIDGE:
            continue
        where = path.relative_to(ROOT)
        problems.extend(
            f"{where}:{line}: negocio 1 como literal" for line in _literal_business_one(tree)
        )
        for function in _functions(tree):
            calls = _callees(function) & scoped
            if not calls or "business_id" in _parameters(function):
                continue
            if not _names(function) & BRIDGE_NAMES:
                problems.append(
                    f"{where}:{function.lineno}: {function.name} llama a {sorted(calls)} "
                    "sin recibir business_id ni usar el puente"
                )

    dependencies = modules[APP / "dependencies.py"]
    dep_built_with_bridge = any(
        isinstance(node, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "BusinessIdDep" for t in node.targets)
        and "provisional_business_id" in _names(node.value)
        for node in ast.walk(dependencies)
    )
    if not dep_built_with_bridge:
        problems.append("app/dependencies.py: BusinessIdDep no se construye con el puente")

    assert problems == []
