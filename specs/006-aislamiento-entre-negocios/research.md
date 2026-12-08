# Investigación: PED-112 · HU-23 Aislamiento entre negocios

**Fecha**: 2026-12-08 · **Alcance**: solo PED-112 (historias 1 y 2 del spec)

Cada decisión lleva la alternativa descartada y por qué. Ninguna agrega dependencias (RD-3).

## R1. Pertenencia cruzada con llaves foráneas compuestas (FR-003)

**Decisión**: cada tabla referida expone una restricción única `(id, business_id)`, y cada tabla
que la refiere apunta a ese par, de modo que la base exige que la fila referida sea del mismo
negocio:

| Origen | Llave foránea compuesta | Destino | Al borrar |
|---|---|---|---|
| `product_variant` | `(product_id, business_id)` | `product (id, business_id)` | RESTRICT |
| `quote_line` | `(quote_id, business_id)` | `quote (id, business_id)` | CASCADE |
| `quote_line` | `(product_id, business_id)` | `product (id, business_id)` | RESTRICT |
| `quote_line` | `(variant_id, business_id)` | `product_variant (id, business_id)` | RESTRICT |

Además, cada una de las cuatro tablas tiene `business_id → business.id` (RESTRICT): la compuesta
garantiza «mismo negocio que el padre» y la simple garantiza «negocio existente» también en
`product` y `quote`, que no tienen padre.

Las llaves simples que existen hoy (`product_id → product.id`, `quote_id → quote.id`,
`variant_id → product_variant.id`) **se reemplazan**, no se suman: la compuesta ya implica la
simple, y mantener las dos duplicaría la regla.

Las líneas «Por revisar» tienen `product_id` y `variant_id` nulos. Con la semántica por omisión
de SQL (`MATCH SIMPLE`), una llave compuesta con alguna columna nula no se verifica, que es
exactamente lo que se necesita: la línea sin ítem es válida y la línea con ítem tiene que ser del
mismo negocio.

**Motivo**: lo pide FR-003 y es coherente con el ADR 0005: el aislamiento lo impone la base.

**Alternativas descartadas**:
- *Verificarlo en el servicio* (comparar `product.business_id` con el de la cotización): es la
  filosofía contraria al ADR 0005 dentro de la misma historia; además, una escritura futura que
  no pase por ese servicio quedaría sin protección.
- *Disparadores (triggers)*: imponen lo mismo con más código, distinto en SQLite y en PostgreSQL.

**Fuera de alcance**: que la variante de una línea sea del mismo producto que su `product_id`
tampoco lo impone la base hoy; no es una regla entre negocios y no se toca aquí.

## R2. Las llaves foráneas en SQLite durante las pruebas

**Hecho del proyecto**: SQLite no aplica llaves foráneas sin `PRAGMA foreign_keys = ON`, y hoy
ningún motor lo activa (`tests/integration/test_migrations.py` lo dice y verifica solo el esquema
declarado).

**Decisión**: las pruebas que exigen que la base **rechace** una fila de otro negocio activan el
pragma en su propia conexión, **después** de aplicar las migraciones y fuera de una transacción
(dentro de una transacción el pragma no tiene efecto). Una prueba de cordura en la misma fixture
comprueba que `PRAGMA foreign_keys` devuelve 1, para que una prueba de rechazo nunca pase por
accidente con el pragma apagado.

**Por qué no en `build_engine`**: Alembic recrea tablas en SQLite (`render_as_batch`); con las
llaves activas, el `DROP TABLE` de la tabla vieja se trata como un borrado y dispararía el
`ON DELETE CASCADE` de `quote_line`, borrando líneas durante la migración. Activarlo en el motor
de la app también cambiaría el comportamiento de la base local de los desarrolladores. Se limita a
las pruebas que lo necesitan.

**Alcance de la garantía en PED-112**: SQLite demuestra que las restricciones están declaradas y
funcionan; la verificación contra PostgreSQL de esta rama es la de FR-009 (R8). Las pruebas
automáticas contra PostgreSQL llegan con PED-113.

