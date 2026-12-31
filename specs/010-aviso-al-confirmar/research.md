# Investigación: PED-90 · HU-16 Aviso al cliente al confirmar

**Fecha**: 2026-12-30 | **Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md)

Cada decisión cita el código que la motiva, con archivo y línea en `main` (4dfa2eb). Las
afirmaciones sobre Telegram llevan URL y fecha de consulta.

## R0. Punto de partida: lo que hay hoy

| Tema | Código | Lo que importa para PED-90 |
|---|---|---|
| Estado de la cotización | `app/models/quote.py:33-36` | `QuoteStatus` solo tiene `BORRADOR`. Su docstring ya anuncia que HU-16 suma estados |
| CHECK del estado | `app/models/quote.py:88`; `migrations/versions/20261121_614686bd97d9_crear_tablas_de_cotizaciones.py:47` | `ck_quote_status` es `status IN ('borrador')` |
| Columna `status` | `app/models/quote.py:109` | `max_length=12`: `confirmada` (10 caracteres) cabe sin ampliar la columna |
| Marcas «Por confirmar» | `app/models/quote.py:118,120,122`; `app/templates/quotes/detail.html:115,120,125` | `delivery_date_needs_review`, `delivery_time_needs_review` y `delivery_mode_needs_review` |
| Canal y largos | `app/models/catalog_link.py:14-15,19-23,49-51` | `Channel` (`telegram`, `whatsapp`); `CHAT_REF_MAX_LENGTH = 64`, `USERNAME_MAX_LENGTH = 64`; `channel` es `VARCHAR(16)` |
| Cotización del catálogo | `app/services/catalog_orders.py:510-541` (`_new_quote`), `:494` | Se crea con el `CatalogLink` en la mano, pero no copia `channel`, `chat_ref` ni `customer_username`; solo los devuelve en `CatalogQuoteSaved` para enviar el resumen |
| Cotización por mensaje | `app/services/quotes.py:210-237` (`quote_channel_message`), `:291-345` (`_save_quote`) | Ninguna de las dos recibe el chat. `_save_quote` es el único lugar que pide el número y guarda, para la web y el canal |
| Webhook | `app/routers/telegram.py:149` y `:181` | `_quote(message.text, message.username)`: el `chat_id` se queda en `_Message` (`:96-102`) y no llega al servicio |
| Saludos y mensajes sin pedido | `app/services/quotes.py:227-234` | `GreetingOnly` y `NoOrder` no guardan nada (PED-117) |
| Rutas de edición | `app/routers/quotes.py:242-272` (agregar), `:275-314` (corregir), `:338-357` (eliminar), `:360-395` (entrega) | Todas leen la cotización y escriben con el ORM, sin mirar el estado |
| Escrituras de edición | `app/services/quotes.py:435-494`; `app/repositories/quotes.py:10-15,58-69` | Leer y después escribir (`save_line`, `delete_line`, `save_quote`), cada una con su `commit` |
| Escritura atómica existente | `app/repositories/quotes.py:18-36` (`next_quote_number`); `app/repositories/catalog_links.py:37-54` (`claim_quote_slot`) | El patrón `UPDATE … WHERE … RETURNING` que PED-90 reutiliza |
| Canal | `app/services/channels.py:15-26,29-37` | `ChannelSender.send_text(chat_ref, text)`; `TelegramSender` convierte `chat_ref` a `int` |
| Cliente de la Bot API | `app/services/telegram.py:11,35-39` | Tope de 10 s; `raise_for_status()`: los errores llegan como `httpx2.HTTPStatusError`, `httpx2.TimeoutException` u otro `httpx2.TransportError` |
| Envío del resumen del catálogo | `app/routers/catalog_page.py:343-368` | Ya sale por `senders[channel]` y registra solo el tipo de error |
| Resumen del catálogo | `app/services/telegram_replies.py:103-114` | Termina con `DONE_TEXT` (`:23`): «te escribirá para confirmarla», que es falso después de confirmar |
| Formato de pesos | `app/services/telegram_replies.py:32-34` (`pesos`); `app/templating.py:14-19` (`cop`) | Mismo formato «$ 45.000» |
| Enlaces vencidos | `app/services/catalog_links.py:49,73,80-84`; docstring `:5-7` | Se borran al emitir y al abrir. `purge_expired_links` no tiene llamador. El docstring dice «Nunca al arrancar» |
| Arranque | `app/main.py:77-85` | `_lifespan` solo siembra, y únicamente con `SEED_DEMO_CATALOG` |
| Prueba del arranque | `tests/integration/test_seed_on_startup.py:41-69` | `test_sin_la_variable_el_arranque_no_toca_la_base_ni_registra_nada`: cero sentencias y cero transacciones al arrancar |
| CHECK cambiado en SQLite | `migrations/versions/20261223_5d0c3e7a9b21_catalogo_por_enlace.py:56-67,77-84` | `batch_alter_table("quote")` con `drop_constraint(..., type_="check")` y `create_check_constraint` |
| Última migración | `migrations/versions/20261226_b7c41e9d2a50_fotos_de_productos.py:20-21` | `b7c41e9d2a50`: la nueva la revisa |

