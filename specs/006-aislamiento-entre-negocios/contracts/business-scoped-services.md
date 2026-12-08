# Contrato: servicios por negocio y puente provisional (PED-112)

Es la interfaz que consumen la web, el bot y la siembra, y la que PED-114 tocará. Firmas en forma
de texto; los cuerpos se escriben en la fase verde.

## Puente provisional (FR-015, research R7)

`app/services/business.py`

```text
provisional_business_id() -> int
```

- Devuelve el negocio sobre el que operan todas las entradas mientras exista un solo negocio.
- Es el **único** lugar de `app/` que conoce el negocio 1, aparte de la migración.
- Lo usan: la dependencia web `BusinessIdDep` (`app/dependencies.py`), `TelegramResponder` (bot)
  y `run_seed` (siembra).
- PED-114 lo reemplaza según la resolución de DA-1. No presupone ninguna.

## Catálogo — `app/services/catalog.py`

| Función | Firma nueva | Si el dato es de otro negocio |
|---|---|---|
| `create_product` | `(session, data, *, business_id)` | — (crea en `business_id`) |
| `list_products` | `(session, *, business_id, include_inactive=False)` | No aparece |
| `get_product` | `(session, product_id, *, business_id)` | `ProductNotFoundError`, igual que si no existiera |
| `add_variant` | `(session, product_id, data, *, business_id)` | `ProductNotFoundError` |
| `list_quotable_items` | `(session, *, business_id)` | No aparece |

La variante se crea con el `business_id` de su producto. La unicidad de nombre se verifica dentro
del negocio (FR-004).

## Cotizaciones — `app/services/quotes.py`

| Función | Firma nueva | Si el dato es de otro negocio |
|---|---|---|
| `quote_message` | `(session, message, *, business_id, extractor, timeout_seconds, today, now)` | — (cotiza con el catálogo de `business_id` y le asigna el siguiente número de ese negocio) |
| `list_quotes` | `(session, *, business_id)` | No aparece |
| `get_quote` | `(session, quote_number, *, business_id)` | `QuoteNotFoundError` |
| `add_line` | `(session, quote_number, data, *, business_id)` | `QuoteNotFoundError`; un ítem de otro negocio → `ItemNotQuotableError` |
| `update_line` | `(session, quote_number, line_id, data, *, business_id)` | Igual que `add_line`; línea de otra cotización → `QuoteLineNotFoundError` |
| `remove_line` | `(session, quote_number, line_id, *, business_id)` | `QuoteNotFoundError` / `QuoteLineNotFoundError` |
| `update_delivery` | `(session, quote_number, data, *, business_id)` | `QuoteNotFoundError` |

`build_lines`, `line_subtotal`, `quote_total`, `pending_count` e `item_key` no cambian: operan
sobre datos ya cargados del negocio. **La IA sigue sin calcular precios ni totales**
(principio V): `quote_message` recibe los ítems cotizables del negocio y el código copia sus
precios, igual que hoy.

## Siembra — `app/services/seed_catalog.py`

| Función | Firma nueva |
|---|---|
| `seed_catalog` | `(session, catalog=DEMO_CATALOG, *, business_id)` |
| `run_seed` | `(engine)`: obtiene el negocio con `provisional_business_id()` |

«Ya existe» se decide dentro del negocio.

## Repositorios

Toda consulta de `app/repositories/catalog.py` y `app/repositories/quotes.py` recibe
`business_id` por nombre y lo incluye en su `where`. Las búsquedas por identificador dejan de usar
`session.get`. Funciones nuevas:

```text
quotes.get_quote_by_number(session, quote_number, *, business_id) -> Quote | None
quotes.next_quote_number(session, *, business_id) -> int   # incremento atómico, sin commit
```

`next_quote_number` incrementa `business.last_quote_number` con **una sola** instrucción
`UPDATE … RETURNING` y **no** confirma: confirma `save_quote` junto con la cotización, en la misma
transacción. Nunca lee y después escribe. La restricción única `(business_id, number)` hace
fallar cualquier camino que no pase por aquí (research R4 y R13).

## Web (rutas)

| Ruta | Antes | Después |
|---|---|---|
| Detalle y acciones de cotización | `/cotizaciones/{quote_id}` | `/cotizaciones/{quote_number}` (misma forma de URL) |
| Catálogo | Sin cambios de URL | Cada ruta recibe `BusinessIdDep` |

Un número o un producto de otro negocio responde **404**, igual que uno inexistente (FR-013). Las
plantillas muestran «Cotización n.º {number}».

## Bot de Telegram

- `/catalogo` y la cotización usan `provisional_business_id()`.
- El aviso al dueño y la respuesta al cliente muestran el número por negocio, y el enlace es
  `/cotizaciones/{number}`.
