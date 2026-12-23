---
description: "Tareas de PED-112 · HU-23 Aislamiento entre negocios (primera subtarea)"
---

# Tareas: PED-112 · HU-23 Aislamiento entre negocios

**Entrada**: documentos de diseño en `specs/006-aislamiento-entre-negocios/`

**Prerrequisitos**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/business-scoped-services.md](contracts/business-scoped-services.md),
[quickstart.md](quickstart.md)

**Alcance**: solo PED-112, historias 1 y 2 de la spec (FR-001 a FR-015). Las historias 3 (RLS,
PED-114) y 4 (PostgreSQL en la CI, PED-113) no tienen tareas aquí.

**Pruebas**: obligatorias (TDD estricto, principio I). Tres ciclos, cada uno así:

1. **Rojo**: se escriben las pruebas del ciclo. Lo que aún no existe y se puede esbozar sin
   implementar (un módulo o una función nueva) se crea como esqueleto con firma tipada y
   `raise NotImplementedError`. Las líneas de prueba que referencian código inexistente llevan
   `# type: ignore[<código>]`.
2. Se ejecuta `uv run pytest` y se comprueba que **cada** prueba nueva falla por la razón de la
   tabla «Orden de las pruebas» de plan.md. Nunca `ImportError` ni un error de sintaxis.
3. **⛔ ALTO, revisión del autor**: no se escribe código de producción hasta que el autor apruebe
   las pruebas. Con la aprobación, commit `test(PED-112): …`.
4. **Verde**: el código mínimo para que pase todo. Con `uv run pytest`, `uv run ruff check .` y
   `uv run mypy` en verde, commit `feat(PED-112): …` (retira los `# type: ignore` del rojo).
5. **Refactor** (si aplica): con todo en verde y las mismas tres comprobaciones, commit
   `refactor(PED-112): …`.

Si un hook de pre-commit modifica archivos o falla: corregir, `git add` y repetir el commit; nunca
`--no-verify`. Si `pre-commit` no está en el `PATH`, se hace el commit con `.venv/bin` en el
`PATH`. Ningún push ni PR sin pedirlo.

## Formato: `[ID] [P?] [Historia] Descripción`

- **[P]**: puede hacerse en paralelo (archivos distintos, sin dependencias pendientes).
- **[US1]** / **[US2]**: historia 1 (migración y datos existentes) / historia 2 (cada negocio
  opera solo sobre lo suyo).
- **⛔ ALTO**: punto de revisión obligatorio del autor.
- **🔑 PERMISO**: acción sobre un servicio externo; se pide al autor antes de ejecutarla.
- Rutas relativas a la raíz del repositorio.

## Convenciones para las pruebas

- **SQLite en memoria** para todo, salvo la prueba de concurrencia (T036), que usa PostgreSQL
  local en Docker y se omite sin `TEST_POSTGRES_URL` (research R13).
- **Llaves foráneas en SQLite**: las pruebas que exigen un rechazo por llave foránea usan la
  fixture con `PRAGMA foreign_keys = ON`, activado **después** de migrar y fuera de una
  transacción, y nunca en `build_engine` (research R2).
- **Negocios en las pruebas**: el negocio 1 se llama `"Negocio principal"`. Los demás negocios de
  prueba se crean con un ayudante de `tests/conftest.py` y nombres como `"Negocio A"` y
  `"Negocio B"`. Los `id` y números de cotización de distintos negocios se eligen para que **no
  coincidan**: así una prueba no pasa por casualidad.
- **Nunca se llama a Gemini ni a Telegram** (principio II): `FunctionModel`/`TestModel` y
  `httpx2.MockTransport`, como en las pruebas existentes.
- **Sin precios de la IA** (principio V): los precios esperados salen siempre del catálogo de la
  prueba.
- **Archivos protegidos**: `tests/conftest.py`, `tests/doubles.py` y los archivos de prueba
  existentes activan la confirmación del hook `guard_files.py`. Se amplían; **toda aserción
  existente que cambie se lista en el ⛔ ALTO** para que el autor la apruebe explícitamente.
- **Nombres** de pruebas en español; identificadores en inglés.

---

## Fase 1: Preparación

**Propósito**: confirmar el punto de partida.

- [x] T001 Confirmar que la rama es `feature/PED-112-business-id`, ejecutar `uv sync` y `uv run pytest`, y anotar la línea base (877 pruebas en verde el 2026-12-08). Si el número cambió, anotar el nuevo en el mensaje del primer commit `test(PED-112)`.

No hay fase de fundamentos aparte: el esquema y las firmas de escritura son la historia 1 y no se
pueden separar (plan.md, «Orden de las pruebas»).

---

## Fase 2: Historia 1, ciclo 1: lo que existe pasa a ser del negocio 1, sin perder nada (P1) 🎯 MVP

**Objetivo**: entidad `Business`, `business_id` en las cuatro tablas, número por negocio, llaves
compuestas, migración por pasos con reversión protegida, puente provisional único y escrituras
con negocio (FR-001 a FR-010, FR-015).

**Prueba independiente**: con una base que tiene datos en la estructura anterior, `upgrade head`
crea el negocio 1, le asigna todo y no cambia ningún dato; la base rechaza filas sin negocio o
cruzadas entre negocios; la reversión funciona con un negocio y se niega con dos.

### Pruebas del ciclo 1 (rojo) ⚠️

- [x] T002 [US1] En `tests/integration/test_migrations.py`, agregar el ayudante `_require_business_table(connection)` (mismo patrón que `_require_quote_tables`: `assert "business" in tables, "falta la tabla business"`) y la fixture `legacy_connection`, que:
  1. migra hasta `614686bd97d9` con `command.upgrade(alembic_config, "614686bd97d9")`;
  2. inserta con SQL directo, en la estructura anterior: productos `id` 1 («Torta de chocolate», 45000) y 2 («Café», 3500); la variante `id` 1 del producto 1 (`tamano`, «Mediana»); las cotizaciones `id` 1 y 3 (sin `id` 2); en la 1 una línea `lista` con producto 1 y variante 1, y en la 3 una línea `por_revisar` sin producto (`no_reconocido`);
  3. guarda una «foto» por tabla (conteo y filas completas ordenadas por `id`, sin columnas nuevas);
  4. ejecuta `command.upgrade(alembic_config, "head")` y entrega la conexión y la foto.
