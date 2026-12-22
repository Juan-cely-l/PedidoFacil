# Plan de implementación: PED-112 · HU-23 Aislamiento entre negocios (primera subtarea)

**Rama**: `feature/PED-112-business-id` | **Fecha**: 2026-12-08 | **Spec**: [spec.md](spec.md)

**Entrada**: especificación de `specs/006-aislamiento-entre-negocios/spec.md`, **acotada a
PED-112** (historias 1 y 2; FR-001 a FR-015; RD-1 a RD-3). Las historias 3 y 4 (PED-114 y
PED-113) no se planean aquí.

## Resumen

PedidoFácil gana la entidad **Negocio**, y productos, variantes, cotizaciones y líneas pasan a
pertenecer a uno. Todo lo que existe hoy queda en el negocio 1. La entrega se apoya en cuatro
decisiones:

- **La base impone la pertenencia cruzada** con llaves foráneas compuestas `(id, business_id)`:
  una variante no puede colgar de un producto de otro negocio, ni una línea apuntar a una
  cotización o a un ítem ajeno, aunque el código no lo verifique (FR-003, research R1).
- **El número de cotización es por negocio**: columna `number` con un contador en la fila del
  negocio que se incrementa con **una sola instrucción atómica** (`UPDATE … RETURNING`) dentro de
  la transacción que inserta la cotización, nunca leyendo y después escribiendo; una restricción
  única `(business_id, number)` hace fallar cualquier otro camino. El `id` global sigue siendo la
  llave primaria. Las cotizaciones existentes conservan `number = id`, así que los enlaces ya
  enviados siguen valiendo (FR-005, research R4 y R13).
- **El negocio de cada petición sale de un único punto**, `provisional_business_id()`, que la
  web, el bot y la siembra usan sin repetir el literal. PED-114 lo reemplaza al resolver DA-1
  (FR-015, research R7).
- **La migración es segura sobre datos reales**: va por pasos (crear, insertar, columna
  opcional, rellenar, obligatoria + llaves), corre en una sola transacción, se verifica contra
  una copia de producción en una rama de Neon antes de integrar, y su reversión se niega si hay
  más de un negocio (FR-006 a FR-010, RD-1).

Servicios y repositorios reciben `business_id` **por nombre** en cada operación y filtran con él.
Con un solo negocio, nada cambia para el dueño ni para el cliente del bot.

## Contexto técnico

**Lenguaje/versión**: Python 3.12 (uv)

**Dependencias principales**: FastAPI, SQLModel 2 / SQLAlchemy 2.1.8, Alembic 1.20.1, Jinja2 +
HTMX, httpx2 (bot), Pydantic AI. **Ninguna nueva** (RD-3).

**Almacenamiento**: PostgreSQL (Neon) en producción; SQLite en local y en pruebas (SQLite
3.54.1 en el entorno local, con `RETURNING` disponible, research R4).

**Pruebas**: pytest. Unitarias en `tests/unit` (servicios), integración en `tests/integration`
(rutas con `TestClient`, migraciones con Alembic sobre SQLite en memoria). Las pruebas de rechazo
por llave foránea activan `PRAGMA foreign_keys` en su conexión (research R2). **Una sola
excepción**: la prueba de concurrencia de la numeración corre contra un PostgreSQL local en
Docker y se omite sin `TEST_POSTGRES_URL`, porque en SQLite la carrera no se puede observar
(research R13). La CI la omite hasta PED-113. Línea base al crear la rama: **877 pruebas en
verde**.

**Plataforma**: Render (servicio web) + Neon. El Start Command aplica `alembic upgrade head`
antes de arrancar (`docs/despliegue.md`).

**Tipo de proyecto**: aplicación web monolítica en capas (routers → services → repositories).

**Rendimiento**: sin metas nuevas; un `UPDATE … RETURNING` adicional por cotización.

**Restricciones**: la migración funciona sobre la base de Neon con datos y no deja estados
intermedios; ningún secreto ni cadena de conexión en archivos; no se tocan `.env`, `.github/`,
`.pre-commit-config.yaml`, la configuración de herramientas de `pyproject.toml` ni la
constitución.

**Escala/alcance**: 4 tablas con `business_id`, 1 tabla nueva, 1 migración, ~12 funciones de
servicio con firma nueva, 2 routers, el bot y la siembra.

No queda ningún «NEEDS CLARIFICATION»: las incógnitas técnicas se resolvieron en
[research.md](research.md) (R1 a R13).