## R1. Modelo de datos: una sola migración con todo (parte A)

- **Decisión**: `QuoteStatus.CONFIRMADA = "confirmada"` y seis columnas anulables en `quote`:
  `confirmed_at` (`DateTime(timezone=True)`), `channel` (`VARCHAR(16)`, como
  `catalog_link.channel`), `chat_ref` (`VARCHAR(64)`), `customer_username` (`VARCHAR(64)`),
  `notice_status` (`VARCHAR(16)`) y `notice_error` (`VARCHAR(20)`). Siete CHECK con nombre
  `ck_quote_…` (detalle en [data-model.md](data-model.md)). Todo en una migración,
  `c3d8e1f4a6b0`, que revisa a `b7c41e9d2a50`, con `batch_alter_table("quote")` como
  `5d0c3e7a9b21`.
- **Motivo**: la parte B no migra. Así hay un solo respaldo de Neon y un solo despliegue con
  migración. Las columnas anulables y sin `server_default` no reescriben datos. Las cotizaciones
  que ya existen quedan en `borrador` con todo nulo: no tienen a quién avisar (escenario 4), y si
  el dueño confirma una, el aviso queda `sin_destinatario`.
- **`notice_error` es un código de la lista cerrada de R5**, nunca el texto de la excepción: un
  CHECK lo impone. `canal_no_disponible`, el más largo, tiene 19 caracteres.
- **Reversión**: borra las columnas y los CHECK nuevos, y antes pasa a `borrador` las
  cotizaciones confirmadas (`UPDATE quote SET status = 'borrador' WHERE status = 'confirmada'`),
  porque el CHECK anterior no admite `confirmada`. Pierde información, como la reversión de
  `5d0c3e7a9b21`, y su docstring lo dice.
- **Descartado**:
  - Una tabla `quote_notice` aparte. Hay un solo aviso por cotización, y la página y la lista
    leen el estado de la misma fila. Una tabla más necesitaría su `business_id`, su llave
    compuesta y sus políticas de RLS, sin nada a cambio (principio IV).
  - Dos migraciones, una por parte: dos respaldos y dos despliegues con migración.

## R2. Captura del chat al crear la cotización (FR-004, D2)

- **Decisión**: un valor `ChatContact(channel, chat_ref, customer_username)` (dataclass congelada
  en `app/services/quotes.py`) que los servicios reciben y guardan:
  - `origin=catalogo`: `_new_quote` (`app/services/catalog_orders.py:510`) copia los tres campos
    del `CatalogLink`, que ya tiene en la mano.
  - `origin=mensaje`: `quote_channel_message` recibe `contact: ChatContact` por nombre y lo pasa
    a `_save_quote`. El webhook pasa `_Message` entero a `_quote` en lugar de
    `(text, username)` (`app/routers/telegram.py:149,181`) y arma el contacto con
    `Channel.TELEGRAM` y `str(chat_id)`. El adaptador solo traduce el mensaje de Telegram: la
    regla de qué se guarda vive en el servicio (ADR 0006).
  - Web: `quote_message` no recibe contacto y no guarda nada.
  - `GreetingOnly` y `NoOrder` salen antes de `_save_quote` (`app/services/quotes.py:227-234`):
    no guardan nada, tampoco el chat.