- [x] T003 [US1] En `tests/integration/test_migrations.py`, con `legacy_connection`, las pruebas 1 a 3 del ciclo 1 de plan.md. Cada una empieza llamando a `_require_business_table`:
  - `test_la_migracion_asigna_los_datos_existentes_al_negocio_1`: `SELECT id, name FROM business` es `[(1, "Negocio principal")]` y las cuatro tablas tienen 0 filas con `business_id IS NOT 1`;
  - `test_la_migracion_conserva_conteos_y_contenido`: conteos y filas (columnas anteriores) iguales a la foto;
  - `test_la_migracion_conserva_el_numero_de_las_cotizaciones_existentes`: `number` es 1 y 3 para los `id` 1 y 3, y `business.last_quote_number` es 3.
  **Rojo esperado**: `AssertionError: falta la tabla business` (la revisión no existe y `upgrade head` no hace nada).
- [x] T004 [US1] En `tests/integration/test_migrations.py`, la fixture `fk_connection`: aplica las migraciones en una transacción y la confirma; después, en una conexión nueva y **fuera de transacción**, ejecuta `PRAGMA foreign_keys = ON`; inserta el negocio 2 (`"Negocio B"`) y entrega la conexión. Con ella:
  - `test_las_llaves_foraneas_estan_activas_en_la_fixture`: `PRAGMA foreign_keys` devuelve 1 (cordura, research R2);
  - `test_la_base_rechaza_filas_sin_negocio` (parametrizada en `product`, `product_variant`, `quote`, `quote_line`): `IntegrityError` al insertar con `business_id` NULL;
  - `test_la_base_rechaza_un_negocio_inexistente`: `IntegrityError` al insertar un producto con `business_id = 99`;
  - `test_la_base_rechaza_referencias_entre_negocios` (parametrizada): una variante del negocio 2 sobre un producto del 1 (`fk_variant_product_business`); una línea del 2 en una cotización del 1 (`fk_quote_line_quote_business`); una línea de una cotización del 2 que apunta al producto del 1 (`fk_quote_line_product_business`) o a su variante (`fk_quote_line_variant_business`). Todas `IntegrityError`;
  - `test_una_linea_por_revisar_sin_producto_se_guarda_con_llaves_activas`: con `product_id` y `variant_id` nulos, la llave compuesta no se verifica (`MATCH SIMPLE`);
  - `test_el_mismo_nombre_activo_se_permite_en_dos_negocios_y_no_en_uno` (FR-004);
  - `test_el_mismo_numero_de_cotizacion_se_permite_en_dos_negocios_y_no_en_uno` (`uq_quote_business_number`).
  **Rojo esperado**: `AssertionError: falta la tabla business` (la fixture llama a `_require_business_table` antes de insertar el negocio 2).
- [x] T005 [US1] En `tests/integration/test_migrations.py`, las pruebas de reversión (FR-010):
  - `test_la_reversion_con_un_negocio_conserva_los_datos`: con `legacy_connection`, `command.downgrade(alembic_config, "614686bd97d9")`; no existe `business`, ninguna tabla tiene `business_id` ni `quote.number`, y conteos y filas son iguales a la foto;
  - `test_la_reversion_con_dos_negocios_falla_y_no_cambia_nada`: con `legacy_connection` más un negocio 2, `pytest.raises(RuntimeError, match="hay 2 negocios")` alrededor del `downgrade`; después siguen existiendo `business` (2 filas) y las columnas nuevas, con los mismos datos.
  **Rojo esperado**: `AssertionError: falta la tabla business`.
- [x] T006 [US1] En `tests/integration/test_migrations.py`, ajustar las pruebas existentes al esquema nuevo (**cambian aserciones existentes; se listan en el ⛔ ALTO T012**):
  - la fixture `connection` y los `INSERT` de las pruebas actuales (`_insert_coffee`, `INSERT_VARIANT`, `INSERT_QUOTE`, `INSERT_LINE`, el `INSERT` de productos) insertan antes el negocio 1 (o lo leen) y pasan `business_id = 1`; `INSERT_QUOTE` pasa `number`;
  - `test_downgrade_de_un_paso_elimina_solo_las_tablas_de_cotizacion` baja a `"e9fd0f23227f"` por nombre en lugar de `"-1"` (con `-1` revertiría PED-112) y pasa a llamarse `test_downgrade_hasta_las_variantes_elimina_solo_las_tablas_de_cotizacion`;
  - `test_las_claves_foraneas_de_las_lineas_tienen_sus_acciones` espera, por nombre de llave, `fk_quote_line_quote_business` CASCADE, `fk_quote_line_product_business` RESTRICT, `fk_quote_line_variant_business` RESTRICT y `fk_quote_line_business` RESTRICT.
  **Rojo esperado**: `AssertionError: falta la tabla business` o `OperationalError: table product has no column named business_id` en los `INSERT`. Es el único lugar donde se acepta un error de SQL como rojo, porque son pruebas existentes que solo cambian sus datos de entrada.
