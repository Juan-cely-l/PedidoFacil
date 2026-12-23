# Guía de validación: PED-112 · HU-23 Aislamiento entre negocios

Cómo comprobar que PED-112 funciona: primero la suite (SQLite), luego la app local con un solo
negocio y, por último, antes de integrar, la migración contra una copia de producción (FR-009).

## 1. Suite automática (SQLite)

```bash
uv run pytest
uv run ruff check . && uv run ruff format --check . && uv run mypy
```

Esperado: todo en verde, cobertura ≥ 80 % con ramas. La prueba de concurrencia de la numeración
aparece omitida («falta TEST_POSTGRES_URL») salvo que se ejecute como en 1.1.

### 1.1 Prueba de concurrencia contra PostgreSQL local (research R13)

```bash
docker run --rm -d --name pedidofacil-pg-test -e POSTGRES_PASSWORD=prueba -p 127.0.0.1:55432:5432 postgres:18
TEST_POSTGRES_URL='postgresql://postgres:prueba@127.0.0.1:55432/postgres' \
  uv run pytest tests/integration/test_quote_numbering_postgres.py -v
docker stop pedidofacil-pg-test
```

Esperado: la prueba pasa (números distintos y consecutivos). Es un contenedor local y desechable:
ni Neon ni producción. Usa la misma versión mayor de PostgreSQL que el proyecto de Neon (18) y
publica el puerto solo en `127.0.0.1`, no en todas las interfaces.

Las pruebas que importan para esta rama:

| Archivo | Qué demuestra |
|---|---|
| `tests/integration/test_migrations.py` | Migración sobre datos existentes, restricciones de negocio (con llaves foráneas activas), reversión con 1 y con 2 negocios, esquema igual a los modelos |
| `tests/unit/test_business.py` | El puente provisional y la guarda contra el literal repetido |
| `tests/unit/test_catalog_service.py` | Catálogo por negocio, nombres repetidos entre negocios |
| `tests/unit/test_quote_service.py` | Cotizaciones por negocio, numeración propia, ítems ajenos rechazados |
| `tests/integration/test_quote_numbering_postgres.py` | Dos asignaciones simultáneas de número en el mismo negocio no se repiten (PostgreSQL local) |
| `tests/integration/test_quote_pages.py`, `test_catalog_pages.py`, `test_telegram_webhook.py`, `test_seed_on_startup.py` | Con un negocio todo se comporta como antes; un número o producto ajeno da 404 |

## 2. App local con un solo negocio

```bash
uv run alembic upgrade head
uv run fastapi dev app/main.py
```

Esperado: el catálogo y las cotizaciones se ven como antes; una cotización nueva recibe el número
siguiente al último existente; `/cotizaciones/<n>` abre por número.

## 3. Verificación contra una copia de producción (FR-009) — antes de integrar

Se hace **una vez**, cuando la migración esté en verde, y **antes** de integrar el PR (al
integrar, Render aplica la migración en producción). Ningún paso toca la base de producción.
Crear y borrar la rama de Neon se le piden al autor antes de hacerlo.

**3.1 Crear la copia.** Una rama de Neon a partir de la rama de producción, con un nombre como
`ped-112-verificacion`. Obtener su cadena de conexión. La cadena se usa solo en la línea de
comandos: no se escribe en `.env` ni en ningún archivo.

**3.2 Foto de antes.** Contra la rama:

```sql
SELECT 'product' AS tabla, count(*) FROM product
UNION ALL SELECT 'product_variant', count(*) FROM product_variant
UNION ALL SELECT 'quote', count(*) FROM quote
UNION ALL SELECT 'quote_line', count(*) FROM quote_line;
SELECT max(id) FROM quote;
SELECT md5(string_agg(t::text, '|' ORDER BY id)) FROM product t;          -- y lo mismo para
-- product_variant, quote y quote_line: una huella del contenido de cada tabla
-- Nombres reales de las llaves foráneas sin nombre de hoy (research R3):
SELECT conrelid::regclass AS tabla, conname FROM pg_constraint
WHERE contype = 'f' AND conrelid::regclass::text IN ('product_variant', 'quote_line');
```

**3.3 Aplicar la migración a la copia.**

```bash
ENVIRONMENT=local DATABASE_URL='<cadena de la rama>' uv run alembic upgrade head
```

**3.4 Foto de después.** Esperado:

