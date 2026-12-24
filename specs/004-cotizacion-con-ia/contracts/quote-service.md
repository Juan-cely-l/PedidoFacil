# Contrato: servicio de cotización (lo que usará HU-20)

`app/services/quotes.py`. No importa FastAPI, Starlette, Jinja2 ni `app.config` (RD-1,
research R8). Lo llaman igual el router web y el webhook de Telegram de HU-20.

```text
async quote_message(
    session: Session,
    message: str,
    *,
    extractor: Agent[None, QuoteExtraction] | None,   # None = IA desactivada (R12)
    timeout_seconds: float,                           # 0 < t ≤ 15 (principio V)
    today: date,                                      # día actual en America/Bogota
    now: datetime,                                    # UTC, para created_at
) -> Quote
```

- **Errores de dominio**, que se lanzan **antes** de llamar a la IA:
  - `EmptyMessageError` y `MessageTooLongError`: mensaje vacío o de más de 2000 caracteres.
  - `NothingToQuoteError`: `list_quotable_items` devuelve una lista vacía.
- **Nunca lanza por fallas de la IA**: devuelve siempre un `Quote` guardado en `borrador`, con su
  `ai_outcome` (research R4).
- **Precios**: todos salen de `list_quotable_items(session)`, leído **una vez** por llamada; el
  mismo listado se usa para armar las instrucciones y para validar la salida (R5 y R6).
- **Es la entrada de la web** (PED-117): guarda siempre, aunque el mensaje sea un saludo o no
  traiga pedido. Los canales usan `quote_channel_message`.

Desde PED-112 todas las operaciones reciben además `business_id` por nombre.

## Mensajes de un canal (PED-117, specs/008-mensajes-sin-pedido)

Telegram hoy y WhatsApp después llaman a esta función; la regla vive en el servicio y no en el
adaptador (ADR 0006):

```text
async quote_channel_message(session, message, *, business_id, extractor, timeout_seconds,
                            today, now) -> ChannelResult

ChannelResult = QuoteSaved(quote: Quote) | GreetingOnly() | NoOrder()
```

Orden: mensaje vacío o largo (`EmptyMessageError`, `MessageTooLongError`) → catálogo sin nada
cotizable (`NothingToQuoteError`, también con un saludo) → si `is_greeting(message)`,
`GreetingOnly()` sin consultar la IA → consulta a la IA → si respondió bien sin líneas ni datos
de entrega, `NoOrder()` → en cualquier otro caso, incluida una falla de la IA, `QuoteSaved`.
El número se pide solo al guardar: `GreetingOnly` y `NoOrder` no lo consumen. Ninguno de los dos
es un error. Cada descarte deja un log con el motivo y nada más
(`Mensaje descartado: motivo=saludo` o `motivo=sin_pedido`).

Funciones puras:

```text
is_greeting(text: str) -> bool            # app/services/greetings.py; lista del FR-001
has_delivery_data(quote: Quote) -> bool   # fecha, hora, modalidad, dirección o marcas por revisar
```

`owner_notice` (`app/services/telegram_replies.py`) da el motivo «sin productos, solo datos de
entrega» a una cotización sin líneas con `has_delivery_data`; sin líneas ni datos de entrega
devuelve `None`.

Conversión pura, sin base de datos; la usan `quote_message`, las pruebas del banco y el script de
medición (research R5 y R14):

```text
build_lines(extraction: QuoteExtraction, items: list[QuotableItem]) -> list[LineDraft]
```

Operaciones de edición, síncronas y cada una en su propia transacción:

```text
get_quote(session, quote_id) -> Quote                      # QuoteNotFoundError
list_quotes(session) -> list[Quote]                        # más reciente primero
add_line(session, quote_id, data: LineInput) -> QuoteLine  # ItemNotQuotableError
update_line(session, quote_id, line_id, data: LineInput) -> QuoteLine
remove_line(session, quote_id, line_id) -> None            # QuoteLineNotFoundError
update_delivery(session, quote_id, data: DeliveryInput) -> Quote
quote_total(quote) -> int                                  # suma de subtotales «lista»
pending_count(quote) -> int
```

`app/services/quote_ai.py`, también sin dependencias de la web:

```text
build_quote_agent(*, provider: Literal["fake","gemini"], api_key: str | None,
                  model_name: str, fallback_model_name: str | None,
                  timeout_seconds: float) -> Agent[None, QuoteExtraction] | None
render_catalog_prompt(items: list[QuotableItem], message: str) -> str  # sin precios
resolve_delivery_date(expr: DateExpression | None, today: date) -> tuple[date | None, bool]
resolve_delivery_time(expr: str | None) -> tuple[time | None, bool]   # research R7b
```

## Cotizaciones del catálogo (PED-118, specs/007-catalogo-con-fotos)

Desde PED-118 una cotización también puede llegar por el catálogo, sin la IA
(`app/services/catalog_orders.py`, [contrato](../../007-catalogo-con-fotos/contracts/catalog-links.md)).
`quote_message` y `quote_channel_message` no cambian. Lo nuevo en `Quote`:

| Campo | Mensaje (web o canal) | Catálogo |
|---|---|---|
| `origin` | `mensaje` (por defecto, también para las cotizaciones anteriores) | `catalogo` |
| `ai_outcome` | `ok`, `timeout`, `provider_error`, `invalid_output` o `disabled` | `not_used`: la IA no se consultó |
| `order_key` | nula | 22 caracteres de `secrets.token_urlsafe(16)`, con `UNIQUE (business_id, order_key)`: un mismo «Pedir cotización» guarda una sola cotización |
| `catalog_link_id` | nulo | El enlace del que salió, sin llave foránea (el enlace se borra al vencer) |

- **`ai_failed(quote)`** (`app/services/telegram_replies.py`) es verdadero solo si la IA se consultó
  y no respondió bien: `not_used` no es una falla. Con `not_used` nunca aparece el aviso de que
  la IA falló: ni al cliente, ni en el aviso al dueño, ni en el detalle de la web (research R7 de
  la 007).
- Una cotización del catálogo tiene todas sus líneas `lista`, con la etiqueta y el precio del
  catálogo vigente, y nunca líneas por revisar (SC-002 de la 007).
- Una fecha de entrega anterior a hoy en Colombia queda con `delivery_date_needs_review`, como
  la regla de `resolve_delivery_date` para la IA.