## Verificación de la constitución (2.1.0)

| Principio | Estado en PED-112 |
|---|---|
| **I. TDD obligatorio** | Cumple. Tres ciclos rojo → verde → refactor, con parada para revisión después de cada rojo (ver «Orden de las pruebas»). Commits `test(PED-112)`, `feat(PED-112)`, `refactor(PED-112)` |
| **II. Pruebas deterministas** | Cumple. Todo en SQLite en memoria salvo la prueba de concurrencia de la numeración, que corre contra un PostgreSQL **local** (sin red externa, sin `sleep`, determinista por espera de bloqueo; research R13). La 2.1.0 lo permite expresamente: «el bloqueo de filas concurrente» es un comportamiento que SQLite no implementa. La enmienda se hizo en esta rama, en un commit propio, como prerrequisito de esta prueba. IA con `FunctionModel`/`TestModel`; bot con `MockTransport`. La verificación en Neon (FR-009) es manual, fuera de la suite y contra una rama desechable, nunca producción |
| **III. Calidad como puerta** | Cumple. `pytest`, `ruff check`, `ruff format`, `mypy` antes de cada commit verde y refactor; cobertura ≥ 80 % con ramas |
| **IV. Stack fijo, YAGNI** | Cumple. Sin dependencias; `Business` solo con lo que esta rama usa (`id`, `name`, `last_quote_number`) |
| **V. La IA asiste, el humano decide** | Cumple sin cambios: la IA no ve ni calcula precios; los ítems cotizables y sus precios salen del catálogo **del negocio** |
| **VI. Seguridad y privacidad** | Cumple. Un dato ajeno responde igual que uno inexistente (FR-013). La cadena de la rama de Neon solo en la línea de comandos. `OWNER_EMAILS` sigue vigente mientras haya un negocio |
| **VII. Trazabilidad** | Cumple. Rama y commits con `PED-112`; evidencia de la verificación en Neon en el PR |
| **VIII. Aislamiento entre negocios** | **Parcial, a propósito**. PED-112 cumple «`business_id` en toda tabla con datos de negocio» y lleva a la base la pertenencia cruzada; **la imposición con Row-Level Security es PED-114**. Ver «Seguimiento de complejidad» |

**Puerta**: aprobada con la justificación de VIII. Se revisó de nuevo tras el diseño (fase 1): las
llaves compuestas y la numeración no agregan desviaciones.

## Estructura del proyecto

### Documentación (esta funcionalidad)

```text
specs/006-aislamiento-entre-negocios/
├── spec.md                              # historia completa (HU-23)
├── plan.md                              # este archivo (PED-112)
├── research.md                          # R1–R12
├── data-model.md                        # tablas, restricciones y datos migrados
├── quickstart.md                        # validación, incluida la copia de producción (FR-009)
├── contracts/business-scoped-services.md
├── checklists/requirements.md
└── tasks.md                             # lo crea /speckit.tasks (todavía no)
```

### Código fuente

```text
app/
├── models/
│   ├── __init__.py              # + registra Business
│   ├── business.py              # NUEVO: Business
│   ├── catalog.py               # + business_id, llaves compuestas, índice de nombre por negocio
│   └── quote.py                 # + business_id, number, llaves compuestas
├── repositories/
│   ├── catalog.py               # filtra por negocio; sin session.get
│   └── quotes.py                # + get_quote_by_number, next_quote_number
├── services/
│   ├── business.py              # NUEVO: provisional_business_id() (único lugar del negocio 1)
│   ├── catalog.py               # business_id por nombre en cada función
│   ├── quotes.py                # business_id por nombre; búsqueda por número
│   ├── seed_catalog.py          # business_id; run_seed usa el puente
│   └── telegram_replies.py      # número por negocio en el aviso y el enlace
├── routers/
│   ├── catalog.py               # BusinessIdDep
│   ├── quotes.py                # BusinessIdDep; /cotizaciones/{quote_number}
│   └── telegram.py              # el puente al atender cada mensaje
├── dependencies.py              # + BusinessIdDep
└── templates/quotes/            # «n.º {{ quote.number }}» y enlaces por número

migrations/versions/
└── 20261208_<rev>_aislar_datos_por_negocio.py   # NUEVO

tests/
├── conftest.py                  # las fixtures crean el negocio 1 (y un helper para el 2)
├── unit/
│   ├── test_business.py         # NUEVO: puente y guarda del literal
│   ├── test_catalog_service.py  # + aislamiento
│   ├── test_quote_service.py    # + aislamiento y numeración
│   └── test_seed_catalog.py     # + «ya existe» dentro del negocio
└── integration/
    ├── test_migrations.py       # + migración sobre datos, restricciones, reversión
    ├── test_quote_pages.py      # + número por negocio, 404 de ajenos
    ├── test_catalog_pages.py    # + 404 de producto ajeno
    └── test_telegram_webhook.py # + aviso con número por negocio
```