- [x] T007 [P] [US1] Crear el esqueleto `app/services/business.py` con `provisional_business_id() -> int` (docstring en español que diga que es el único lugar que conoce el negocio 1 y que PED-114 lo reemplaza; cuerpo `raise NotImplementedError`). En `tests/unit/test_business.py` (nuevo): `test_el_puente_devuelve_el_negocio_que_crea_la_migracion`, que migra SQLite en memoria hasta `head`, lee los `id` de `business` (`[1]`) y exige `provisional_business_id() == 1`. **Rojo esperado**: `NotImplementedError` (o `AssertionError: falta la tabla business` si la migración se comprueba primero; se elige comprobar la tabla **después** de llamar al puente para que el rojo sea `NotImplementedError`).
- [x] T008 [P] [US1] En `tests/unit/test_business.py`, la guarda de FR-015, `test_solo_el_puente_conoce_el_negocio_1`, con `ast` sobre `app/`. Las entradas **se derivan del código**: las funciones por negocio son las de `app/services/` y `app/repositories/` con parámetro `business_id`; toda función de `app/` que llame a una de ellas debe recibir `business_id` (lo propaga) o usar `provisional_business_id`/`BusinessIdDep`. Además: el negocio 1 no aparece como literal fuera de `app/services/business.py`, y `BusinessIdDep` se construye con el puente en `app/dependencies.py`. Si ninguna función recibe `business_id`, falla. Límites escritos en el docstring (llamadas indirectas, parámetro con otro nombre). **Rojo esperado**: `AssertionError: … 'app/dependencies.py: BusinessIdDep no se construye con el puente'` (la parte derivada no puede fallar todavía: el único esqueleto con `business_id`, `next_quote_number`, aún no tiene llamadas en `app/`).
- [x] T009 [P] [US1] En `tests/conftest.py` (ampliar): las fixtures `session` y `auth_app` insertan `Business(id=1, name="Negocio principal", last_quote_number=0)` después de `create_all`, y un ayudante `add_business(session, name, *, last_quote_number=0) -> int` crea negocios de prueba. Para no romper toda la suite con un `ImportError`, en este rojo se crea el esqueleto `app/models/business.py`: la clase `Business(SQLModel, table=True)` con sus tres columnas declaradas (`id`, `name`, `last_quote_number`), sin restricciones ni docstring definitivo, registrada en `app/models/__init__.py`. Es una declaración de datos, no lógica. Con ella, `create_all` crea una tabla `business` que la migración todavía no tiene, y la prueba existente `test_migraciones_coinciden_con_los_modelos` falla en el rojo con la diferencia `add_table business`, que es la razón esperada.
- [x] T010 [P] [US1] En `tests/unit/test_catalog_service.py`: `test_crear_producto_y_variante_los_registra_en_el_negocio_indicado`. Con un negocio 2 creado con `add_business`, `create_product(session, data, business_id=2)` y `add_variant(session, product.id, variant_data, business_id=2)` devuelven filas con `business_id == 2`. **Rojo esperado**: `TypeError: create_product() got an unexpected keyword argument 'business_id'`.
- [x] T011 [P] [US1] En `tests/unit/test_quote_service.py`: `test_la_cotizacion_queda_en_su_negocio_con_el_numero_siguiente_de_ese_negocio`. Negocio A (`last_quote_number=0`) y negocio B (`last_quote_number=40`), cada uno con un producto propio. Cotizar en A da `business_id == A`, todas las líneas con `business_id == A` y `number == 1`; luego cotizar en B da `number == 41`; otra vez en A da `number == 2`. **Rojo esperado**: `TypeError: create_product() got an unexpected keyword argument 'business_id'` (la prueba arma primero el catálogo de cada negocio; falla ahí, antes de `quote_message`).
- [x] T012 [US1] Actualizar las llamadas existentes a funciones que **escriben** (`create_product`, `add_variant`, `quote_message`, `seed_catalog`) para que pasen `business_id=1`, y las fixtures que crean el esquema para que usen `create_test_schema` (que agrega el negocio 1). Archivos tocados: `tests/conftest.py`, `tests/doubles.py` (`seed_reference_catalog` con `business_id`, `create_test_schema`, `add_business`, `take_quote_number`), `tests/unit/test_seed_catalog.py`, `tests/unit/test_catalog_service.py`, `tests/unit/test_quote_service.py`, `tests/integration/test_telegram_webhook.py`, `tests/integration/test_seed_on_startup.py` y `tests/integration/test_quote_pages.py` (`_save_quote` y `_line` con negocio y número vía `take_quote_number`). Las funciones de lectura **no** cambian en este ciclo (ruff `ARG`; plan.md). Ninguna aserción cambia. **Rojo esperado**: `TypeError … unexpected keyword argument 'business_id'`.
- [x] T013 [P] [US1] En `tests/unit/test_quote_service.py`, `test_take_quote_number_delega_en_la_funcion_de_produccion`: con `monkeypatch` sobre `app.repositories.quotes.next_quote_number` devolviendo un valor centinela, `take_quote_number(session)` devuelve ese centinela. **Sin rojo natural** (la delegación existe desde que se escribe el ayudante): pasa en el rojo y se verifica por mutación en T026.
- [x] T014 [US1] Ejecutar `uv run pytest` y comprobar que cada prueba nueva o ajustada falla por la razón de su tarea (T003–T012) y que **ninguna** prueba ajena a esta lista falla. Preparar para el autor: la lista de pruebas rojas con su razón, y la lista explícita de aserciones existentes que cambiaron (T006).
- [x] T015 [US1] **⛔ ALTO**: el autor revisa el rojo del ciclo 1. Con su aprobación, commit `test(PED-112): pruebas del esquema por negocio, la migración y las escrituras con negocio`.

### Implementación del ciclo 1 (verde)