| Comprobación | Esperado |
|---|---|
| Conteos de las cuatro tablas | Idénticos a 3.2 |
| Huella de contenido de cada tabla, sin las columnas nuevas (`SELECT md5(string_agg((t.id, t.name, …)::text, …))`) | Idéntica a 3.2 |
| `SELECT count(*) FROM <tabla> WHERE business_id IS DISTINCT FROM 1` en las cuatro tablas | 0 |
| `SELECT count(*) FROM quote WHERE number <> id` | 0 |
| `SELECT id, last_quote_number FROM business` | Una fila: `1`, `max(quote.id)` de 3.2 |
| `INSERT INTO product (…)` sin `business_id` | Falla por `NOT NULL` |
| `INSERT INTO business (name, last_quote_number) VALUES ('Prueba', 0) RETURNING id` | Devuelve 2 (la secuencia se ajustó, research R10) |
| Insertar en el negocio 2 una variante que apunte a un producto del negocio 1 | Falla por `fk_variant_product_business` |

**3.5 Reversión.**

1. Con el negocio 2 todavía creado: `ENVIRONMENT=local DATABASE_URL='…' uv run alembic downgrade -1`.
   Esperado: falla con «No se puede revertir PED-112: hay 2 negocios…», y la foto de 3.4 no cambia.
2. Borrar las filas de prueba del negocio 2 y el negocio 2. Repetir el `downgrade -1`.
   Esperado: termina; conteos y huellas iguales a 3.2; no existe `business`.
3. `upgrade head` otra vez. Esperado: igual que 3.4.

**3.6 Fallo a mitad (FR-008).** Se provoca un fallo en el paso 5, después de que los pasos 1 a 4
ya crearon la tabla, insertaron el negocio y rellenaron las columnas. Sin tocar el código de la
migración:

1. Revertir la rama al estado previo (`downgrade -1` con un solo negocio, como en 3.5).
2. Ocupar el nombre de una restricción del paso 5. En PostgreSQL una restricción única crea un
   índice con su mismo nombre, así que un índice previo con ese nombre la hace fallar:
   `CREATE INDEX uq_quote_business_number ON product (id);`
3. `ENVIRONMENT=local DATABASE_URL='…' uv run alembic upgrade head`.
   Esperado: termina con error `relation "uq_quote_business_number" already exists`.
4. Comprobar: `alembic current` muestra la revisión anterior (`614686bd97d9`); no existe la tabla
   `business`; ninguna de las cuatro tablas tiene `business_id`; `quote` no tiene `number`;
   conteos y huellas iguales a 3.2.
5. `DROP INDEX uq_quote_business_number;` y `upgrade head` otra vez. Esperado: igual que 3.4.

**3.7 La app contra la copia (opcional).** `ENVIRONMENT=local DATABASE_URL='…' uv run fastapi
dev app/main.py`: el catálogo y las cotizaciones reales se ven igual que en producción.

**3.8 Limpieza.** Borrar la rama de Neon (con permiso del autor). Anotar en el PR los conteos de
3.2 y 3.4 y el resultado de 3.5 y 3.6 como evidencia.

### Evidencia (2026-12-18)

Rama de Neon creada desde `production` el 2026-12-17 y verificada el 2026-12-18 (T027–T028).
Antes de cada `upgrade` y `downgrade`, en el mismo comando, se comprobó que el host que resolvía
la configuración de la app era el de la rama y no el de producción; la cadena de conexión se pasó
solo como variable de entorno del proceso, nunca escrita. Producción no recibió conexiones.

**3.2 Foto de antes** (revisión `614686bd97d9`). Huella: `md5` de las filas de cada tabla,
ordenadas por `id`, con las columnas que existían antes de migrar.

| Tabla | Filas | Huella |
|---|---|---|
| `product` | 12 | `fbd9f3191eb6e0fb87c0795a365c0a94` |
| `product_variant` | 14 | `de072d6ebfacd0a94f2c50a57cc19d0f` |
| `quote` | 27 | `8b5258d13fd75434cf3b2c47c64754f8` |
| `quote_line` | 22 | `0d3e5924872dc2838885d7203a7cb39c` |

`max(quote.id)` = 27. Nombres reales de las llaves sin nombre, iguales a los que la reversión
restaura (research R3): `product_variant_product_id_fkey`, `quote_line_quote_id_fkey`,
`quote_line_product_id_fkey` y `quote_line_variant_id_fkey`. No hizo falta corregir la migración.

**3.3 y 3.4 Después de aplicar** (revisión `281a92525a72`):