## R3. Restricciones sin nombre en las migraciones anteriores

**Hecho del proyecto**: las llaves foráneas de `product_variant` y `quote_line` se crearon sin
nombre. PostgreSQL les puso uno automático (`product_variant_product_id_fkey`, …); SQLite no les
pone ninguno.

**Decisión**: la migración quita esas llaves con `batch_alter_table(..., naming_convention=...)`
en SQLite, que es el mecanismo documentado de Alembic para nombrar restricciones reflejadas sin
nombre, y por su nombre automático en PostgreSQL. **Todas las restricciones nuevas llevan nombre
explícito**, en el modelo y en la migración, para que la próxima migración no herede el problema
y para que `test_migraciones_coinciden_con_los_modelos` las compare sin ambigüedad.

**A confirmar en la fase roja**: el nombre real de cada llave en Neon se lee en la rama de
verificación (R8) con `\d product_variant` y `\d quote_line` antes de escribir la migración
definitiva; si no coincide con el esperado, la migración lo busca por inspección en lugar de
suponerlo.

## R4. Numeración de cotizaciones por negocio (FR-005)

**Decisión**: `quote` gana la columna `number` (obligatoria) con restricción única
`(business_id, number)`; el `id` global sigue siendo la llave primaria y la referencia de las
líneas. El siguiente número sale de un **contador en la fila del negocio**,
`business.last_quote_number`.

**Cómo se incrementa** (regla, no detalle):
- Con **una sola instrucción atómica** sobre la fila del negocio:
  `UPDATE business SET last_quote_number = last_quote_number + 1 WHERE id = :business_id
  RETURNING last_quote_number`. El valor devuelto es el número de la cotización.
- **Dentro de la misma transacción** que inserta la cotización: `next_quote_number` no confirma;
  confirma `save_quote`, con la cotización y sus líneas.
- **Nunca leer y después escribir** (`SELECT max(number)` o `SELECT last_quote_number` seguido de
  un `UPDATE` o un `INSERT`): entre la lectura y la escritura otra transacción puede leer el mismo
  valor.
- La restricción única `(business_id, number)` hace que cualquier camino que no pase por el
  contador **falle** en lugar de duplicar números.

**Por qué la concurrencia es el caso normal**: el webhook del bot responde 200 a Telegram y
procesa cada mensaje en `BackgroundTasks` (`app/routers/telegram.py`), así que dos clientes que
escriben a la vez producen dos cotizaciones simultáneas del mismo negocio, más las que cree el
dueño desde la web.

Precisión: hoy, en un solo proceso, el tramo de `quote_message` que va de asignar el número a
guardar no tiene ningún `await`, así que dentro de un mismo bucle de eventos no se intercala. La
garantía **no debe depender de eso**: deja de ser cierto con varios procesos o réplicas, o en
cuanto alguien agregue un `await` en ese tramo. La instrucción atómica lo garantiza en todos los
casos.

**Cómo se prueba** (R13): una prueba de concurrencia contra PostgreSQL con dos transacciones
reales que se solapan.

**Motivo**:
- En PostgreSQL el `UPDATE` bloquea la fila del negocio hasta el `commit`: dos cotizaciones
  simultáneas del mismo negocio se serializan y nunca obtienen el mismo número; las de negocios
  distintos no se estorban.
- Si la inserción de la cotización falla, el `rollback` deshace también el incremento: no quedan
  huecos por errores.
- La restricción única `(business_id, number)` es la red de seguridad: si algún día alguien
  asigna números por otra vía, la base lo rechaza.
- `RETURNING` funciona en PostgreSQL y en SQLite desde 3.35; el entorno local tiene SQLite 3.54.1.

**Alternativas descartadas**:
- *`max(number) + 1` con reintento ante conflicto*: dos peticiones leen el mismo máximo y una
  falla; hay que escribir y probar el reintento. El contador es más simple y sin carreras.