- [x] T016 [US1] Completar el esqueleto `app/models/business.py` según data-model.md: `id: int | None` PK; `name: str = Field(max_length=100)` («texto ≤ 100», no nulo); `last_quote_number: int = 0` (no nulo) con `CheckConstraint("last_quote_number >= 0", name="ck_business_last_quote_number")`. Docstring: «Negocio que usa PedidoFácil; dueño de su catálogo y sus cotizaciones».
- [x] T017 [US1] En `app/models/catalog.py`, según data-model.md:
  - `Product`: `business_id: int = Field(foreign_key="business.id", ondelete="RESTRICT")` con la llave nombrada `fk_product_business`; `UniqueConstraint("id", "business_id", name="uq_product_id_business")`; el índice `ux_product_active_name` pasa a `("business_id", "name_key")`, único, `WHERE is_active` en SQLite y PostgreSQL.
  - `ProductVariant`: `business_id` con `fk_variant_business` (RESTRICT); `UniqueConstraint("id", "business_id", name="uq_variant_id_business")`; `product_id` deja de declarar `foreign_key=` y se agrega `ForeignKeyConstraint(["product_id", "business_id"], ["product.id", "product.business_id"], name="fk_variant_product_business", ondelete="RESTRICT")`. `ux_variant_active_kind_value` no cambia.
  - Si SQLAlchemy advierte de columnas superpuestas en `Product.variants`, resolverlo con `foreign_keys`/`overlaps` explícitos (plan.md, Riesgos).
- [x] T018 [US1] En `app/models/quote.py`, según data-model.md:
  - `Quote`: `business_id` con `fk_quote_business` (RESTRICT); `number: int` (no nulo); `UniqueConstraint("id", "business_id", name="uq_quote_id_business")` y `UniqueConstraint("business_id", "number", name="uq_quote_business_number")`.
  - `QuoteLine`: `business_id` con `fk_quote_line_business` (RESTRICT); `quote_id`, `product_id` y `variant_id` sin `foreign_key=`; las llaves `fk_quote_line_quote_business` `(quote_id, business_id)` → `quote (id, business_id)` CASCADE, `fk_quote_line_product_business` `(product_id, business_id)` → `product (id, business_id)` RESTRICT y `fk_quote_line_variant_business` `(variant_id, business_id)` → `product_variant (id, business_id)` RESTRICT. Conservar los `CHECK` existentes.
- [x] T019 [US1] Crear `migrations/versions/20261208_<rev>_aislar_datos_por_negocio.py` con `uv run alembic revision -m "aislar datos por negocio"` (sin `--autogenerate`: los pasos de datos se escriben a mano) y `down_revision = "614686bd97d9"`. `upgrade()` en los cinco pasos de plan.md, «Secuencia de la migración»:
  1. `create_table("business", …)` con `ck_business_last_quote_number`;
  2. `INSERT business (id, name, last_quote_number) VALUES (1, 'Negocio principal', 0)` y, **solo si** `op.get_bind().dialect.name == "postgresql"`, `SELECT setval(pg_get_serial_sequence('business', 'id'), 1)` (research R10);
  3. `business_id` nullable en las cuatro tablas y `number` nullable en `quote` (en SQLite con `batch_alter_table`);
  4. `UPDATE … SET business_id = 1` en las cuatro tablas; `UPDATE quote SET number = id`; `UPDATE business SET last_quote_number = COALESCE((SELECT max(id) FROM quote), 0) WHERE id = 1`;
  5. NOT NULL; llaves simples a `business`; restricciones únicas; quitar las llaves sin nombre de `product_variant.product_id`, `quote_line.quote_id`, `quote_line.product_id` y `quote_line.variant_id` (en SQLite, `batch_alter_table(…, naming_convention=…)`; en PostgreSQL, por su nombre real, confirmado en T027 o buscado por inspección; research R3); crear las cuatro llaves compuestas; recrear `ux_product_active_name` con `(business_id, name_key)`.
  `downgrade()`: primero `count = SELECT count(*) FROM business`; si `count > 1`, `raise RuntimeError(f"No se puede revertir PED-112: hay {count} negocios. Revertir quitaría la columna business_id y mezclaría los datos de todos en uno solo. Deja un único negocio antes de revertir.")` antes de cualquier cambio; si no, deshacer los pasos en orden inverso y restaurar las llaves simples con sus acciones (`RESTRICT`, `CASCADE`) y el índice de nombre anterior. Docstrings y comentarios en español.
- [x] T020 [US1] En `app/services/business.py`, implementar `provisional_business_id()` (devuelve 1). En `app/dependencies.py`, `BusinessIdDep = Annotated[int, Depends(provisional_business_id)]` con un comentario que remita a DA-1 y PED-114.
- [x] T021 [US1] En `app/repositories/quotes.py`, `next_quote_number(session, *, business_id) -> int`: **una sola** sentencia `update(Business).where(Business.id == business_id).values(last_quote_number=Business.last_quote_number + 1).returning(Business.last_quote_number)`, **sin** `commit` (research R4). Docstring: nunca leer y después escribir; confirma `save_quote` en la misma transacción.
- [x] T022 [US1] En `app/services/catalog.py`, según el contrato: `create_product(session, data, *, business_id)` asigna `business_id`; `add_variant(session, product_id, data, *, business_id)` crea la variante con `business_id`. Las funciones de lectura no cambian de firma (ciclo 2).
- [x] T023 [US1] En `app/services/quotes.py`: `quote_message(session, message, *, business_id, extractor, timeout_seconds, today, now)` asigna `business_id` a la cotización y a cada línea, y `number = next_quote_number(session, business_id=business_id)` justo antes de `save_quote`, en la misma transacción. `add_line` y `update_line` ponen en la línea nueva el `business_id` de su cotización. La IA sigue sin ver ni calcular precios.
- [x] T024 [US1] En `app/services/seed_catalog.py`, `seed_catalog(session, catalog=DEMO_CATALOG, *, business_id)` pasa el negocio a `create_product` y `add_variant`; `run_seed(engine)` lo obtiene de `provisional_business_id()`. En `app/routers/catalog.py` y `app/routers/quotes.py`, las rutas que crean (producto, variante, cotización) reciben `BusinessIdDep` y lo pasan; en `app/routers/telegram.py`, `_quote` pasa `provisional_business_id()` a `quote_message`.
- [x] T025 [US1] Ejecutar `uv run pytest`, `uv run ruff check .`, `uv run ruff format .` y `uv run mypy`; retirar los `# type: ignore` del rojo. Con todo en verde, commit `feat(PED-112): negocio, business_id con llaves compuestas, numeración por negocio y migración por pasos`.
- [x] T026 [US1] **Verificación por mutación de las pruebas sin rojo natural del ciclo 1** (plan.md, «Pruebas sin rojo natural»), después del commit verde de T025:
  1. **Delegación**: reemplazar en `tests/doubles.py` el cuerpo de `take_quote_number` por su propia copia de la instrucción `UPDATE business … RETURNING last_quote_number`; ejecutar `test_take_quote_number_delega_en_la_funcion_de_produccion` y anotar el fallo exacto;
  2. **Guarda derivada**: agregar en `app/routers/catalog.py` una función que llame a `catalog.create_product(…, business_id=7)` sin recibir `business_id` ni usar el puente; ejecutar `test_solo_el_puente_conoce_el_negocio_1` y anotar el fallo exacto (debe nombrar el archivo, la línea y la función);
  3. tras cada mutación, `git restore` del archivo mutado y `git diff --stat` limpio; al final, la suite completa en verde;
  4. escribir la evidencia en el docstring de cada prueba: «Verificada por mutación el <fecha>: <mutación> → <fallo exacto>», y commit `test(PED-112): evidencia de mutación de la delegación y de la guarda`.

