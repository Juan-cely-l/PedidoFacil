# Modelo de datos: PED-118 · HU-25

Todas las tablas nuevas llevan `business_id NOT NULL` con llave foránea a `business` (`RESTRICT`) y
`UNIQUE (id, business_id)` como destino de llaves compuestas, igual que en PED-112 (principio
VIII). Todas las migraciones son aditivas ([research](research.md) R11).

## Parte A

### `catalog_link` (nueva): el permiso temporal para pedir en nombre de un chat

| Columna | Tipo | Reglas |
|---|---|---|
| `id` | entero, llave primaria | |
| `business_id` | entero, NOT NULL | FK `business.id` RESTRICT |
| `token_hash` | `CHAR(64)`, NOT NULL | `sha256(token)` en hexadecimal; `UNIQUE`. El token nunca se guarda (R1) |
| `channel` | `VARCHAR(16)`, NOT NULL | `CHECK channel IN ('telegram', 'whatsapp')` |
| `chat_ref` | `VARCHAR(64)`, NOT NULL | El chat al que se responde (id de Telegram o número de WhatsApp). Nunca va a los logs (FR-005) |
| `customer_username` | `VARCHAR(64)`, nula | El @usuario de Telegram, solo para el aviso al dueño |
| `created_at` | fecha y hora con zona, NOT NULL | |
| `expires_at` | fecha y hora con zona, NOT NULL, con índice | `created_at + 23 h` (FR-004) |
| `quote_count` | entero, NOT NULL, `DEFAULT 0` | `CHECK quote_count BETWEEN 0 AND 5` (FR-012) |

**Ciclo de vida**:

1. **Emisión**: cada mensaje del bot que lleva el botón crea un enlace.
2. **Vigencia**: mientras `now < expires_at`, el enlace muestra el catálogo y admite hasta 5
   cotizaciones.
3. **Vencimiento**: el enlace se comporta como inexistente.
4. **Borrado**: la siguiente emisión o apertura de cualquier enlace borra la fila entera (R1). El
   chat y el @usuario solo existen en esta tabla.

### `quote` (cambia)

| Columna | Tipo | Reglas |
|---|---|---|
| `origin` | `VARCHAR(10)`, NOT NULL, `server_default 'mensaje'` | `CHECK origin IN ('mensaje', 'catalogo')` (FR-013) |
| `order_key` | `VARCHAR(32)`, nula | `UNIQUE (business_id, order_key)`. Solo la llevan las del catálogo (FR-011, R5) |
| `catalog_link_id` | entero, nulo, sin llave foránea | El enlace del que salió. Sirve para que `/listo/{order_key}` solo responda con su enlace; no es llave foránea porque el enlace se borra al vencer (R5) |
| `ai_outcome` | sin cambio de tipo | El `CHECK` admite además `not_used`, que es el valor de toda cotización del catálogo (R7) |

Invariantes de una cotización del catálogo: `origin = 'catalogo'`, `ai_outcome = 'not_used'`,
`order_key` no nula, todas las líneas en `lista` con el precio vigente (SC-002) y
`ai_duration_ms` nula.

### En memoria: la selección y el resultado del pedido

- **`CatalogSelection`**: una lista de hasta 30 pares `(item_key, quantity)` con cantidades entre
  1 y 999 (FR-008). Se lee de la consulta `?s=producto[:variante]xcantidad`, y las entradas
  inválidas se descartan.
- **`CatalogOrderResult`**: uno de estos casos.

| Caso | Cuándo | Qué se guarda |
|---|---|---|
| `CatalogQuoteSaved(quote, channel, chat_ref, customer_username)` | Todo cuadra | La cotización, y el contador del enlace sube en 1 |
| `AlreadyPlaced(quote)` | El `order_key` ya existe | Nada nuevo; se responde con la cotización existente |
| `PriceChanged(total)` | El total vigente no es el que vio el cliente | Nada |
| `ItemsUnavailable(labels)` | Algún ítem ya no es cotizable | Nada |
| `LinkLimitReached()` | El enlace ya tiene 5 cotizaciones | Nada |
| `EmptySelection()` | No hay ítems válidos | Nada |

Un enlace vencido o inexistente no llega a este punto: la ruta responde la página de enlace no
válido.

## Parte B

### `catalog_section` (nueva)

| Columna | Tipo | Reglas |
|---|---|---|
| `id`, `business_id` | | Como arriba, con `UNIQUE (id, business_id)` como destino de la llave compuesta de `product` |
| `name` | `VARCHAR(50)`, NOT NULL | Obligatorio y sin espacios sobrantes (FR-019) |
| `name_key` | `VARCHAR(50)`, NOT NULL | `normalize_key(name)`, que también debe caber en 50 (`casefold()` puede alargarla); `UNIQUE (business_id, name_key)` (escenario 6) |
| `position` | entero, NOT NULL | Orden que elige el dueño: 1…n sin huecos dentro del negocio. Sin `UNIQUE`: «Subir» y «Bajar» intercambian dos posiciones en una transacción (research R13) |

Como máximo 20 secciones por negocio (FR-019), comprobado en el servicio.

### `product` (cambia)

- **`section_id`**: entero, nulo.
- **Llave compuesta**: FK `(section_id, business_id)` → `catalog_section (id, business_id)`. Al
  borrar una sección, sus productos pasan a `NULL` por código (escenario 5): `ON DELETE SET NULL`
  pondría en `NULL` también `business_id` (research R13). Con `section_id` nulo la llave no se
  comprueba, así que un producto sin sección siempre es válido.

## Parte C

### `product_photo` (nueva, ADR 0008)

| Columna | Tipo | Reglas |
|---|---|---|
| `id`, `business_id` | | Como arriba |
| `product_id` | entero, NOT NULL | FK `(product_id, business_id)` → `product (id, business_id)`; `UNIQUE (product_id, business_id)`: una foto por producto (FR-016) |
| `photo_key` | `VARCHAR(32)`, NOT NULL | Aleatoria y `UNIQUE`; cambia con cada foto (escenario 2) |
| `media_type` | `VARCHAR(16)`, NOT NULL | `image/webp` |
| `content` | `BYTEA` / `BLOB`, NOT NULL | Ya reducida a 150 KB como máximo y sin metadatos (FR-017) |
| `updated_at` | fecha y hora con zona, NOT NULL | |

Las presentaciones usan la foto de su producto (FR-016). `ProductPhoto` no tiene relación con
`Product`: el catálogo solo lee `product_id` y `photo_key` (ADR 0008, research R14). La foto se
sirve en `/fotos/{business_id}/{photo_key}`, y se busca por las dos (decisión del autor del
2026-12-26). La llave foránea al negocio es `RESTRICT`, como en las demás tablas.
