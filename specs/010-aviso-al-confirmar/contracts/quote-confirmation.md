# Contrato: confirmar una cotización y avisar al cliente

Partes B (servicio, ruta y página) y A (captura del chat). Las decisiones y su motivo están en
[research.md](../research.md); los campos, en [data-model.md](../data-model.md).

## Servicio `app/services/confirmations.py` (parte B)

No importa FastAPI, Starlette, Jinja2, `app.config` ni `app.db`: la web hoy y la API móvil
después lo llaman igual (ADR 0006 y 0007). La prueba de frontera lo incluye.

```python
class Blocker(StrEnum):
    SIN_PRODUCTOS = "sin_productos"
    LINEAS_POR_REVISAR = "lineas_por_revisar"
    FECHA_POR_CONFIRMAR = "fecha_por_confirmar"
    HORA_POR_CONFIRMAR = "hora_por_confirmar"
    MODALIDAD_POR_CONFIRMAR = "modalidad_por_confirmar"

def confirmation_blockers(quote: Quote) -> list[Blocker]: ...   # pura; vacía = se puede confirmar
def confirmation_text(quote: Quote) -> str: ...                 # pura; solo datos guardados

@dataclass(frozen=True)
class Confirmed:        quote: Quote   # esta petición confirmó (y envió, si había a quién)
@dataclass(frozen=True)
class AlreadyConfirmed: quote: Quote   # otra petición confirmó antes: no se envía nada
@dataclass(frozen=True)
class NotReady:         quote: Quote; blockers: list[Blocker]

async def confirm_quote(
    session: Session,
    quote_number: int,
    *,
    business_id: int,
    senders: Mapping[str, ChannelSender],
    now: datetime.datetime,
) -> Confirmed | AlreadyConfirmed | NotReady: ...   # QuoteNotFoundError si no existe
```

Garantías:

1. **Como máximo un envío por cotización** (FR-005, SC-002): solo la petición cuyo `UPDATE`
   condicional devuelve la fila llama a `send_text`.
2. **Ninguna transacción abierta durante el envío**: la transacción 1 confirma antes de llamar al
   canal.
3. **`sin_destinatario` no llama a ningún canal.**
4. **Errores del canal**: `httpx2.HTTPError` o la falta de sender terminan en `fallido` con el
   código de research R5. Cualquier otra excepción se propaga y deja el aviso `pendiente`.
5. **Resultado**: `enviado` o `fallido` + `notice_error`, con `chat_ref = NULL`, en la
   transacción 2. Si esa transacción falla, el aviso queda `pendiente` y se registra el tipo de
   error.
6. **Registros**: número de cotización, negocio, estado del aviso y código de error. Nunca el
   texto, el `chat_ref` ni el usuario.

## Captura del chat (parte A)

```python
@dataclass(frozen=True)
class ChatContact:
    channel: Channel
    chat_ref: str
    customer_username: str | None

async def quote_channel_message(session, message, *, business_id, contact: ChatContact,
                                extractor, timeout_seconds, today, now) -> ChannelResult
```

| Camino | Guarda `channel`, `chat_ref` y `customer_username` |
|---|---|
| `origin=catalogo` (`place_catalog_order`) | Sí, copiados del `CatalogLink` |
| `origin=mensaje` que guarda cotización (`QuoteSaved`) | Sí, del `ChatContact` que arma el webhook |
| Saludo (`GreetingOnly`) o mensaje sin pedido (`NoOrder`) | No guarda nada |
| Web (`quote_message`) | No: los tres quedan nulos |

## Guarda de edición (parte B)

`add_line`, `update_line`, `remove_line` y `update_delivery` lanzan `QuoteConfirmedError`, sin
escribir nada, si la cotización ya no está en `borrador` (research R6).

## Rutas (parte B)

Exigen la sesión del dueño (dependencia global `require_owner`), como todas las de la gestión.

| Método y ruta | Respuestas |
|---|---|
| `POST /cotizaciones/{número}/confirmar` | `303` al detalle si confirmó o si ya estaba confirmada; `409` con el detalle y lo que falta si no está lista; `404` si no existe en el negocio. Si el canal lanza un error que no es de `httpx2` (un error de programación), la cotización ya quedó confirmada y la respuesta es `500`; al recargar, la página muestra «Confirmada» con el aviso `pendiente` (FR-005) |
| `POST /cotizaciones/{número}/lineas`, `…/lineas/{id}`, `…/lineas/{id}/eliminar`, `…/entrega` sobre una confirmada | `409` con «Esta cotización ya está confirmada y no se puede cambiar»; nada cambia |

## Página de detalle

**Borrador lista**: un formulario `POST …/confirmar` con el botón «Confirmar pedido», debajo de la
entrega.

**Borrador incompleta**: sin botón, con «Para confirmar el pedido falta:» y una lista:

| `Blocker` | Texto |
|---|---|
| `sin_productos` | «Agregar al menos un producto» |
| `lineas_por_revisar` | «Revisar las líneas marcadas «Por revisar»» |
| `fecha_por_confirmar` | «Confirmar la fecha de entrega» |
| `hora_por_confirmar` | «Confirmar la hora de entrega» |
| `modalidad_por_confirmar` | «Confirmar la modalidad de entrega» |

**Confirmada**: estado «Confirmada», «Confirmada el dd/mm/aaaa HH:MM» (hora de Colombia, filtro
`colombia`) y, sin formularios de edición, «Agregar producto» ni «Corregir la entrega», un texto
según el aviso. `{canal}` es «Telegram» o «WhatsApp» (`CHANNEL_LABELS` de la página del
catálogo):

| `notice_status` | Con usuario | Sin usuario |
|---|---|---|
| `enviado` | «Le enviamos el resumen al cliente por {canal}.» | Igual |
| `fallido` | «El resumen no le llegó al cliente. Escríbele a @usuario.» y el motivo, abajo | «El resumen no le llegó al cliente, y no tenemos su usuario de {canal}.» y el motivo |
| `pendiente` | «No sabemos si le llegó el resumen al cliente. Escríbele a @usuario para confirmar.» | «No sabemos si le llegó el resumen al cliente, y no tenemos su usuario de {canal}.» |
| `sin_destinatario` | «Esta cotización no llegó por un chat: no hay a quién avisar.» | Igual |

Motivo del `fallido`, en una línea aparte:

| `notice_error` | Texto |
|---|---|
| `bloqueado` | «El cliente bloqueó el bot.» |
| `tiempo_agotado` | «{canal} no respondió a tiempo; puede que sí le haya llegado.» |
| `red` | «No pudimos conectarnos con {canal}.» |
| `canal_no_disponible` | «El envío por {canal} no está activo.» |
| `otro` | «{canal} rechazó el mensaje.» |

Sin `channel` (borrado a los 30 días), `{canal}` se omite: «…y no tenemos su usuario.».

## Lista

`GET /cotizaciones` muestra «Borrador» o «Confirmada» en cada fila (ya lo hace con
`status | capitalize`; una prueba lo fija).

## Texto del aviso al cliente

Ver [research.md](../research.md) R7: encabezado, líneas guardadas con cantidad, precio unitario
y subtotal, total, la entrega solo con lo indicado, y el cierre «Si quieres cambiar algo,
escríbenos aquí los productos y las cantidades.».