### Verificación contra una copia de producción (FR-009), antes del ciclo 2

Sigue [quickstart.md](quickstart.md), sección 3. Ningún paso toca la base de producción. La cadena
de conexión de la rama solo se escribe en la línea de comandos, nunca en `.env` ni en un archivo.

- [x] T027 [US1] **🔑 PERMISO**: pedir al autor crear la rama de Neon `ped-112-verificacion` desde la rama de producción. Con el permiso, crearla, obtener su cadena y tomar la foto de antes (quickstart 3.2): conteos, `max(quote.id)`, huella `md5` por tabla y los nombres reales de las llaves foráneas de `product_variant` y `quote_line`. Si los nombres no coinciden con lo que supone T019, corregir la migración y repetir T025 antes de seguir.
- [x] T028 [US1] Contra la rama, quickstart 3.3 a 3.6: aplicar la migración; comprobar la foto de después (conteos y huellas idénticos, 0 filas fuera del negocio 1, `number = id`, `last_quote_number = max(id)`, un insert sin negocio falla, el segundo negocio recibe el `id` 2, una variante cruzada falla); los cuatro casos «entre negocios» de `test_la_base_rechaza_referencias_entre_negocios` fallan y el error de PostgreSQL nombra la llave compuesta (`fk_variant_product_business`, `fk_quote_line_quote_business`, `fk_quote_line_product_business` y `fk_quote_line_variant_business`), cosa que en SQLite no se puede ver; reversión con 2 negocios (falla con el mensaje y no cambia nada) y con 1 (revierte, huellas iguales); fallo a mitad con el índice que ocupa `uq_quote_business_number` (todo se deshace, `alembic current` sigue en `614686bd97d9`); volver a aplicar.
- [x] T029 [US1] Anotar los resultados de T027–T028 (conteos, huellas antes y después, mensajes de error) en `specs/006-aislamiento-entre-negocios/quickstart.md`, en una sección «Evidencia (fecha)», para copiarlos al PR. **🔑 PERMISO**: pedir al autor borrar la rama de Neon y borrarla con su permiso.
- [x] T030 [US1] **⛔ ALTO**: mostrar al autor el resultado de la verificación. Si hubo cambios en la migración, ya están en un commit `fix(PED-112): …` con la suite en verde.

### Refactor del ciclo 1

- [x] T031 [US1] Refactor solo si hace falta (por ejemplo, un ayudante de la migración repetido entre tablas), con todo en verde; commit `refactor(PED-112): …`. Si no hace falta, se anota «sin refactor» en el resumen del ciclo. **Sin refactor** (2026-12-18): la revisión del verde no encontró duplicación que lo pida; la migración no se tocó tras la verificación contra la copia de producción.

**Punto de control**: la historia 1 está completa y es entregable por sí sola: con un negocio,
la app funciona igual y los datos de Neon migran sin pérdida.

---

## Fase 3: Historia 2, ciclo 2: lecturas aisladas por negocio y concurrencia de la numeración (P1)

**Objetivo**: toda lectura recibe el negocio y se limita a él; un dato ajeno responde como uno
inexistente; las cotizaciones se buscan por número dentro del negocio; dos asignaciones de número
simultáneas no se repiten (FR-005, FR-011 a FR-014).

**Prueba independiente**: con los negocios A y B, cada operación de catálogo y de cotización
hecha en nombre de A nunca devuelve, usa ni modifica datos de B.

### Pruebas del ciclo 2 (rojo) ⚠️