- **Grupos**: en un grupo, `chat_id` es el del grupo. El bot ya responde ahí la cotización
  (`app/routers/telegram.py:151`) y el enlace del catálogo también se emite con ese chat
  (`:170-177`), así que el aviso va al mismo lugar donde el cliente pidió.
- **Descartado**: leer el chat del `CatalogLink` al confirmar. El enlace se borra a las 23 horas
  (spec 007, FR-004), y la cotización por mensaje no tiene enlace (D1).

## R3. Confirmar: actualización condicional y dos transacciones (FR-001, FR-002, FR-005)

- **Decisión**: `confirm_quote(session, quote_number, *, business_id, senders, now)` en un
  servicio nuevo, `app/services/confirmations.py`, que no importa FastAPI, Starlette, Jinja2,
  `app.config` ni `app.db` (la prueba de frontera `tests/unit/test_service_boundary.py` se amplía
  con él). Devuelve `Confirmed(quote)`, `AlreadyConfirmed(quote)` o `NotReady(quote, blockers)`, y
  lanza `QuoteNotFoundError` si no existe en el negocio.
- **Transacción 1 (confirmar)**: una sola sentencia, sin lectura previa que decida:

  ```sql
  UPDATE quote
     SET status = 'confirmada',
         confirmed_at = :now,
         notice_status = CASE WHEN chat_ref IS NOT NULL THEN 'pendiente'
                              ELSE 'sin_destinatario' END
   WHERE business_id = :business_id
     AND number = :quote_number
     AND status = 'borrador'
     AND delivery_date_needs_review = false
     AND delivery_time_needs_review = false
     AND delivery_mode_needs_review = false
     AND NOT EXISTS (SELECT 1 FROM quote_line
                      WHERE quote_line.quote_id = quote.id
                        AND quote_line.business_id = quote.business_id
                        AND quote_line.status = 'por_revisar')
     AND EXISTS (SELECT 1 FROM quote_line
                  WHERE quote_line.quote_id = quote.id
                    AND quote_line.business_id = quote.business_id
                    AND quote_line.status = 'lista')
  RETURNING id, notice_status
  ```

  Se escribe con SQLAlchemy Core (`update(Quote).where(...).values(...).returning(...)`), como
  `next_quote_number`. SQLAlchemy traduce `false` a cada dialecto. `CASE` solo mira `chat_ref`
  porque el CHECK `ck_quote_chat_channel` garantiza que con chat hay canal. El `EXISTS` de una
  línea lista es la enmienda a FR-002 que aprobó el autor el 2026-12-30 (R9). En PostgreSQL el
  `UPDATE` toma el candado de la fila hasta el commit: dos confirmaciones simultáneas se
  serializan, y la segunda vuelve a evaluar `status = 'borrador'` sobre la fila ya confirmada, no
  la encuentra y devuelve 0 filas.
- **Con 0 filas**: `rollback` y una lectura para explicar el resultado: no existe →
  `QuoteNotFoundError`; ya está confirmada → `AlreadyConfirmed` (no envía nada: escenario 6);
  si no → `NotReady` con `confirmation_blockers(quote)`. La lectura solo explica: no decide
  nada.
- **Con 1 fila**: `commit` **antes** de llamar al canal. Nunca queda una transacción abierta
  durante la llamada HTTP, y como el candado se suelta al confirmar, una edición que esperaba
  encuentra la cotización confirmada y falla (R6).
- **Envío** (solo con `pendiente`): se lee la cotización ya confirmada, se arma el texto (R7) y se
  envía por `senders.get(quote.channel)`, parte por parte con `split_messages`, en la misma
  petición. La página que sigue al redirect ya muestra el resultado. El tope es el de
  `TelegramBot`, 10 s (`app/services/telegram.py:11`). SC-001 pide menos de 5 s con Telegram
  respondiendo. Si una parte falla, las siguientes no se envían y el aviso queda `fallido` con el
  código de esa parte.