- *Una secuencia de PostgreSQL por negocio*: el alta de un negocio pasaría a ser DDL, justo lo que
  el ADR 0005 evita («el alta de un negocio es una fila»), y no existe en SQLite.
- *Calcular el número al leer (`row_number()`)*: cambia si algún día se borra una cotización y no
  sirve como identificador estable en la URL.

**Datos existentes**: la migración asigna `number = id` a cada cotización y deja
`last_quote_number = max(id)` (o 0 sin cotizaciones). Así cada cotización conserva el número que
el dueño ya conocía, y los enlaces de los avisos ya enviados por Telegram (`/cotizaciones/<n>`)
siguen apuntando a la misma cotización (spec, historia 1, escenario 8).

**Nota para PED-114**: el contador vive en `business`; las políticas de RLS deberán permitir que
la sesión de un negocio actualice su propia fila de `business`.

## R13. Prueba de concurrencia de la numeración

**Problema**: en SQLite no se puede observar la carrera. SQLite bloquea la base entera para
escribir: dos transacciones que leen y luego escriben no terminan con números repetidos, sino
con `database is locked`. Una prueba de concurrencia en SQLite fallaría «por otra cosa» o pasaría
sin demostrar nada.

**Decisión**: la prueba corre contra **PostgreSQL local** (un contenedor Docker en la máquina
del autor, nunca Neon ni producción). Se omite, indicando por qué, cuando no está definida la
variable `TEST_POSTGRES_URL`, así que la CI actual la omite hasta PED-113. Usa `skipif` en el
propio archivo: no registra marcadores ni toca la configuración de `pyproject.toml`.

**Forma determinista, sin `sleep`**, a nivel de repositorio (`next_quote_number`):

1. La sesión 1 pide un número para el negocio A y **no confirma** (su transacción queda abierta,
   como una cotización a medio guardar).
2. Un hilo con la sesión 2 pide otro número para A y luego confirma.
3. El hilo principal espera hasta que el hilo 2 termine **o** aparezca esperando un bloqueo en
   `pg_stat_activity` (con un límite de tiempo); entonces confirma la sesión 1.
4. Se exige que los dos números sean distintos y consecutivos.

Con la instrucción atómica, la sesión 2 queda bloqueada en la fila del negocio hasta que la
sesión 1 confirma, y recibe el número siguiente. Con «leer y después escribir», la sesión 2 no se
bloquea, lee el mismo valor y la prueba falla con **`AssertionError: números repetidos: 1 y 1`**:
por números repetidos y no por otra cosa (no hay `INSERT`, así que la restricción única no llega
a intervenir).

**El rojo**: la instrucción atómica llega en el verde del ciclo 1, así que cuando se escribe esta
prueba (ciclo 2) ya pasaría. Para demostrar que detecta el error, en la fase roja se ejecuta
contra una versión «leer y después escribir» de `next_quote_number` aplicada **solo en el árbol
de trabajo**, nunca en un commit; se muestra el fallo y se descarta esa versión. Es la única
forma de ver el rojo correcto sin dejar en la historia de git una implementación que el plan
prohíbe.

**Alternativa descartada**: escribir primero la versión «leer y después escribir» como verde
mínimo del ciclo 1 y que esta prueba la corrija. Da un rojo «natural», pero deja en un commit
justo lo que la regla prohíbe.

## R5. URL y presentación por número

**Decisión**: las rutas de cotización pasan de `/cotizaciones/{quote_id}` a
`/cotizaciones/{quote_number}`, y las plantillas, el aviso al dueño y la respuesta del bot
muestran `quote.number`. La forma de la URL no cambia, así que los enlaces existentes siguen
funcionando (R4). Las rutas de líneas siguen usando el `id` global de la línea, que se busca
**dentro** de la cotización ya resuelta por negocio y número (`_line_of`), así que no permite
llegar a líneas ajenas.