- [x] T032 [P] [US2] En `tests/conftest.py` (ampliar), la fixture `two_businesses(session)`: negocios A y B creados con `add_business`; B creado **antes** que A y con más filas, para que los `id` de A no empiecen en 1; cada uno con un producto «Torta de chocolate» con precios distintos (A 45000, B 52000), una variante, un producto propio («Café» en A, «Pandebono» en B) y cotizaciones creadas con `quote_message`, de modo que la n.º 1 de A tenga un `id` distinto de 1. Devuelve un objeto con los `id`, números y precios de cada negocio.
- [x] T033 [P] [US2] En `tests/unit/test_catalog_service.py`, con `two_businesses`, las pruebas 1 a 5 del ciclo 2 de plan.md: `list_products` (activos y con inactivos), `get_product` ajeno → `ProductNotFoundError`, `add_variant` sobre producto ajeno → `ProductNotFoundError`, el mismo nombre activo en A y B se crea sin error, y `list_quotable_items` de A sin ítems ni precios de B. **Rojo esperado**: `TypeError` en 1, 2 y 5; `Failed: DID NOT RAISE` en 3. La 4 **pasa en el rojo**: el verde del ciclo 1 (7a472e0) ya verifica la unicidad del nombre dentro del negocio; queda como regresión del servicio, sin `two_businesses` (que ya crea el mismo nombre en los dos negocios), y se verifica por mutación quitando el filtro por negocio de `find_active_product_by_key` (`DuplicateProductError: galleta`).
- [x] T034 [P] [US2] En `tests/unit/test_quote_service.py`, con `two_businesses`, las pruebas 6 a 10: `quote_message` desde A usa el precio de A (45000, nunca 52000); `list_quotes` de A solo trae las de A, de la más reciente a la más antigua; `get_quote(n, business_id=A)` devuelve la n.º n de A y una n.º que solo existe en B lanza `QuoteNotFoundError`; `add_line`, `update_line`, `remove_line` y `update_delivery` sobre una cotización de B desde A → `QuoteNotFoundError`; `add_line`/`update_line` de A con el ítem de B → `ItemNotQuotableError`. **Rojo esperado**: `AssertionError` en 6 (precio de B); `TypeError` en las demás.
- [x] T035 [P] [US2] En `tests/unit/test_seed_catalog.py`, prueba 11: con un negocio B que ya tiene «Pan francés», sembrar en A crea «Pan francés» en A (el resumen cuenta ese producto como creado y A termina con el catálogo completo). **Rojo esperado**: `AssertionError`: la siembra lo omite porque lo encuentra en B.
- [x] T036 [P] [US2] En `tests/integration/test_quote_numbering_postgres.py` (nuevo), la prueba 12 (research R13), `test_dos_asignaciones_simultaneas_en_el_mismo_negocio_dan_numeros_distintos`:
  - `pytestmark = pytest.mark.skipif(not os.environ.get("TEST_POSTGRES_URL"), reason="falta TEST_POSTGRES_URL: la carrera solo se observa en PostgreSQL")`; sin marcadores registrados ni cambios en `pyproject.toml`;
  - fixture: motor con `build_engine(TEST_POSTGRES_URL)`, `alembic upgrade head` sobre esa conexión, y limpieza al final (`downgrade base`); un negocio A creado para la prueba;
  - pasos deterministas: la sesión 1 llama `next_quote_number(s1, business_id=A)` y **no** confirma; un `threading.Thread` con la sesión 2 llama `next_quote_number(s2, business_id=A)` y confirma; el hilo principal espera, con un límite de 10 s y consultas a `pg_stat_activity` (`wait_event_type = 'Lock'`), a que el hilo 2 termine **o** quede esperando un bloqueo; entonces confirma la sesión 1 y espera al hilo;
  - aserción: `assert n2 == n1 + 1, f"números repetidos: {n1} y {n2}"` (con la instrucción atómica, `n1 = 1` y `n2 = 2`).
  Sin `sleep` fijo y sin `INSERT` de cotizaciones, para que la restricción única no intervenga.
  - docstring en español con el motivo (el webhook del bot procesa en `BackgroundTasks`; dos cotizaciones concurrentes son el caso normal) y un párrafo **«Sensibilidad verificada por mutación»** que se completa en T039 con la fecha real, la mutación y el fallo obtenido.
- [x] T037 [P] [US2] En `tests/unit/test_quote_service.py`, `test_si_guardar_la_cotizacion_falla_el_contador_del_negocio_no_avanza`: un negocio con `last_quote_number = 5`; provocar que `quote_message` falle **después** de asignar el número (por ejemplo, `monkeypatch` de `quotes_repository.save_quote` que hace `session.flush()` de una cotización que rompe un `CHECK` y deja propagar el `IntegrityError`, o un doble que lanza tras asignar); después de `session.rollback()`, `last_quote_number` sigue en 5, y la siguiente cotización real recibe el 6. Docstring con el motivo: T036 prueba que la función de asignación es atómica, no que el servicio la llame dentro de la transacción que guarda la cotización; esta prueba cubre lo segundo, y sin concurrencia. T036 se queda: la atomicidad sigue haciendo falta. **Sin rojo natural** (el ciclo 1 ya asigna el número en la misma transacción): se verifica por mutación en T040.
- [x] T038 [US2] Levantar el PostgreSQL local (quickstart 1.1: `docker run --rm -d --name pedidofacil-pg-test -e POSTGRES_PASSWORD=prueba -p 127.0.0.1:55432:5432 postgres:18`), con la misma versión mayor que el proyecto de Neon y el puerto solo en localhost; `TEST_POSTGRES_URL` va solo como variable de entorno del comando. Ejecutar T036 contra el código actual: **pasa**, porque el ciclo 1 ya trae la instrucción atómica. Dejar constancia.
- [x] T039 [US2] **Demostración del rojo de T036, solo en el árbol de trabajo**:
  1. reemplazar temporalmente el cuerpo de `next_quote_number` en `app/repositories/quotes.py` por «leer y después escribir» (`SELECT last_quote_number`, luego `UPDATE … SET last_quote_number = <leído> + 1`);
  2. ejecutar T036 contra el PostgreSQL local y capturar el fallo esperado, `AssertionError: números repetidos: 1 y 1`;
  3. descartar la mutación con `git restore app/repositories/quotes.py` y comprobar con `git diff --stat -- app/` que no queda ningún cambio en `app/`;
  4. ejecutar **la suite completa** (`uv run pytest`, y T036 con `TEST_POSTGRES_URL`) para confirmar que el árbol quedó limpio: T036 pasa y todo lo demás está como antes de la mutación;
  5. escribir en el docstring de T036 la evidencia: «Sensibilidad verificada por mutación el <fecha real, p. ej. 2026-12-08>: con lectura seguida de escritura en `next_quote_number`, la prueba falla con `AssertionError: números repetidos: 1 y 1`».
  **La mutación nunca entra en un commit** (plan.md, «Por qué su rojo no está en ningún commit»).