**Decisión de estructura**: la misma de siempre. `Business` va en su propio módulo porque no es
ni catálogo ni cotización, y el puente va en `services/` porque lo usan entradas que no son web
(bot, siembra).

## Secuencia de la migración

Una sola revisión de Alembic, `down_revision = "614686bd97d9"`. Todo corre dentro de la
transacción que abre `migrations/env.py` (research R9).

| Paso | Qué hace | Por qué en este orden |
|---|---|---|
| **1. Crear `business`** | `id` PK, `name` NOT NULL, `last_quote_number` NOT NULL con `CHECK >= 0` | Lo que sigue lo referencia |
| **2. Insertar el negocio actual** | `INSERT business (id = 1, name = 'Negocio principal' — provisional, last_quote_number = 0)`; en PostgreSQL, `setval` de la secuencia de `id` a 1 (research R10) | Tiene que existir antes de que alguna fila lo refiera |
| **3. Columnas opcionales** | `business_id` NULL en `product`, `product_variant`, `quote`, `quote_line`; `number` NULL en `quote` | Agregar una columna NOT NULL sin valor falla sobre tablas con filas: es lo que «de un tirón» rompe contra Neon |
| **4. Rellenar** | `UPDATE <tabla> SET business_id = 1` en las cuatro; `UPDATE quote SET number = id`; `UPDATE business SET last_quote_number = COALESCE((SELECT max(id) FROM quote), 0) WHERE id = 1` | Deja todo con valor antes de exigirlo |
| **5. Exigir y enlazar** | `business_id` y `number` NOT NULL; llaves simples a `business`; restricciones únicas `(id, business_id)` y `(business_id, number)`; se quitan las llaves simples sin nombre de hoy (research R3) y se crean las compuestas; `ux_product_active_name` pasa a `(business_id, name_key)` | Recién aquí cada restricción se verifica contra datos ya completos |

En SQLite (pruebas y base local) los pasos 3 y 5 usan `batch_alter_table`, que recrea la tabla;
en PostgreSQL son `ALTER TABLE` directos.

### Qué pasa si falla a mitad

- **En PostgreSQL (Neon)**: el DDL es transaccional y Alembic ejecuta toda la migración en una
  transacción. Un fallo en cualquier paso deshace **todo**: no queda tabla `business`, ni
  columnas nuevas, ni filas rellenadas, y `alembic_version` sigue en `614686bd97d9`.