Los registros de la aplicación siguen anotando el `id` interno: no se muestran a nadie y sirven
para cruzar con la base.

## R6. El negocio en servicios y repositorios: parámetro explícito y por nombre

**Decisión**: toda función pública de `app/services/catalog.py`, `app/services/quotes.py`,
`app/services/seed_catalog.py` y de los repositorios recibe `business_id: int` como **parámetro
solo por nombre** (después de `*`), y lo usa en cada consulta. Las búsquedas por identificador
dejan de usar `session.get(Model, id)` y pasan a `select(...).where(id == ..., business_id == ...)`.

**Motivo**: varias funciones ya reciben enteros (`product_id`, `quote_id`, `line_id`); con un
parámetro posicional más, `get_product(session, 1, 7)` no dice cuál es cuál y mypy no detecta el
intercambio. Por nombre, `get_product(session, 7, business_id=1)` no admite confusión.

Equivalente en Spring: es como pasar el inquilino como argumento explícito de cada método del
`@Service` en lugar de leerlo de un `ThreadLocal`; PED-114 decidirá si además se fija en la
sesión de base de datos (el «ThreadLocal» de PostgreSQL).

**Alternativa descartada**: *un filtro global de SQLAlchemy (`with_loader_criteria` en un evento
`do_orm_execute`)*. Protege las consultas olvidadas, pero es precisamente el rol que el ADR 0005
le asigna a RLS en PED-114; duplicarlo en el ORM daría dos mecanismos que mantener y una falsa
sensación de que PED-114 ya está hecho.

## R7. El puente provisional en un solo lugar (FR-015)

**Decisión**: una función con nombre en `app/services/business.py`:

```text
provisional_business_id() -> int    # devuelve el negocio 1 mientras haya un solo negocio
```

Es lo **único** que sabe que el negocio es el 1. La usan:
- la web, como dependencia de FastAPI: un alias `BusinessIdDep = Annotated[int,
  Depends(provisional_business_id)]` en `app/dependencies.py` (equivale a inyectar un bean);
- el bot de Telegram, al atender cada mensaje;
- la siembra del catálogo de demostración (`run_seed`).

PED-114 reemplaza esa función (y su firma, si necesita la petición) y nada más. Una prueba de
guarda verifica que el literal del negocio 1 no aparece en `app/` fuera de esa función y de la
migración, para que la regla no dependa de la memoria.

**Alternativas descartadas**:
- *Una constante `DEFAULT_BUSINESS_ID` importada en cada entrada*: es un literal repetido con
  otro nombre; PED-114 tendría que buscar cada uso.
- *Consultar «el único negocio» en la base*: agrega una consulta por petición y un caso de error
  («hay cero o varios») que pertenece a DA-1, no a esta rama.

## R8. Verificación contra una copia de producción (FR-009)

**Decisión**: una rama de Neon creada desde la rama de producción, usada como copia desechable.
Ahí se aplica la migración, se comparan conteos y contenido antes y después, se prueba la
reversión con uno y con dos negocios, y se vuelve a aplicar. La base de producción no se toca
hasta el despliegue. El paso a paso está en [quickstart.md](quickstart.md), sección 3.

- La cadena de conexión de la rama se pasa como variable de entorno **solo en la línea de
  comandos** (`ENVIRONMENT=local DATABASE_URL=… uv run alembic upgrade head`); nunca se escribe
  en `.env` ni en ningún archivo del repositorio.
- Crear y borrar la rama de Neon son acciones sobre un servicio externo: se piden al autor antes
  de ejecutarlas.

**Alternativa descartada**: *volcar producción con `pg_dump` y restaurarla en un PostgreSQL
local*. Sirve igual, pero deja una copia de datos de clientes en el disco del portátil; la rama
de Neon se borra al terminar y no sale de Neon.

## R9. Atomicidad de la migración (FR-008)

