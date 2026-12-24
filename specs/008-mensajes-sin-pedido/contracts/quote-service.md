# Contrato: servicio de cotización, cambios de PED-117

Amplía [specs/004-cotizacion-con-ia/contracts/quote-service.md](../../004-cotizacion-con-ia/contracts/quote-service.md).
Al cerrar la historia, ese contrato se actualiza con lo que sigue.

## Sin cambios: la web

```text
async quote_message(session, message, *, business_id, extractor, timeout_seconds,
                    today, now) -> Quote
```

Siempre guarda, aunque el mensaje sea un saludo o no traiga pedido (FR-006). Mismos errores de
dominio que hoy.

## Nuevo: los canales (Telegram hoy, WhatsApp después)

```text
async quote_channel_message(session, message, *, business_id, extractor, timeout_seconds,
                            today, now) -> ChannelResult

ChannelResult = QuoteSaved(quote: Quote) | GreetingOnly() | NoOrder()
```

Orden ([research](../research.md) R4):

1. `EmptyMessageError` / `MessageTooLongError`, antes de todo.
2. `NothingToQuoteError` si el catálogo no tiene nada cotizable, también con un saludo.
3. `GreetingOnly()` si `is_greeting(message)`: sin IA, sin guardar y sin número.
4. Consulta a la IA. Si falla, tarda o está desactivada → se guarda (`QuoteSaved`).
5. `NoOrder()` si la IA respondió bien, sin líneas y sin datos de entrega: sin guardar y sin
   número.
6. En cualquier otro caso, `QuoteSaved(quote)`. El número se pide solo aquí.

No lanza por fallas de la IA. `GreetingOnly` y `NoOrder` no son errores.

## Nuevo: funciones puras

```text
is_greeting(text: str) -> bool            # app/services/greetings.py (FR-001)
has_delivery_data(quote: Quote) -> bool   # app/services/quotes.py (FR-007)
```

## Cambia: aviso al dueño (`app/services/telegram_replies.py`)

```text
owner_notice(quote, base_url, *, customer_username) -> str | None
```

| Cotización | Motivo en el aviso |
|---|---|
| La IA no respondió bien | «la IA no pudo procesarla» (sin cambios) |
| IA bien, sin líneas, con datos de entrega | «sin productos, solo datos de entrega» (**nuevo**, escenario 5) |
| IA bien, sin líneas ni datos de entrega | `None`, sin aviso (sin cambios; desde el canal ya no ocurre) |
| IA bien, con líneas por revisar | «N línea(s) por revisar» (sin cambios) |
| IA bien, todas listas | sin motivo (sin cambios) |

## Adaptador de Telegram (`app/routers/telegram.py`)

Llama a `quote_channel_message` y elige el texto según el caso, sin volver a analizar el mensaje
(FR-008):

| Resultado | Al cliente | Aviso al dueño |
|---|---|---|
| `QuoteSaved(quote)` | `quote_reply(quote, items)` | `owner_notice(quote, ...)` |
| `GreetingOnly()` | `start_text()` (la bienvenida) | no |
| `NoOrder()` | `NO_ORDER_TEXT` (la guía para pedir) | no |

## Cambia con PED-118: textos sin comandos y el botón «Ver catálogo»

Desde PED-118 ([especificación 007](../../007-catalogo-con-fotos/spec.md), FR-001, research R10)
ningún texto al cliente menciona un comando. El adaptador adjunta el botón «Ver catálogo», con un
enlace nuevo para ese chat (`issue_link`), y envía todo por `app.state.channel_senders["telegram"]`:

| Caso | Texto | Botón |
|---|---|---|
| Saludo o `/start` y comandos desconocidos | `start_text(has_catalog=True)` | sí |
| Mensaje sin pedido, o solo datos de entrega | `NO_ORDER_TEXT` | sí |
| `/catalogo` | `catalog_text(items)` | sí |
| Cotización en la que nada se reconoció | `quote_reply(quote, items)` | sí, en la última parte |
| La IA falló, tardó o está desactivada | `REVIEW_TEXT`, que invita a elegir en el catálogo para una cotización exacta (decisión del autor del 2026-12-24) | sí |
| Cotización con alguna línea lista | `quote_reply(quote, items)`, igual que antes (FR-014) | no |
| Catálogo vacío | `EMPTY_CATALOG_TEXT`, o `start_text(has_catalog=False)` para `/start` | no, y no se emite enlace |
| Aviso al dueño | `owner_notice(...)` | nunca |

El botón es `web_app` en un chat privado con una URL `https`, y `url` en los demás casos
(`TelegramSender`, research R2 de la 007).
