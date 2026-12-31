# Modelo de datos: PED-90 · HU-16 Aviso al cliente al confirmar

**Fecha**: 2026-12-30 | **Investigación**: [research.md](research.md) R1, R2, R3 y R8

Ninguna tabla nueva. La tabla `quote` gana un estado y seis columnas anulables, en una sola
migración de la parte A: `migrations/versions/20261230_c3d8e1f4a6b0_aviso_al_confirmar.py`, que
revisa a `b7c41e9d2a50`.

## `QuoteStatus` (`app/models/quote.py`)

| Valor | Significado |
|---|---|
| `borrador` | Se puede editar. Es el estado de toda cotización al crearse y de todas las que ya existen |
| `confirmada` | **Nuevo.** El dueño la confirmó. No se puede editar (FR-007) y no vuelve a `borrador` |

## `NoticeStatus` y `NoticeError` (nuevos, `app/models/quote.py`)

| `NoticeStatus` | Cuándo |
|---|---|
| `sin_destinatario` | Se confirmó sin chat guardado: creada en la web, anterior a PED-90 o con el contacto ya borrado a los 30 días. No es un fallo |
| `pendiente` | Se confirmó con chat y el resultado del envío todavía no se guarda. Si se queda así, es «No sabemos si le llegó» |
| `enviado` | El canal aceptó todas las partes del aviso |
| `fallido` | El canal rechazó o no respondió; `notice_error` dice por qué |

`NoticeError`: `bloqueado`, `tiempo_agotado`, `red`, `canal_no_disponible`, `otro`. Qué produce
cada uno está en [research.md](research.md) R5.

## Columnas nuevas de `quote`

| Columna | Tipo | Nula | Se escribe | Se borra |
|---|---|---|---|---|
| `confirmed_at` | `DateTime(timezone=True)` | Sí | Al confirmar (transacción 1) | Nunca |
| `channel` | `VARCHAR(16)` (como `catalog_link.channel`) | Sí | Al crear por un canal (`origin=catalogo` o `mensaje`) | A los 30 días de creada |
| `chat_ref` | `VARCHAR(64)` (`CHAT_REF_MAX_LENGTH`) | Sí | Al crear por un canal | Al guardar el resultado del envío (transacción 2), o a los 30 días |
| `customer_username` | `VARCHAR(64)` (`USERNAME_MAX_LENGTH`) | Sí | Al crear por un canal, si el cliente tiene usuario | A los 30 días (D5) |
| `notice_status` | `VARCHAR(16)` | Sí | Al confirmar (`pendiente` o `sin_destinatario`); después, `enviado` o `fallido` | Nunca |
| `notice_error` | `VARCHAR(20)` | Sí | Con `fallido`: un código de `NoticeError`, nunca el texto de una excepción | Nunca |

Una cotización creada en la web deja `channel`, `chat_ref` y `customer_username` nulos. También
las anteriores a esta migración, que quedan en `borrador` con las seis columnas nulas.

## Restricciones (CHECK)

| Nombre | Expresión | Por qué |
|---|---|---|
| `ck_quote_status` (reemplaza la actual) | `status IN ('borrador', 'confirmada')` | FR-001 |
| `ck_quote_notice_status` | `notice_status IS NULL OR notice_status IN ('sin_destinatario', 'pendiente', 'enviado', 'fallido')` | FR-006 |
| `ck_quote_notice_error` | `notice_error IS NULL OR notice_error IN ('bloqueado', 'tiempo_agotado', 'red', 'canal_no_disponible', 'otro')` | Un código cerrado, nunca el texto de la excepción |
| `ck_quote_channel` | `channel IS NULL OR channel IN ('telegram', 'whatsapp')` | Los valores de `Channel` |
| `ck_quote_confirmation` | `(status = 'borrador' AND confirmed_at IS NULL AND notice_status IS NULL) OR (status = 'confirmada' AND confirmed_at IS NOT NULL AND notice_status IS NOT NULL)` | Borrador sin confirmación; confirmada con fecha y aviso |
| `ck_quote_chat_channel` | `chat_ref IS NULL OR channel IS NOT NULL` | Un chat sin canal no se puede usar |
| `ck_quote_notice_error_failed` | `(notice_status = 'fallido' AND notice_error IS NOT NULL) OR ((notice_status IS NULL OR notice_status <> 'fallido') AND notice_error IS NULL)` (la misma en SQLite y PostgreSQL) | El código de error va si y solo si falló. Es más estricta que «error ⇒ fallido»: un `fallido` sin código tampoco entra |

Las expresiones se arman con `_sql_values(...)` de los `StrEnum`, como los CHECK que ya existen
(`app/models/quote.py:80-94`), para que el modelo y la base no se separen.

## Transiciones

```text
                    confirmar (FR-002 se cumple; UPDATE condicional)
   borrador ───────────────────────────────────────────────────────▶ confirmada
      │                                                                 │
      │ sin chat_ref                                       con chat_ref │
      ▼                                                                 ▼
 notice_status = sin_destinatario                        notice_status = pendiente
                                                                        │ envío
                                         ┌──────────────────────────────┴───────────┐
                                         ▼                                          ▼
                          enviado (chat_ref = NULL)          fallido + notice_error (chat_ref = NULL)

 Si la transacción 2 falla o el proceso cae: se queda en pendiente («No sabemos si le llegó»).
```

- `confirmada` no tiene salida en esta historia (cancelar es D3, fuera de alcance).
- `pendiente → enviado | fallido` exige `notice_status = 'pendiente'` en el `WHERE`: un resultado
  nunca pisa otro.

## Limpieza de los 30 días (parte C)

`UPDATE quote SET channel = NULL, chat_ref = NULL, customer_username = NULL WHERE created_at <=
:now - 30 días AND (alguno de los tres no es nulo)`. De todos los negocios y en cualquier estado.
Deja intactos `notice_status`, `notice_error` y `confirmed_at`. Cumple `ck_quote_chat_channel`
porque borra el chat y el canal juntos.

## Reversión

1. `UPDATE quote SET status = 'borrador', confirmed_at = NULL, notice_status = NULL,
   notice_error = NULL WHERE status = 'confirmada'`. Deja cada fila válida para los CHECK que
   todavía existen (`ck_quote_confirmation` y `ck_quote_notice_error_failed`) y para el
   `ck_quote_status` anterior. Pierde información, y el docstring de la migración lo dice.
2. En un `batch_alter_table("quote")`: borra los seis CHECK nuevos, devuelve `ck_quote_status` a
   `status IN ('borrador')` y borra las seis columnas.

La prueba de reversión parte de una cotización confirmada con el aviso `fallido`.

## Aislamiento (principio VIII)

Las columnas nuevas viven en `quote`, que ya tiene `business_id`, su llave hacia `business` y
`uq_quote_id_business`. La actualización condicional y la guarda de edición filtran por
`business_id`, y las subconsultas de líneas también. La limpieza de todos los negocios necesitará
una política o un rol propios cuando llegue RLS con PED-114 ([research.md](research.md) R8).