- **En Render**: el Start Command es `alembic upgrade head && fastapi run …`, así que el `&&`
  impide arrancar la versión nueva. **Hecho verificado**: si un comando del despliegue falla, el
  despliegue entero falla, los comandos siguientes no corren y el servicio sigue con el último
  despliegue exitoso (https://render.com/docs/deploys, consultado el 2026-12-08). Matiz del plan
  gratuito: el servicio puede estar apagado tras 15 minutos sin tráfico y Render puede
  reiniciarlo en cualquier momento (https://render.com/docs/free, consultado el 2026-12-08); al
  volver, arranca el último despliegue exitoso. No cambia la conclusión: **nunca queda corriendo
  una versión rota**, y el esquema sigue intacto porque la transacción se deshizo. Se corrige y se
  vuelve a desplegar (research R12).
- **Dónde se comprueba**: en la rama de Neon, provocando un fallo determinista en el paso 5 (un
  índice previo que ocupa el nombre `uq_quote_business_number`), y verificando que la base
  queda como antes ([quickstart.md](quickstart.md), paso 3.6). No se comprueba en SQLite, cuyo
  comportamiento con DDL no es el de producción.
- **Reversión** (`downgrade`): primero cuenta los negocios; con más de uno, falla antes de
  cualquier cambio con «No se puede revertir PED-112: hay N negocios…» (FR-010, research R11).
  Con uno, deshace los pasos en orden inverso y restaura las llaves e índices anteriores.

## Verificación contra una copia de producción (FR-009)

El paso a paso con las consultas y los resultados esperados está en
[quickstart.md](quickstart.md), sección 3. En resumen:

1. **Copia**: rama de Neon creada desde producción (`ped-112-verificacion`). **Antes de crearla
   te pido permiso**, porque es una acción sobre un servicio externo; lo mismo para borrarla.
2. **Foto de antes**: conteo por tabla, `max(quote.id)`, una huella `md5` del contenido de cada
   tabla y los nombres reales de las llaves foráneas sin nombre (research R3). Si esos nombres no
   coinciden con los supuestos, la migración se corrige **después** del commit verde (T025), en
   un commit `fix(PED-112): …` con la suite en verde (T027 y T030).
3. **Aplicar**: `ENVIRONMENT=local DATABASE_URL='<rama>' uv run alembic upgrade head`. La cadena
   solo vive en esa línea; nunca en `.env` ni en un archivo.
4. **Foto de después**: conteos y huellas idénticos; 0 filas con `business_id` distinto de 1; 0
   cotizaciones con `number ≠ id`; `last_quote_number = max(id)`; un insert sin negocio falla; un
   segundo negocio recibe el `id` 2 (secuencia ajustada); una variante del negocio 2 sobre un
   producto del 1 falla por la llave compuesta.
5. **Reversión**: con 2 negocios falla con el mensaje y no cambia nada; con 1 revierte y las
   huellas coinciden con la foto de antes; luego se vuelve a aplicar.
6. **Fallo a mitad**: el del apartado anterior.
7. **Limpieza y evidencia**: se borra la rama y se anotan los resultados en el PR.

Esto se hace cuando la migración está en verde y **antes de integrar**: al integrar, Render
aplica la migración en producción. Justo antes de integrar, una rama de respaldo de producción
queda como punto de regreso (research R12).

## Orden de las pruebas

Tres ciclos TDD. En cada uno me detengo después del rojo para que revises las pruebas. Las líneas
que referencian código que todavía no existe llevan `# type: ignore[<código>]`, que el commit
verde retira.

El esquema y las firmas van juntos en el ciclo 1 porque no se pueden separar: en cuanto los
modelos exigen `business_id`, toda escritura que no lo pase falla por `NOT NULL`, y la prueba
existente `test_migraciones_coinciden_con_los_modelos` exige que modelos y migración cambien a la
vez.

### Ciclo 1 · Esquema, migración y escrituras con negocio (historia 1; FR-001 a FR-010, FR-015)

**La primera prueba que falla** es
`tests/integration/test_migrations.py::test_la_migracion_asigna_los_datos_existentes_al_negocio_1`.
Una fixture nueva migra hasta `614686bd97d9`, inserta datos con la estructura anterior (dos
productos, una variante y dos cotizaciones con líneas, con `id` 1 y 3 para que el número no
coincida por casualidad con un conteo), y luego ejecuta `upgrade head`.

- **Razón exacta**: `AssertionError: falta la tabla business`. La revisión de PED-112 no existe,
  así que `upgrade head` no hace nada y el ayudante `_require_business_table` (mismo patrón que
  `_require_quote_tables`) falla con ese mensaje. No es un `OperationalError` de SQL: la prueba
  dice qué falta.

Las demás pruebas rojas del ciclo, en el orden en que se escriben:

| # | Prueba | Razón esperada del rojo |
|---|---|---|
| 1 | La migración asigna los datos existentes al negocio 1 | `AssertionError: falta la tabla business` |
| 2 | La migración conserva conteos y contenido de las cuatro tablas | Igual que 1 |
| 3 | Las cotizaciones existentes conservan su número (`number = id`) y el contador queda en `max(id)` | Igual que 1 |
| 4 | La fixture de llaves activas tiene `PRAGMA foreign_keys = 1` (cordura, research R2) | Igual que 1 (la fixture migra primero) |
| 5 | La base rechaza un producto, variante, cotización o línea sin negocio | Igual que 1 |
| 6 | La base rechaza un negocio inexistente | Igual que 1 |
| 7 | La base rechaza una variante sobre un producto de otro negocio, y una línea que apunta a la cotización, al producto o a la variante de otro negocio (FR-003) | Igual que 1 |
| 8 | El mismo nombre activo se permite en dos negocios y se rechaza dentro de uno (FR-004) | Igual que 1 |
| 9 | El mismo número de cotización se permite en dos negocios y se rechaza dentro de uno | Igual que 1 |
| 10 | La reversión con un negocio conserva todos los datos | Igual que 1 |
| 11 | La reversión con dos negocios falla con «hay 2 negocios» y no cambia nada (FR-010) | Igual que 1 |
| 12 | `tests/unit/test_business.py`: el puente devuelve el negocio que crea la migración | `NotImplementedError` del esqueleto `provisional_business_id()` (convención del proyecto: nunca `ImportError` en el rojo) |
| 13 | Guarda: el negocio 1 no aparece como literal en `app/` fuera del puente; las entradas **se derivan del código** (toda función que llama a una función por negocio, de servicios o repositorios con parámetro `business_id`, debe recibir `business_id` o usar el puente), y `BusinessIdDep` se construye con el puente | `AssertionError: … 'app/dependencies.py: BusinessIdDep no se construye con el puente'`. La parte derivada **no tiene rojo natural**: el único esqueleto con `business_id` (`next_quote_number`) aún no tiene llamadas en `app/`; se verifica por mutación en el verde (ver «Pruebas sin rojo natural») |
| 14 | Crear un producto o una variante con `business_id=2` los registra en el negocio 2 | `TypeError: create_product() got an unexpected keyword argument 'business_id'` |
| 14b | La llave de cada tabla a `business` es RESTRICT al borrar (parametrizada en las cuatro tablas), y borrar un negocio con datos falla (con las llaves activas) | `AssertionError: falta la tabla business` |
| 15 | Cotizar con `business_id=2` registra la cotización y sus líneas en el negocio 2, con el número siguiente **de ese negocio** (A recibe el 1 aunque B tenga 40) | `TypeError: create_product() got an unexpected keyword argument 'business_id'`: la prueba arma primero el catálogo de cada negocio, y la llamada falla ahí, antes de llegar a `quote_message` |

**Ayudante de pruebas que delega en producción**: `take_quote_number` (en `tests/doubles.py`),
que numera las cotizaciones que las pruebas fabrican a mano, **llama a `next_quote_number`** en
lugar de copiar su instrucción: con una copia, la suite seguiría verde si producción empezara a
duplicar números. Una prueba de delegación lo exige; **no tiene rojo natural** (la delegación
existe desde que se escribe el ayudante) y se verifica por mutación en el verde.

**Pruebas existentes que se ajustan en este rojo** (fallan por las mismas razones, no se
debilitan):
- `test_migrations.py`: los `INSERT` de las pruebas actuales agregan `business_id` y la fixture
  crea el negocio 1; `test_downgrade_de_un_paso_elimina_solo_las_tablas_de_cotizacion` baja a
  `e9fd0f23227f` por nombre (con `-1` revertiría PED-112, no las cotizaciones);
  `test_las_claves_foraneas_de_las_lineas_tienen_sus_acciones` espera las llaves compuestas.
- Las llamadas a los servicios en las pruebas actuales pasan `business_id=` (`TypeError` hasta el
  verde). Las fixtures `session` y `auth_app` crean el negocio 1.

**Verde mínimo**: `Business`, columnas y restricciones en los modelos, la migración, el puente,
`business_id` en las firmas **de las funciones que escriben** (`create_product`, `add_variant`,
`quote_message`, `seed_catalog`), y el contador de números. Las funciones de lectura **no**
cambian de firma en este ciclo: ruff tiene activa la regla `ARG` (argumentos sin usar), así que
agregarles `business_id` sin filtrar no pasa la puerta de calidad, y filtrar ya haría pasar el
ciclo 2 sin rojo.

El contador se implementa desde este verde como manda research R4: `next_quote_number` hace
**una sola** instrucción `UPDATE business … RETURNING last_quote_number`, sin confirmar, y
`save_quote` confirma la cotización en la misma transacción. Ni siquiera como verde mínimo se
escribe «leer y después escribir».

**Después del verde**: la verificación en la rama de Neon (FR-009), antes del ciclo 2, para
corregir la migración temprano si los datos reales la contradicen.

### Ciclo 2 · Lecturas aisladas por negocio (historia 2; FR-011 a FR-014)

Fixture con dos negocios A y B, cada uno con catálogo y cotizaciones, con `id` y números que **no
coinciden** entre negocios.

Las pruebas del ciclo 2 se separan en dos grupos porque **no cuentan igual como evidencia**:

**A. Fallan por aislamiento** (evidencia fuerte: el rojo demuestra que hoy un negocio ve o usa
datos de otro). Son las funciones que ya reciben `business_id` desde el ciclo 1 pero todavía no
filtran al leer:

| # | Prueba | Razón esperada del rojo |
|---|---|---|
| 3 | `add_variant` sobre un producto de B desde A lanza `ProductNotFoundError` | `Failed: DID NOT RAISE` (busca el producto con `session.get`, sin negocio) |
| 4 | A puede crear «Torta de chocolate» aunque B la tenga activa | **Sin rojo natural**: el verde del ciclo 1 (7a472e0) ya filtra la verificación previa por negocio y el índice único es `(business_id, name_key)`. Queda como regresión del servicio (sin la fixture `two_businesses`, que ya crea el mismo nombre en los dos negocios), verificada por mutación: sin el filtro por negocio en `find_active_product_by_key`, `DuplicateProductError: galleta` |
| 6 | `quote_message` desde A cotiza con los precios de A | `AssertionError`: la línea toma el ítem o el precio de B (lee todo el catálogo) |
| 11 | La siembra en A omite solo lo que ya existe **en A** | `AssertionError`: omite productos que solo existen en B (lista todo el catálogo) |

**B. Fallan por el parámetro que falta** (evidencia débil: el rojo solo demuestra que la firma
todavía no acepta `business_id`; la aserción de aislamiento recién se ejerce en el verde). Son
las funciones de lectura, que no podían recibir el parámetro en el ciclo 1 sin usarlo (ruff
`ARG`):

| # | Prueba | Razón esperada del rojo |
|---|---|---|
| 1 | `list_products` de A no incluye productos de B | `TypeError: list_products() got an unexpected keyword argument 'business_id'` |
| 2 | `get_product` de un producto de B desde A lanza `ProductNotFoundError` | `TypeError` (igual que 1) |
| 5 | `list_quotable_items` de A no trae ítems ni precios de B, aunque B tenga un producto con el mismo nombre y otro precio | `TypeError` |
| 7 | `list_quotes` de A solo trae las de A, en el orden de siempre | `TypeError` |
| 8 | `get_quote(n, business_id=A)` devuelve la n.º n **de A** aunque su `id` sea otro; la n.º n de B no se ve desde A | `TypeError` |
| 9 | `add_line`, `update_line`, `remove_line` y `update_delivery` sobre una cotización de B desde A lanzan `QuoteNotFoundError` | `TypeError` |
| 10 | `add_line`/`update_line` de A con un ítem de B lanzan `ItemNotQuotableError` | `TypeError` |

Para compensar la evidencia débil del grupo B, en el verde se comprueba que cada una de esas
pruebas **falla por aislamiento** si se quita el filtro por negocio de su consulta (mutación en
el árbol de trabajo, sin commit, como la de la prueba 12), y el resultado se anota en el resumen
del verde.

**C. Numeración bajo concurrencia y ante fallos** (evidencia por mutación; ver el detalle más
abajo):

| # | Prueba | Razón esperada del rojo |
|---|---|---|
| 12 | Dos asignaciones de número simultáneas en el mismo negocio dan números distintos y consecutivos (PostgreSQL local; research R13) | `AssertionError: números repetidos: 1 y 1`, contra una versión «leer y después escribir» de `next_quote_number` aplicada solo en el árbol de trabajo |
| 13 | Si la inserción de la cotización falla después de asignar el número, el contador del negocio **no** avanza | Sin rojo natural (el ciclo 1 ya asigna el número dentro de la transacción que guarda); por mutación: `next_quote_number` confirmando por su cuenta → `AssertionError` con el contador avanzado |

La prueba 13 existe porque la 12 prueba que **la función de asignación es atómica**, no que **el
servicio la llame dentro de la transacción que guarda la cotización**. La 13 cubre lo segundo, y
sin concurrencia: en SQLite, provocando que el guardado falle (por ejemplo, una línea que rompe
un `CHECK`) y leyendo `last_quote_number` después. La 12 se queda: la atomicidad sigue haciendo
falta.

**Verde mínimo**: `business_id` en cada `where` de los repositorios, búsqueda de cotizaciones por
`(business_id, number)` y sin `session.get`.

**La prueba de concurrencia (12), en detalle.** El motivo de exigirla: el webhook del bot procesa
cada mensaje en `BackgroundTasks`, así que dos cotizaciones simultáneas del mismo negocio son el
caso normal (research R4).

- **Dónde**: `tests/integration/test_quote_numbering_postgres.py`, contra un PostgreSQL local en
  Docker (`TEST_POSTGRES_URL`); se omite, diciendo por qué, si la variable no está. En SQLite la
  carrera no se puede observar: termina en `database is locked`, que sería fallar «por otra cosa».
- **Cómo es determinista**: la sesión 1 pide un número y deja su transacción abierta; un hilo con
  la sesión 2 pide otro; el hilo principal espera a que el hilo 2 termine **o** aparezca esperando
  un bloqueo en `pg_stat_activity` (con límite de tiempo, sin `sleep` fijo), y entonces confirma
  la sesión 1. Se exige `n2 == n1 + 1`.
- **Por qué falla por números repetidos y no por otra cosa**: la prueba solo asigna números, no
  inserta cotizaciones, así que la restricción única no interviene; con «leer y después escribir»
  la sesión 2 no se bloquea, lee el mismo valor, y la aserción falla con los dos números a la
  vista.
- **Cómo se ve el rojo**: el verde del ciclo 1 ya trae la instrucción atómica, así que contra el
  código real la prueba pasa. Para demostrar que detecta la carrera, en la fase roja la ejecuto
  contra una versión «leer y después escribir» de `next_quote_number` aplicada **solo en el árbol
  de trabajo**, te muestro el fallo, la descarto con `git restore` y corro la suite completa para
  confirmar que el árbol quedó limpio. El commit `test(PED-112)` lleva la prueba; nunca la
  versión insegura.
- **Por qué su rojo no está en ningún commit**: en TDD el rojo suele quedar en la historia porque
  el commit `test(…)` se hace antes del código que lo pone en verde. Aquí ese orden no existe: la
  regla «nunca leer y después escribir» (research R4) es una decisión de diseño tomada antes de
  escribir código, y la instrucción atómica entra en el verde del ciclo 1, antes de que exista
  esta prueba. Un rojo «natural» exigiría comprometer primero la versión insegura, es decir,
  dejar en `main` (aunque sea en un commit intermedio) justo lo que el diseño prohíbe, y que
  alguien podría recuperar con un `git revert` o un `cherry-pick`. Por eso la evidencia de que la
  prueba detecta la carrera no es un commit rojo, sino una **mutación** registrada por escrito en
  el docstring de la prueba (fecha, mutación aplicada y fallo obtenido) y en el resumen del PR.
- **Evidencia escrita en el docstring**: «Sensibilidad verificada por mutación el <fecha de
  T039>: con lectura seguida de escritura en `next_quote_number`, la prueba falla con
  `AssertionError: números repetidos: 1 y 1`». Si la mutación se ejecuta hoy, la fecha es
  2026-12-08; se escribe la fecha real de la ejecución, no la del plan.

### Ciclo 3 · Web y bot con el número por negocio (historia 2, escenarios 8 y 9; FR-005, FR-013)

Pruebas de integración con el negocio 1 (el del puente) y un negocio 2 que ocupa los primeros
`id`, para que número e `id` difieran.

| # | Prueba | Razón esperada del rojo |
|---|---|---|
| 1 | La lista de cotizaciones muestra «Cotización n.º 1» y enlaza a `/cotizaciones/1` para la primera del negocio 1, cuyo `id` es 3 | `AssertionError`: la plantilla muestra y enlaza `quote.id` (3) |
| 2 | El detalle muestra «n.º 1» y sus formularios apuntan a `/cotizaciones/1/…` | `AssertionError`: aparece `3` en el título y en los `action` |
| 3 | `/cotizaciones/<número que solo existe en el negocio 2>` responde 404 | Ya debería pasar tras el ciclo 2; se deja como prueba de regresión (si pasa en el rojo, lo digo al mostrarte el rojo) |
| 4 | `/catalogo/<id de un producto del negocio 2>` responde 404 | Igual que 3 |
| 5 | El aviso al dueño por Telegram dice «Cotización n.º 1» y enlaza `/cotizaciones/1` | `AssertionError`: `owner_notice` usa `quote.id` |

**Verde mínimo**: plantillas y `owner_notice` con `quote.number`.

### Pruebas sin rojo natural: verificación por mutación en el verde

Regla: **una prueba cuyo rojo nunca se vio es una prueba sin verificar**, por bien escrita que
esté. Para cada prueba que pasa desde que se escribe, en el verde (después del commit `feat`,
para que `git restore` vuelva al verde confirmado) se rompe a propósito lo que debe detectar, se
confirma que falla y con qué mensaje, se restaura con `git restore` sin commit, se corre la
suite completa para comprobar que el árbol quedó limpio, y se deja la evidencia **en el
docstring de la prueba**, con la fecha y el fallo exacto.

| Prueba | Mutación | Ciclo |
|---|---|---|
| Delegación de `take_quote_number` | El ayudante con su propia copia de la instrucción `UPDATE … RETURNING` | 1 |
| Parte derivada de la guarda (`test_solo_el_puente_conoce_el_negocio_1`) | Una función en `app/` que llama a una función por negocio sin recibir `business_id` ni usar el puente | 1 |
| Concurrencia (`test_dos_asignaciones_simultaneas…`) | `next_quote_number` como «leer y después escribir» | 2 |
| El contador no avanza si guardar falla | `next_quote_number` confirmando por su cuenta | 2 |
| Grupo B del ciclo 2 | Quitar el filtro por negocio de cada consulta | 2 |

### Después de los tres ciclos

`uv run pytest`, `ruff`, `mypy`; la suite existente pasa con un negocio sin cambiar ningún
comportamiento esperado (SC-003). Repetir la verificación de Neon si la migración cambió después
del ciclo 1.

## Riesgos

| Riesgo | Mitigación |
|---|---|
| El nombre real de las llaves sin nombre en Neon no es el esperado | Se lee en la rama de verificación después del commit verde (T027); si difiere, se corrige en un `fix(PED-112): …` (T030). La migración ya lo busca por inspección (research R3) |
| Relaciones de SQLAlchemy con llaves compuestas emiten advertencias de columnas superpuestas (`business_id` compartido) | `foreign_keys`/`overlaps` explícitos en la fase verde; `test_migraciones_coinciden_con_los_modelos` y la suite lo detectan |
| SQLite no aplica llaves foráneas por omisión: una prueba de rechazo podría pasar por accidente | Pragma activado en su fixture y prueba de cordura (research R2) |
| La recreación de tablas en SQLite con llaves activas dispararía el `CASCADE` | El pragma se activa **después** de migrar y nunca en `build_engine` (research R2) |
| Una escritura de la versión anterior durante el despliegue falla por `NOT NULL` | Desplegar sin tráfico; rama de respaldo antes (research R12). Una migración fallida nunca deja una versión rota corriendo (render.com/docs/deploys, consultado el 2026-12-08) |
| Ciclo 1 grande (esquema + firmas) | Es inseparable (ver «Orden de las pruebas»); el rojo se muestra por grupos para revisarlo |
| La prueba de concurrencia no corre en la CI hasta PED-113 | Se ejecuta localmente con Docker en cada fase de esta rama y su resultado va al PR; PED-113 la incorpora a la CI |
| Dos cotizaciones simultáneas obtienen el mismo número | Instrucción atómica en la fila del negocio + restricción única `(business_id, number)` + prueba de concurrencia en PostgreSQL (research R4 y R13) |

## Seguimiento de complejidad

| Desviación | Por qué es necesaria | Alternativa más simple descartada |
|---|---|---|
| Principio VIII cumplido a medias en `main` entre PED-112 y PED-114 (hay `business_id`, no hay RLS) | La historia se entrega por subtareas; RLS exige PostgreSQL en las pruebas (PED-113) y la resolución de DA-1 (PED-114) | Esperar a tener todo para integrar: una rama larga con la migración más riesgosa del proyecto. Mientras haya **un solo negocio** no hay datos ajenos que filtrar, así que el estado intermedio no expone nada |
| Llaves foráneas compuestas en lugar de simples | FR-003: la base impone la pertenencia cruzada (ADR 0005) | Verificarlo en el servicio: es la filosofía contraria al ADR |
| Contador `last_quote_number` en `business` | FR-005 sin carreras ni huecos por errores (research R4) | `max + 1` con reintento: más código y una carrera que probar |
| Una prueba contra PostgreSQL local en una rama cuyas pruebas son en SQLite (RD-2) | En SQLite la carrera de la numeración no se puede observar (research R13). Desde la constitución 2.1.0 (enmienda del 2026-12-08, en esta rama) el principio II la permite expresamente: «el bloqueo de filas concurrente» es un comportamiento que SQLite no implementa. Ya no es una desviación del principio II, solo de RD-2 de la spec. Es **una** prueba, local, sin red externa, y se omite sin `TEST_POSTGRES_URL` | Probarla en SQLite: falla por `database is locked` o pasa sin demostrar nada. Posponerla a PED-113: dejaría la regla de concurrencia sin prueba en la rama que la introduce |