- **Transacción 2 (resultado)**: `UPDATE quote SET notice_status = :estado, notice_error =
  :codigo, chat_ref = NULL WHERE id = :id AND notice_status = 'pendiente'` y `commit`. Borra el
  chat en el mismo paso (FR-009, D1). Si esta transacción falla (`SQLAlchemyError`), se hace
  `rollback`, se registra el tipo de error y el aviso queda `pendiente`: la página dice «No
  sabemos si le llegó». No hay reintento (FR-005). En ese caso el chat queda hasta la limpieza de
  los 30 días (R8), que lo borra igual.
- **Solo errores del canal**: se capturan `httpx2.HTTPError` y la falta de un sender. Un error de
  programación no se disfraza de «fallido», como en `_send` (`app/routers/catalog_page.py:362-368`).
  Si ocurre, la cotización ya está confirmada y el aviso queda `pendiente`, que es lo que FR-005
  prevé si el proceso cae.
- **Registro (FR-006)**: `Cotización confirmada: cotización=<número> negocio=<id> aviso=<estado>`
  y, después del envío, `Aviso al cliente: cotización=<número> negocio=<id> estado=<estado>
  error=<código|ninguno>`. Nunca el texto, el `chat_ref` ni el usuario.
- **Descartado**:
  - Leer, validar en Python y después `UPDATE … WHERE id`: entre la lectura y la escritura otra
    petición puede confirmar, y el aviso saldría dos veces (SC-002).
  - Enviar en una tarea en segundo plano (`BackgroundTasks`, como el resumen del catálogo): la
    página que sigue al redirect mostraría siempre `pendiente` y el dueño tendría que recargar.
  - Enviar dentro de la transacción 1: mantiene el candado durante la llamada HTTP y, si el commit
    falla después de enviar, el cliente recibe un aviso de un pedido no confirmado.
  - Una tabla de avisos con reintentos (outbox): FR-005 prefiere perder un aviso, que el dueño ve,
    a duplicarlo; y no hay tareas programadas (D6).

## R4. Qué le falta a una cotización para confirmarse

- **Decisión**: una función pura `confirmation_blockers(quote) -> list[Blocker]` en
  `app/services/confirmations.py`, con `Blocker` como `StrEnum`: `sin_productos`,
  `lineas_por_revisar`, `fecha_por_confirmar`, `hora_por_confirmar`,
  `modalidad_por_confirmar`. La página la usa para esconder el botón y decir qué falta; el
  servicio, para explicar un `NotReady`. Las condiciones son las mismas del `UPDATE` de R3, y una
  prueba recorre cada una por los dos caminos para que no se separen.
- **`quantity_assumed` no bloquea**: FR-002 nombra solo las líneas «Por revisar» y las marcas
  de la entrega. «Cantidad supuesta: confírmala» (`app/templates/quotes/detail.html:43`) es una
  línea lista con precio, y confirmar el pedido es confirmar esa cantidad. Bloquear por ella
  cambiaría la spec; no se hace.

## R5. Códigos de error del aviso y su fuente