- [x] T040 [US2] **Mutación de T037, solo en el árbol de trabajo**: hacer que `next_quote_number` confirme por su cuenta (`session.commit()` tras el `UPDATE`); ejecutar T037 y capturar el fallo exacto (el contador avanzado); `git restore`, `git diff --stat -- app/` limpio, suite completa en verde, y la evidencia en el docstring de T037 con la fecha y el fallo. La mutación nunca entra en un commit.
- [x] T041 [US2] Ejecutar `uv run pytest` (sin `TEST_POSTGRES_URL`: T036 aparece omitida con su razón) y comprobar que T033–T035 fallan por las razones indicadas y que ninguna otra prueba falla.
- [x] T042 [US2] **⛔ ALTO**: el autor revisa el rojo del ciclo 2, con la salida de T038 y T039. Con su aprobación, commit `test(PED-112): pruebas de lecturas aisladas por negocio y de concurrencia de la numeración`.

### Implementación del ciclo 2 (verde)

- [x] T043 [US2] En `app/repositories/catalog.py`: `business_id` por nombre en `get_product` (con `select … where id, business_id`, sin `session.get`), `list_products`, `find_active_product_by_key`, `find_active_variant` y `list_active_products_with_variants`, filtrando en cada `where`.
- [x] T044 [US2] En `app/repositories/quotes.py`: `get_quote_by_number(session, quote_number, *, business_id)` (reemplaza a `get_quote` por `id`) y `list_quotes(session, *, business_id)`, filtrando por negocio; mismo orden que hoy (`created_at` desc, `id` desc).
- [x] T045 [US2] En `app/services/catalog.py`, las firmas de lectura del contrato (`list_products`, `get_product`, `list_quotable_items`) y el uso de `business_id` en `add_variant` (busca el producto dentro del negocio) y en `_ensure_unique_name`. En `app/services/quotes.py`, las firmas del contrato (`list_quotes`, `get_quote`, `add_line`, `update_line`, `remove_line`, `update_delivery`) con búsqueda por número; `quote_message` y `_quotable` leen los ítems cotizables **del negocio**. En `app/services/seed_catalog.py`, `seed_catalog` lista los productos del negocio.
- [x] T046 [US2] Actualizar las llamadas de `app/routers/catalog.py`, `app/routers/quotes.py` (parámetro de ruta `quote_number` en lugar de `quote_id`, `url_path_for("quote_detail", quote_number=…)`), `app/routers/telegram.py` (`/catalogo` y la respuesta usan `provisional_business_id()`) y de las pruebas existentes que llaman a las funciones de lectura (`business_id=1`; ninguna aserción cambia).
- [x] T047 [US2] Ejecutar `uv run pytest`, `ruff check`, `ruff format`, `mypy` y T036 contra el PostgreSQL local; retirar los `# type: ignore` del rojo. Con todo en verde, commit `feat(PED-112): lecturas y búsquedas por negocio, cotizaciones por número`.
- [x] T048 [US2] Después del commit verde (para que `git restore` vuelva al verde ya confirmado), para las pruebas del grupo B de plan.md (rojo por el parámetro que falta: 1, 2, 5, 7, 8, 9 y 10), comprobar que fallan **por aislamiento** si se quita el filtro por negocio de la consulta que ejercen: quitar el `where business_id` de cada repositorio implicado, uno por vez y solo en el árbol de trabajo, ejecutar esas pruebas, anotar el fallo y restaurar con `git restore` (el árbol vuelve al commit verde). Al final, `git diff --stat -- app/` limpio y la suite completa en verde. Anotar los resultados en el resumen del verde para el ⛔ y el PR.
- [x] T049 [US2] Refactor si hace falta, con todo en verde; commit `refactor(PED-112): …`. Detener el contenedor (`docker stop pedidofacil-pg-test`) si no se va a usar en el ciclo 3. **Sin refactor** (2026-12-22): la revisión del verde no encontró duplicación que lo pida; el contenedor se detuvo.

**Punto de control**: con dos negocios, ninguna operación de servicio cruza datos, y la
numeración no se repite bajo concurrencia.

---

## Fase 4: Historia 2, ciclo 3: web y bot con el número por negocio (P1)

**Objetivo**: el dueño y el cliente ven el número por negocio; un número o producto ajeno da 404
(FR-005, FR-013; escenarios 8 y 9 de la historia 2).

**Prueba independiente**: con el negocio 1 (el del puente) y un negocio 2 que ocupa los primeros
`id`, la web y el aviso del bot muestran y enlazan el número del negocio 1, nunca su `id`.

### Pruebas del ciclo 3 (rojo) ⚠️