- Conteos y huellas idénticos a 3.2 en las cuatro tablas.
- 0 filas con `business_id` distinto de 1 en cada tabla; 0 cotizaciones con `number <> id`.
- `business`: una fila, `(1, 'Negocio principal', 27)`: `last_quote_number = max(quote.id)`.
- Llaves: `fk_product_business`, `fk_variant_business`, `fk_quote_business` y
  `fk_quote_line_business` → `business(id)` `ON DELETE RESTRICT`; `fk_variant_product_business`,
  `fk_quote_line_product_business` y `fk_quote_line_variant_business` `RESTRICT`;
  `fk_quote_line_quote_business` `CASCADE`.

Dentro de una transacción que se revirtió al final:

| Intento | Resultado |
|---|---|
| `INSERT INTO product` sin `business_id` | `23502`: `null value in column "business_id" of relation "product" violates not-null constraint` |
| `INSERT INTO business (name, last_quote_number) … RETURNING id` | Devuelve **2** (la secuencia se ajustó, research R10) |
| Variante del negocio 2 sobre un producto del negocio 1 | `23503`: `violates foreign key constraint "fk_variant_product_business"` |
| Línea del negocio 2 en una cotización del negocio 1 | `23503`: `violates foreign key constraint "fk_quote_line_quote_business"` |
| Línea de una cotización del negocio 2 con un producto del negocio 1 | `23503`: `violates foreign key constraint "fk_quote_line_product_business"` |
| Línea de una cotización del negocio 2 con una variante del negocio 1 | `23503`: `violates foreign key constraint "fk_quote_line_variant_business"` |
| Controles: las mismas filas dentro de su propio negocio | Aceptadas (el rechazo se debe al cruce, no a otra columna) |

En SQLite el error de una llave foránea no dice cuál falló; aquí cada caso nombra su llave
compuesta.

**3.5 Reversión.**

1. Con dos negocios: `downgrade -1` falla con `RuntimeError: No se puede revertir PED-112: hay 2
   negocios. Revertir quitaría la columna business_id y mezclaría los datos de todos en uno solo.
   Deja un único negocio antes de revertir.` Revisión, columnas, conteos y huellas sin cambios.
2. Con uno: `downgrade -1` termina; no existe `business`, ninguna tabla tiene `business_id`,
   `quote` no tiene `number`; columnas, conteos y huellas iguales a 3.2, y las llaves vuelven con
   sus nombres originales.
3. `upgrade head` otra vez: igual que 3.4.

**3.6 Fallo a mitad.** Con `CREATE INDEX uq_quote_business_number ON product (id)`, el `upgrade`
falla en el paso 5 con `psycopg.errors.DuplicateTable: relation "uq_quote_business_number"
already exists` (en `ALTER TABLE quote ADD CONSTRAINT uq_quote_business_number UNIQUE
(business_id, number)`). La base queda intacta: revisión `614686bd97d9`, sin `business`, sin
`business_id` ni `number`, conteos y huellas iguales a 3.2. Tras `DROP INDEX`, `upgrade head`
deja todo igual que 3.4.

**Corridas que no probaron nada (errores del script de verificación, no de la migración).** Se
dejan aquí porque una verificación que falla por la razón equivocada se parece a una que pasa:

1. La primera corrida de las pruebas de 3.4 reusó las sentencias `INSERT` de las pruebas de
   SQLite, que escriben los booleanos como `0` y `1`. PostgreSQL las rechazó todas por tipo
   (`42804: column "is_active" is of type boolean but expression is of type integer`) antes de
   evaluar ninguna restricción: ningún rechazo de esa corrida decía nada sobre las llaves. Se
   corrigió usando `true`/`false`.
2. En la segunda, la variante cruzada y su control fallaron por `23505` en
   `ux_variant_active_kind_value`: un paso previo del mismo script ya había creado esa variante
   sobre el producto. Era el índice de unicidad, no la llave compuesta. Se corrigió usando otro
   valor de variante; desde entonces falla por `fk_variant_product_business` y el control se
   acepta.

Cada corrida se revirtió entera. Como las secuencias de PostgreSQL no retroceden con un
`ROLLBACK`, esas corridas consumieron los `id` 2 a 4 de `business`; la tabla se recreó en 3.5 y la
corrida limpia volvió a recibir el 2.

## 4. Despliegue

1. Inmediatamente antes de integrar: crear una rama de respaldo de producción en Neon (punto de
   regreso; research R12).
2. Integrar en un momento sin tráfico. Render ejecuta `alembic upgrade head` al arrancar.
3. Comprobar en producción los conteos de 3.4 (solo lectura).
4. Si algo sale mal: `alembic downgrade -1` (solo hay un negocio, así que está permitido) o
   restaurar desde la rama de respaldo.