La Bot API responde con un objeto con `ok`; si falla, «'ok' equals False and the error is
explained in the 'description'», y «An Integer 'error_code' field is also returned, but its
contents are subject to change in the future»
(https://core.telegram.org/bots/api, sección «Making requests», consultado el 2026-12-30). Por
eso la clasificación usa el **estado HTTP** de la respuesta y la clase del error de `httpx2`,
nunca el texto de `description`, y todo lo que no está en la tabla cae en `otro`.

| Código | Qué lo produce | Fuente |
|---|---|---|
| `bloqueado` | `httpx2.HTTPStatusError` con estado 403 | La documentación de errores de Telegram define 403 FORBIDDEN como «Privacy violation. For example, an attempt to write a message to someone who has blacklisted the current user.» (https://core.telegram.org/api/errors, consultado el 2026-12-30). La Bot API reconoce que un usuario puede bloquear al bot: `my_chat_member` «For private chats, this update is received only when the bot is blocked or unblocked by the user.» (https://core.telegram.org/bots/api, consultado el 2026-12-30). **Salvedad**: la página de errores describe la API de Telegram (MTProto) y no la Bot API, y la Bot API advierte que `error_code` puede cambiar. Que la Bot API responda 403 al enviar a quien bloqueó al bot es una inferencia de esas dos páginas, no una frase documentada. Si cambiara, el aviso caería en `otro` y la página seguiría diciendo que no le llegó |
| `tiempo_agotado` | `httpx2.TimeoutException` (el tope de 10 s de `app/services/telegram.py:11`) | Comportamiento de `httpx2`, no de Telegram. El mensaje pudo llegar sin que llegara la respuesta: la página lo dice («puede que sí le haya llegado») |
| `red` | Otro `httpx2.TransportError` (no se pudo conectar) | Comportamiento de `httpx2` |
| `canal_no_disponible` | No hay sender para `quote.channel` en `app.state.channel_senders` (Telegram desactivado, o `whatsapp`, que no existe todavía) | Código propio: `app/main.py:136-139` solo registra `telegram` |
| `otro` | Cualquier otro `httpx2.HTTPStatusError`: 400 («The query contains errors», https://core.telegram.org/api/errors, consultado el 2026-12-30), 429 por límite de envíos («eventually you'll begin receiving 429 errors», https://core.telegram.org/bots/faq, consultado el 2026-12-30) y 5xx | Las mismas fuentes |

- **Por qué 429 no tiene código propio**: el FAQ pone el límite en «more than one message per
  second» en un mismo chat (https://core.telegram.org/bots/faq, consultado el 2026-12-30), y el
  aviso es un mensaje por confirmación. Sin reintentos, distinguir el 429 no cambia lo que el
  dueño hace: escribirle a mano.
- **Descartado**: clasificar por el texto de `description` («bot was blocked by the user»). No es
  un contrato documentado, y el texto podría traer datos del chat a un lugar donde no deben
  estar.

## R6. Carrera entre editar y confirmar (FR-007)

- **Decisión**: condición en la escritura. Cada servicio de edición (`add_line`, `update_line`,
  `remove_line`, `update_delivery`; `app/services/quotes.py:435-494`) empieza con una guarda
  sobre la fila de la cotización, en la misma transacción que la edición:

  ```sql
  UPDATE quote SET status = status
   WHERE business_id = :business_id AND number = :quote_number AND status = 'borrador'
  RETURNING id
  ```

  Si no devuelve fila, el servicio hace `rollback` y lanza `QuoteConfirmedError` (o
  `QuoteNotFoundError` si no existe), sin escribir nada. Si la devuelve, sigue como hoy y su
  `commit` suelta el candado.
- **Por qué es atómica**: en PostgreSQL la guarda toma el candado de la fila de la cotización
  hasta el commit de la edición, igual que `next_quote_number`. Hay dos órdenes posibles:
  - La edición llega primero: la confirmación espera en su `UPDATE`, y cuando la edición confirma,
    PostgreSQL vuelve a evaluar el `WHERE` sobre la fila nueva y la confirmación ve los datos
    editados. Las subconsultas de líneas usan la foto de la sentencia: en el peor caso ven las
    líneas de antes de la edición. Como ninguna edición puede crear una línea «Por revisar» ni una
    marca «Por confirmar» (agregar y corregir dejan la línea lista, y guardar la entrega quita las
    tres marcas: `app/services/quotes.py:442-453,469-474,491-493`), esa foto vieja solo puede
    hacer que la confirmación falle con `NotReady`, y el dueño vuelve a tocar el botón. Nunca
    confirma algo incompleto.
  - La confirmación llega primero: la guarda espera, vuelve a evaluar `status = 'borrador'` sobre
    la fila confirmada y no la encuentra. La edición falla sin escribir nada.

  El aviso se arma después del commit de la confirmación, cuando ya ninguna edición puede
  aplicarse: lo que recibe el cliente es lo que queda guardado.
- **SQLite**: no tiene candados de fila, sino de base (constitución 2.1.0). La guarda se ejecuta
  igual y las pruebas en SQLite verifican el orden secuencial («confirmada, después editar →
  error, sin cambios»). La carrera de verdad se prueba en PostgreSQL con
  `tests/integration/test_quote_confirmation_postgres.py`, que sigue el patrón de
  `test_quote_numbering_postgres.py`: se salta sin `TEST_POSTGRES_URL`, y la CI la omite hasta
  que PED-113 agregue el servicio de PostgreSQL.
- **Descartado**:
  - `SELECT … FOR UPDATE` en la lectura: es lo mismo en PostgreSQL, pero SQLAlchemy lo omite en
    SQLite y la guarda quedaría sin probar en la suite normal. La escritura condicional funciona
    igual en los dos motores.
  - Condición en cada escritura de línea (`UPDATE quote_line … WHERE EXISTS (… status =
    'borrador')`): no toma el candado de la cotización, así que una confirmación concurrente no
    espera, y en `READ COMMITTED` las dos podrían pasar.
  - Solo esconder los formularios: FR-007 exige que un formulario enviado a mano tampoco cambie
    nada.

## R7. Texto del aviso (FR-003, FR-008)

- **Decisión**: una función pura nueva, `confirmation_text(quote) -> str`, en
  `app/services/confirmations.py`, independiente del canal. No reutiliza `catalog_summary_text`
  porque esta termina con «te escribirá para confirmarla» (`app/services/telegram_replies.py:23,114`),
  que ya no es cierto, y no incluye la entrega. Reutiliza `pesos` y `SEPARATOR` de
  `telegram_replies`. El bloque de líneas, idéntico en los dos resúmenes, se extrae a una función
  compartida en el refactor de la tarea.
- **Forma** (texto plano, sin `parse_mode`, como todo lo que envía el bot):

  ```text
  ¡Tu pedido está confirmado!
  ————————————————
  • Pizza — Mediana
     2 x $ 45.000 = $ 90.000

  Total: $ 90.000

  Entrega: a domicilio, el 31/12/2026, a las 15:00

  Si quieres cambiar algo, escríbenos aquí los productos y las cantidades.
  ```

  - Montos y total de las líneas guardadas (`line_subtotal`, `quote_total`): nunca de la IA.
  - Entrega: solo las partes indicadas («a domicilio» o «para recoger», «el dd/mm/aaaa», «a las
    HH:MM»), unidas con comas. Sin ninguna, no hay renglón de entrega: nunca «Sin fecha». La
    dirección no va: FR-003 nombra modalidad, día y hora.
  - **Cierre**: FR-008 pide terminar con cómo responder, y su ejemplo es «Si algo no está bien,
    respóndenos por aquí». El bot no reenvía respuestas al dueño: un mensaje sin productos recibe
    `NO_ORDER_TEXT` y no le llega a nadie (`app/services/quotes.py:232-234`). Prometer «respóndenos
    por aquí» sería falso para «¿a qué hora llega?». El cierre elegido describe lo que sí
    funciona: un mensaje con productos crea una cotización nueva y el dueño recibe su aviso. **Se
    le señala al autor en la revisión del plan.**
  - Sin comandos, sin el número interno, sin el nombre de otros clientes (principio VI).
- **Descartado**: plantilla Jinja2 para el texto (el servicio no importa la capa web).

## R8. Limpieza de los 30 días (FR-009, D6, enmendados)

- **Decisión**: `purge_old_contacts(session, *, now) -> int` en el repositorio de cotizaciones:

  ```sql
  UPDATE quote SET channel = NULL, chat_ref = NULL, customer_username = NULL
   WHERE created_at <= :now - 30 días
     AND (channel IS NOT NULL OR chat_ref IS NOT NULL OR customer_username IS NOT NULL)
  ```

  De todos los negocios y en cualquier estado. `notice_status` y `notice_error` se conservan. El
  borde es `<=`: con 30 días menos un segundo se conserva; con 30 días exactos se borra. `now` se
  pasa a UTC antes de comparar, como `delete_expired` (`app/services/catalog_links.py:48-49`),
  porque SQLite guarda la fecha sin zona.
- **Cuándo corre**: al crear una cotización por los tres caminos (`_save_quote` cubre la web y el
  canal; `place_catalog_order`, el catálogo) y al emitir un enlace (`issue_link`). Siempre
  **después** del commit de lo principal y en su propia transacción, dentro de un
  `try/except SQLAlchemyError` que hace `rollback` y registra solo el tipo de error. Si la
  limpieza falla, la cotización y el enlace ya están guardados.
- **Al arrancar no corre (enmienda aprobada por el autor el 2026-12-30)**. FR-009 y D6 pedían
  también el arranque, y eso choca con tres cosas que ya existen: el SC-008 de la spec 001 (las
  consultas automáticas no tocan la base, para que Neon pueda suspenderse), la decisión del autor
  del 2026-12-23 que retiró la misma limpieza al arrancar para los enlaces (research R1 de la spec
  007) y la prueba `test_sin_la_variable_el_arranque_no_toca_la_base_ni_registra_nada`
  (`tests/integration/test_seed_on_startup.py:41`). El autor eligió quitar el arranque. La prueba
  existente no se toca y sigue protegiendo el `lifespan`. Lo que se pierde es nada: sin actividad
  nadie lee esos datos (D6).
- **Riesgo con Row-Level Security (PED-114)**: una limpieza de todos los negocios no pasa por la
  política de un solo negocio. Cuando llegue RLS hará falta una política o un rol que permita este
  `UPDATE` sobre esas tres columnas, como el borrado global de enlaces vencidos que ya anotó la
  spec 007 (research R1). Se suma a la misma tarea de PED-114.
- **Descartado**: borrar la fila (la cotización es del negocio, no del cliente); un job de GitHub
  Actions (D6; `.github/` no se toca).

## R9. Enmiendas a la spec aprobadas en el plan

El 2026-12-30, durante este plan, el autor decidió dos cambios que la spec 010 recoge en la misma
rama:

1. **FR-002**: confirmar exige además **al menos una línea lista**. Sin esa condición, una
   cotización sin líneas (la IA falló y el dueño no agregó nada) se confirmaría con un aviso de
   total $ 0. La página dice «Agrega al menos un producto».
2. **FR-009 y D6**: la limpieza de los 30 días no corre al arrancar (R8).

## R10. Página, ruta y solo lectura (FR-007, escenarios 2 a 6)

- **Ruta**: `POST /cotizaciones/{número}/confirmar`, `async`, con la misma protección que las demás
  rutas POST de la gestión: la sesión del dueño que exige la dependencia global `require_owner`
  (`app/main.py:106-108`) y la cookie `samesite=lax` (`app/main.py:142-149`). La app no usa token
  CSRF en ningún formulario, y esta ruta no es la excepción. Respuestas:
  - `303` al detalle si confirmó o si ya estaba confirmada (doble toque o recarga: escenario 6).
  - `409` con el detalle y la lista de lo que falta si no está lista (formulario enviado a mano).
  - `404` si no existe en el negocio.
- **Sin JavaScript**: un `<form method="post">` con un botón. HTMX no aporta nada aquí: después de
  confirmar cambia toda la página. El doble toque lo resuelve la base, no el navegador.
- **Ediciones sobre una confirmada**: las cuatro rutas responden `409` con «Esta cotización ya está
  confirmada y no se puede cambiar», sin escribir nada (R6).
- **Detalle confirmado**: sin formularios de edición ni «Agregar producto» ni «Corregir la
  entrega». Muestra «Confirmada el dd/mm/aaaa HH:MM» con el filtro `colombia`
  (`app/templating.py:22-28`) y un texto por estado del aviso (detalle en
  [contracts/quote-confirmation.md](contracts/quote-confirmation.md)).
- **Lista**: `app/templates/quotes/list.html:14` ya pinta `status | capitalize`, así que
  «Confirmada» y «Borrador» se distinguen sin cambiar la plantilla. Una prueba lo fija.