- [x] T050 [P] [US2] En `tests/integration/test_quote_pages.py`, con un negocio 2 que tiene dos cotizaciones creadas antes, para que la n.º 1 del negocio 1 tenga `id` 3: la lista muestra «Cotización n.º 1» y enlaza `/cotizaciones/1`; el detalle de `/cotizaciones/1` muestra «Cotización n.º 1» en el título y el `<h1>`, y sus formularios apuntan a `/cotizaciones/1/lineas…` y `/cotizaciones/1/entrega`; `/cotizaciones/<número que solo existe en el negocio 2>` responde 404. **Rojo esperado**: `AssertionError`: aparece `3` (la plantilla usa `quote.id`). La prueba del 404 probablemente ya pase tras el ciclo 2; se declara como regresión en su docstring y se avisa en el ⛔ ALTO. **Ampliación** (inventario del 2026-12-22): las redirecciones después de cotizar y de cada formulario del detalle (agregar, editar y eliminar línea, entrega) llevan a `/cotizaciones/1` y no a `/cotizaciones/3`; ya pasan por el ciclo 2 (23cf9c7, `_to_detail` con `quote_number`) y quedan como regresión, verificada por mutación en el verde.
- [x] T051 [P] [US2] En `tests/integration/test_catalog_pages.py`: `/productos/<id de un producto del negocio 2>` responde 404 (la ruta del catálogo es `/productos`) y el formulario de variante sobre él también. **Rojo esperado**: probablemente pasa ya (regresión); se avisa en el ⛔ ALTO.
- [x] T052 [P] [US2] En `tests/unit/test_telegram_replies.py` y `tests/integration/test_telegram_webhook.py`: el aviso al dueño dice «Cotización n.º 1 por Telegram» y enlaza `<base>/cotizaciones/1` para una cotización con `number = 1` e `id = 3`. **Rojo esperado**: `AssertionError`: `owner_notice` usa `quote.id`.
- [x] T053 [US2] Ejecutar `uv run pytest` y comprobar las razones; listar cuáles pruebas de regresión pasan ya.
- [x] T054 [US2] **⛔ ALTO**: el autor revisa el rojo del ciclo 3. Con su aprobación, commit `test(PED-112): la web y el bot muestran el número por negocio`.

### Implementación del ciclo 3 (verde)

- [x] T055 [US2] En `app/templates/quotes/list.html` y `app/templates/quotes/detail.html`, `quote.number` en lugar de `quote.id` en textos, enlaces y `action` de formularios. En `app/services/telegram_replies.py`, `owner_notice` usa `quote.number` en el texto y el enlace. Los registros (`logger`) siguen con el `id` interno (research R5).
- [x] T056 [US2] Ejecutar `uv run pytest`, `ruff check`, `ruff format` y `mypy`; con todo en verde, commit `feat(PED-112): número de cotización por negocio en la web y el bot`.
- [x] T057 [US2] Refactor si hace falta; commit `refactor(PED-112): …`. **Sin refactor** (2026-12-22): la revisión del verde no encontró duplicación que lo pida.

**Punto de control**: historias 1 y 2 completas.

---

## Fase 5: Pulido y transversales

- [x] T058 Revisar `docs/despliegue.md` y agregar una nota de despliegue de PED-112: desplegar sin tráfico; crear antes una rama de respaldo de producción en Neon; el `downgrade` solo funciona con un negocio. Cada afirmación sobre Render lleva su fuente y fecha (https://render.com/docs/deploys y https://render.com/docs/free, consultados el 2026-12-08). Commit `docs(PED-112): …`. Las dos páginas se volvieron a consultar el 2026-12-22 y dicen lo mismo; la nota de `docs/despliegue.md` lleva esa fecha.
- [x] T059 Comprobar la cobertura (≥ 80 % con ramas) y que la suite completa pasa con un solo negocio sin cambios de comportamiento (SC-003). Ejecutar una vez más T036 contra el PostgreSQL local y anotar el resultado para el PR. Resultado (2026-12-22): 948 pasan, 1 omitida, 99,68 %; T036 pasa contra PostgreSQL 18.7.
- [x] T060 Si la migración cambió después de T028, repetir T027–T029 (con 🔑 PERMISO). Preparar el resumen para el PR: evidencia de Neon (T029), salida de T039 y lista de commits. **No** hacer push ni abrir el PR sin que el autor lo pida. La migración no cambió después de T028 (`git diff 3294760..HEAD -- migrations/` vacío): no hace falta repetir la verificación en Neon.

---

## Dependencias y orden de ejecución

- **Fase 1 → Fase 2 → Fase 3 → Fase 4 → Fase 5**, en ese orden. Cada ciclo depende del verde del
  anterior: el ciclo 2 necesita el esquema y el contador del ciclo 1; el ciclo 3 necesita la
  búsqueda por número del ciclo 2.
- **Dentro de cada ciclo**: rojo (pruebas) → ⛔ ALTO → verde → refactor. Ningún código de
  producción antes de la aprobación, salvo los esqueletos de T007 y T009, que forman parte del
  rojo.
- **La verificación en Neon (T027–T030)** va después del verde del ciclo 1 y antes del ciclo 2,
  para corregir la migración temprano si los datos reales la contradicen.
- **T039 depende de T038** (el contenedor) y de T021 (la versión atómica que se reemplaza
  temporalmente).
- **Historia 1 → historia 2**: la historia 2 no es independiente de la 1 (no hay negocio sin
  esquema), pero la historia 1 sí se entrega sola.

## Oportunidades de paralelismo

En un proyecto de una sola persona, «paralelo» significa que el orden entre esas tareas no
importa:

- **Ciclo 1, rojo**: T007, T008, T009, T010 y T011 tocan archivos distintos. T002–T006 van en
  orden en `tests/integration/test_migrations.py`.
- **Ciclo 2, rojo**: T032, T033, T034, T035 y T036.
- **Ciclo 3, rojo**: T050, T051 y T052.

```text
Ejemplo (ciclo 1, rojo):
  T007 tests/unit/test_business.py (puente)       ┐
  T010 tests/unit/test_catalog_service.py         ├─ en cualquier orden
  T011 tests/unit/test_quote_service.py           ┘
  T002 → T003 → T004 → T005 → T006 tests/integration/test_migrations.py (en orden)
```

## Estrategia de implementación

- **MVP = historia 1 (fase 2)**: esquema, migración verificada en Neon y escrituras con negocio.
  Con un solo negocio, la app ya funciona igual sobre el esquema nuevo, y es el estado sobre el
  que PED-113 y PED-114 construyen.
- **Incremento 2 (fase 3)**: aislamiento de lecturas y concurrencia de la numeración.
- **Incremento 3 (fase 4)**: presentación del número por negocio.
- Cada incremento termina en verde y con commits propios; ningún push ni PR sin pedirlo.
