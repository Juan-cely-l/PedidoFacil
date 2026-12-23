# Modelo de datos: PED-112 · HU-23 Aislamiento entre negocios

Cambios sobre las tablas de `specs/002-catalogo-productos` y `specs/004-cotizacion-con-ia`. Todo
nombre de restricción nuevo es explícito (research R3).

## Tabla nueva: `business`

Modelo `Business` en `app/models/business.py`.

| Columna | Tipo | Nulo | Regla |
|---|---|---|---|
| `id` | entero, PK | no | El negocio actual es el 1 (lo crea la migración) |
| `name` | texto ≤ 100 | no | Nombre del negocio. El 1 se llama «Negocio principal» (provisional: se cambiará cuando exista el alta de negocios) |
| `last_quote_number` | entero | no | Último número de cotización asignado; empieza en 0. `CHECK (last_quote_number >= 0)` (`ck_business_last_quote_number`) |

Sin borrado: ninguna ruta borra negocios, y las cuatro llaves que lo refieren (`fk_product_business`, `fk_variant_business`, `fk_quote_business`, `fk_quote_line_business`) son `RESTRICT` al borrar.
Motivo: eliminar los datos de un negocio debe ser una operación deliberada, no el efecto colateral de borrar una fila de `business`. Con `CASCADE`, un `DELETE` equivocado se llevaría el catálogo y las cotizaciones de un negocio entero sin aviso; con `RESTRICT`, la base lo rechaza mientras queden datos.

## Columnas nuevas en las tablas existentes

| Tabla | Columna | Tipo | Nulo | Llave foránea simple |
|---|---|---|---|---|
| `product` | `business_id` | entero | no | `fk_product_business` → `business.id` RESTRICT |
| `product_variant` | `business_id` | entero | no | `fk_variant_business` → `business.id` RESTRICT |
| `quote` | `business_id` | entero | no | `fk_quote_business` → `business.id` RESTRICT |
| `quote` | `number` | entero | no | — |
| `quote_line` | `business_id` | entero | no | `fk_quote_line_business` → `business.id` RESTRICT |

## Restricciones únicas nuevas

| Tabla | Nombre | Columnas | Para qué |
|---|---|---|---|
| `product` | `uq_product_id_business` | `(id, business_id)` | Destino de las llaves compuestas |
| `product_variant` | `uq_variant_id_business` | `(id, business_id)` | Destino de las llaves compuestas |
| `quote` | `uq_quote_id_business` | `(id, business_id)` | Destino de las llaves compuestas |
| `quote` | `uq_quote_business_number` | `(business_id, number)` | Número único por negocio (FR-005) |

## Llaves foráneas compuestas (FR-003, research R1)

Reemplazan a las llaves simples sin nombre de hoy.

| Tabla | Nombre | Columnas → destino | Al borrar | Reemplaza a |
|---|---|---|---|---|
| `product_variant` | `fk_variant_product_business` | `(product_id, business_id)` → `product (id, business_id)` | RESTRICT | `product_id → product.id` |
| `quote_line` | `fk_quote_line_quote_business` | `(quote_id, business_id)` → `quote (id, business_id)` | CASCADE | `quote_id → quote.id` |
| `quote_line` | `fk_quote_line_product_business` | `(product_id, business_id)` → `product (id, business_id)` | RESTRICT | `product_id → product.id` |
| `quote_line` | `fk_quote_line_variant_business` | `(variant_id, business_id)` → `product_variant (id, business_id)` | RESTRICT | `variant_id → product_variant.id` |

`product_id` y `variant_id` de `quote_line` siguen siendo opcionales: con alguno nulo la llave
compuesta no se verifica (`MATCH SIMPLE`), y la línea «Por revisar» sin ítem sigue siendo válida.

## Índices que cambian

| Tabla | Antes | Después |
|---|---|---|
| `product` | `ux_product_active_name (name_key) WHERE is_active` | `ux_product_active_name (business_id, name_key) WHERE is_active` (FR-004) |
| `product_variant` | `ux_variant_active_kind_value (product_id, kind, value_key) WHERE is_active` | Sin cambio: `product_id` ya identifica un producto de un solo negocio |
| `quote` | `ix_quote_created_at (created_at)` | Sin cambio |

No se agregan índices sobre `business_id` más allá de los que traen las restricciones: con los
volúmenes actuales no hacen falta, y PED-114 revisará los planes de consulta con RLS.

## Reglas que pasan de código a base

| Regla | Dónde vive |
|---|---|
| Toda fila tiene negocio, y el negocio existe | `NOT NULL` + llave simple a `business` |
| Variante y producto del mismo negocio | `fk_variant_product_business` |
| Línea y cotización del mismo negocio | `fk_quote_line_quote_business` |
| Línea e ítem del mismo negocio | `fk_quote_line_product_business`, `fk_quote_line_variant_business` |
| Nombre activo único dentro del negocio | `ux_product_active_name` |
| Número de cotización único dentro del negocio | `uq_quote_business_number` |

El código sigue filtrando por negocio en cada consulta (FR-011, FR-012), pero ya no es quien
impide las referencias cruzadas.

## Datos existentes al migrar

| Dato | Valor tras la migración |
|---|---|
| `business` | Una fila: `id = 1`, `name = 'Negocio principal'` (provisional), `last_quote_number = max(quote.id)` o 0 |
| `business_id` de las cuatro tablas | 1 en todas las filas |
| `quote.number` | Igual a `quote.id` (los enlaces ya enviados siguen valiendo) |

## Modelos SQLModel

- `Business` (nuevo, `app/models/business.py`), registrado en `app/models/__init__.py` para que
  Alembic y `create_all` lo vean.
- `Product`, `ProductVariant`, `Quote`, `QuoteLine`: `business_id: int` con su llave simple, y
  las compuestas como `ForeignKeyConstraint` con nombre en `__table_args__`. En `ProductVariant` y
  `QuoteLine`, `product_id`, `quote_id` y `variant_id` dejan de declarar `foreign_key=` en el
  `Field`: la llave la declara la restricción compuesta.
- Las relaciones `Product.variants` y `Quote.lines` siguen igual; SQLAlchemy toma la llave
  compuesta como condición de unión. Si emite advertencias de columnas superpuestas, se resuelven
  con `foreign_keys`/`overlaps` explícitos en la fase verde (riesgo en plan.md).