**Hecho del proyecto**: `migrations/env.py` ejecuta todas las migraciones pendientes dentro de
`context.begin_transaction()`, y PostgreSQL ejecuta el DDL dentro de transacciones. Por lo tanto,
en PostgreSQL toda la migración es una sola transacción: si cualquier paso falla, se deshace todo,
incluida la fila de `alembic_version`.

**Consecuencia en el despliegue**: el Start Command de Render es `alembic upgrade head && fastapi
run …`. Si la migración falla, `&&` impide arrancar la versión nueva, el despliegue falla, y la
versión anterior sigue atendiendo sobre el esquema anterior, intacto.

**En SQLite** (pruebas): el modo por lotes recrea tablas; la prueba de atomicidad no se hace en
SQLite, porque su comportamiento transaccional con DDL no es el de producción. La atomicidad se
comprueba en la rama de Neon (quickstart, paso 3.6) provocando un fallo a mitad.

## R10. El `id` explícito del negocio 1 y la secuencia de PostgreSQL

**Hecho técnico**: insertar `business (id = 1, …)` con el valor explícito no avanza la secuencia
de la columna `id` en PostgreSQL; el siguiente `INSERT` sin `id` pediría el 1 y chocaría.

**Decisión**: en PostgreSQL, la migración ajusta la secuencia después del insert
(`setval(pg_get_serial_sequence('business', 'id'), 1)`). En SQLite no hace falta. La rama de
verificación lo comprueba insertando un segundo negocio sin `id` (quickstart, paso 3.4).

## R11. Reversión protegida (FR-010)

**Decisión**: `downgrade()` empieza por `SELECT count(*) FROM business` y, si es mayor que 1,
lanza un error **antes de cualquier cambio** con el mensaje:

> No se puede revertir PED-112: hay N negocios. Revertir quitaría la columna business_id y
> mezclaría los datos de todos en uno solo. Deja un único negocio antes de revertir.

Con un negocio, revierte en el orden inverso del `upgrade`: quita `number`, las llaves
compuestas, las restricciones únicas `(id, business_id)` y `(business_id, number)`, restaura las
llaves simples y el índice único de nombre sin negocio, quita `business_id` de las cuatro tablas y
borra `business`.

Como el error ocurre dentro de la transacción de Alembic y antes de cualquier DDL, la base queda
exactamente como estaba.

## R12. Despliegue en Render y la versión anterior

**Hechos verificados**:
- Si un comando del despliegue falla, el despliegue entero falla, los comandos siguientes no se
  ejecutan y el servicio sigue con el último despliegue exitoso
  (https://render.com/docs/deploys, consultado el 2026-12-08).
- En el plan gratuito, el servicio puede estar apagado tras 15 minutos sin tráfico, y Render
  puede reiniciarlo en cualquier momento (https://render.com/docs/free, consultado el
  2026-12-08).

**Consecuencia**: con el Start Command `alembic upgrade head && fastapi run …`, una migración
fallida hace fallar el despliegue y el servicio sigue con la versión anterior sobre el esquema
intacto (la transacción se deshizo, R9). Un reinicio o un apagado por inactividad no cambia eso:
al volver arranca el último despliegue exitoso. **Nunca queda corriendo una versión rota.**

**Lo que sí puede pasar**: mientras el despliegue nuevo arranca, la versión anterior sigue
atendiendo. Si atiende una escritura después de que la migración confirmó, esa escritura (que no
conoce `business_id` ni `number`) falla por `NOT NULL`: se pierde esa escritura, pero no se
corrompe nada. Mientras la migración corre, esas escrituras esperan el bloqueo de las tablas.

**Decisión**: desplegar en un momento sin tráfico (hoy no hay clientes reales concurrentes) y
crear una rama de respaldo de producción justo antes, como punto de regreso. No se agregan
valores por omisión en la base para «tolerar» a la versión anterior: un `DEFAULT 1` en
`business_id` sería otro literal del negocio 1, contra FR-015, y escondería escrituras sin
negocio, contra FR-002.
