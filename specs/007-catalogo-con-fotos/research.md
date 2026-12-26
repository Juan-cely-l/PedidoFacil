# Investigación: PED-118 · HU-25 Catálogo con fotos

Decisiones del [plan](plan.md), cada una con lo elegido, el motivo y lo descartado. El criterio que
decide las dudas es el de la especificación: **pedir debe ser fácil e intuitivo**.

Fuentes externas consultadas el 2026-12-23:

- Telegram Bot API, <https://core.telegram.org/bots/api>: `InlineKeyboardButton.web_app` («Available
  only in private chats between a user and the bot»; no se admite en mensajes enviados en nombre de
  una cuenta business ni en mensajes efímeros); `InlineKeyboardButton.url` («HTTP or tg:// URL»);
  `WebAppInfo.url` («An HTTPS URL of a Web App…»); `sendMessage.reply_markup` para el teclado en
  línea; `sendMessage.text` de 1 a 4096 caracteres.
- Telegram Mini Apps, <https://core.telegram.org/bots/webapps>: un Mini App abierto con un botón en
  línea recibe datos del usuario; abierto con un botón de teclado, solo puede responder con
  `sendData`.
- Render, <https://render.com/docs/free>: el servicio gratuito se apaga a los 15 minutos sin
  tráfico, tarda cerca de un minuto en volver, tiene sistema de archivos efímero y «might restart
  a Free web service at any time».
- Render, <https://render.com/docs/logging>: los registros de cada petición HTTP, con la URL, solo
  existen «with a Pro workspace or higher».

---

## Parte A: historia 1 y canal de prueba

### R1. El enlace del catálogo (FR-003 a FR-005, FR-012, FR-021)

**Decisión**:

- **Token**: `secrets.token_urlsafe(32)`, que son 256 bits aleatorios de la biblioteca estándar.
  Va en la ruta: `/pedir/{token}`.
- **Lo que se guarda**: solo `sha256(token)` en hexadecimal, con índice único, nunca el token. Una
  copia filtrada de la base no permite abrir ningún enlace.
- **Vencimiento**: `expires_at = issued_at + 23 h`, calculado en el servidor. Un enlace vencido
  responde igual que uno inexistente: la misma página, el mismo estado HTTP (404) y el mismo
  texto. Así no se revela si el enlace existió.
- **Borrado del chat sin cron**: al vencer, la fila **entera** se borra con
  `DELETE FROM catalog_link WHERE expires_at <= :now`, que corre en la misma transacción de cada
  emisión de un enlace y de cada apertura del catálogo, que es cuando hay uso real. No hay nada
  que vigilar. El chat y el @usuario viven solo en esa fila, y ninguna otra tabla los copia.
  - **Descartado: borrar también al arrancar la aplicación** (`lifespan`). Se propuso el
    2026-12-23 y se retiró el mismo día por decisión del autor. La especificación 001 decidió que
    las consultas automáticas no toquen la base, «de modo que la base puede suspenderse cuando no
    hay uso real» ([SC-008](../001-ambientes-health-check/spec.md)). Un arranque no es uso real:
    Render reinicia el servicio gratuito cuando quiere, y un `DELETE` en cada arranque despertaría
    a Neon sin motivo. Lo protege la prueba existente de PED-102
    `test_sin_la_variable_el_arranque_no_toca_la_base_ni_registra_nada`.
  - **Desvío frente a FR-005** («DEBE borrarse cuando venza el enlace»): el borrado no ocurre en el
    instante del vencimiento, sino en el primero de estos eventos: una emisión o una apertura del
    catálogo. **Motivo**: borrar exactamente a la hora exige un
    proceso programado, y el plan gratuito de Render no lo da para el servicio web; una tarea de
    GitHub Actions exigiría tocar `.github/`. Mientras tanto, el dato no se puede usar: un enlace
    vencido responde como inexistente y no se usa para enviar nada. El desvío se documenta en
    `docs/despliegue.md` y se revisa si el producto pasa a un plan con tareas programadas.
  - **Con PED-114**: el borrado global necesita un permiso que salte la RLS. Queda anotado para
    esa historia.
- **Máximo de 5 cotizaciones**: un `UPDATE catalog_link SET quote_count = quote_count + 1 WHERE id
  = :id AND quote_count < 5 AND expires_at > :now RETURNING quote_count`, en la misma transacción
  que guarda la cotización, como `next_quote_number` en PED-112. Si no devuelve fila, se rechaza.
  Un `CHECK (quote_count BETWEEN 0 AND 5)` impide cualquier otro camino. Una prueba de
  concurrencia contra PostgreSQL 18 local, con `TEST_POSTGRES_URL` como la T036 de PED-112, lanza
  10 pedidos a la vez sobre un enlace con 0 y comprueba que se guardan exactamente 5.
- **Negocio**: el enlace lleva `business_id`. El catálogo y la cotización salen solo de ese
  negocio. Las llaves compuestas de las líneas, de PED-112, rechazan un ítem ajeno aunque el código
  fallara.

**Alternativas descartadas**:

- **Token firmado (JWT o `itsdangerous`) sin fila en la base**: no se puede contar el máximo de 5
  ni borrar el chat, y el chat viajaría dentro del token (FR-003 lo prohíbe).
- **Guardar el token en claro**: una copia de la base daría todos los enlaces vigentes.
- **Hash lento (bcrypt o argon2)**: sirve para contraseñas de poca entropía; con 256 bits
  aleatorios, SHA-256 basta y no agrega dependencias.
- **Cron de Render o tarea programada**: el plan gratuito no la ofrece en el servicio web, y una
  tarea de GitHub Actions exigiría tocar `.github/`, que está fuera de alcance.
- **Borrado criptográfico (el chat cifrado con una llave derivada del token)**: el dato seguiría en
  la base y quien tuviera el enlace podría descifrarlo. Además exige una dependencia de cifrado.
- **Reutilizar un enlace vigente del mismo chat**: como solo se guarda el hash, el token no se
  puede volver a mostrar. Cada mensaje con botón emite un enlace nuevo; son filas pequeñas que se
  borran al vencer.

### R2. El botón en Telegram (FR-001)

**Decisión**: un `InlineKeyboardButton` «Ver catálogo», adjunto con `reply_markup`:

- **`web_app`** (se abre como Mini App dentro de Telegram) cuando el chat es privado **y** la URL
  base es `https://`. Son los dos requisitos de la Bot API: `InlineKeyboardButton.web_app` está
  «Available only in private chats between a user and the bot», y `WebAppInfo.url` es «An HTTPS
  URL of a Web App» ([Bot API](https://core.telegram.org/bots/api), consultado el 2026-12-23).
- **`url`** (se abre en el navegador) en cualquier otro caso: un grupo, o un ambiente local con
  `http://`. `InlineKeyboardButton.url` admite «HTTP or tg:// URL»
  ([Bot API](https://core.telegram.org/bots/api), consultado el 2026-12-23).

La página no usa `telegram-web-app.js` ni `initData`. El chat se reconoce por el enlace, igual que
en WhatsApp, que no entrega esos datos (especificación, «Decisión de diseño»).

**Cómo se prueba**: con `httpx2.MockTransport`, la prueba lee el JSON de `sendMessage` y compara
`reply_markup.inline_keyboard`: `{"text": "Ver catálogo", "web_app": {"url": …}}` en un chat
privado con `https`, y `{"text": …, "url": …}` en los demás casos.

**Alternativas descartadas**:

- **Solo `url`**: abre el navegador fuera de Telegram, un cambio de contexto que confunde al
  cliente (criterio principal).
- **Solo `web_app`**: no está disponible fuera de los chats privados ni con una URL que no sea
  HTTPS ([Bot API](https://core.telegram.org/bots/api), consultado el 2026-12-23), y el cliente
  se quedaría sin respuesta.
- **Botón de teclado (`KeyboardButton.web_app`)**: ocupa el teclado del cliente y no se queda junto
  al mensaje. Además, con ese botón el Mini App solo puede responder con `sendData`
  ([Mini Apps](https://core.telegram.org/bots/webapps), consultado el 2026-12-23).
- **Botón de menú del bot**: es global, no lleva un enlace por chat y no se puede emitir con su
  token.

### R3. El envío por canal (FR-020, SC-005, historia 4)

**Decisión**:

- **Interfaz**: un `Protocol` en `app/services/channels.py`:

  ```text
  class ChannelSender(Protocol):
      async def send_text(chat_ref: str, text: str) -> None
      async def send_with_catalog_button(chat_ref: str, text: str, url: str, *, private: bool) -> None
  ```

- **Telegram**: `TelegramSender` envuelve a `TelegramBot`, que gana el parámetro `reply_markup`.
- **Registro**: los canales se registran en `app.state.channel_senders: dict[str, ChannelSender]`.
  **La aplicación de producción solo registra `"telegram"`** (`TelegramSender`).
- **Canal de prueba (SC-005)**: `RecordingSender` vive en `tests/doubles.py`, nunca en `app/`. Las
  pruebas lo inyectan en `app.state.channel_senders` con la clave `"whatsapp"`, que es el nombre que
  tendrá el canal real. Una prueba emite un enlace para `"whatsapp"`, completa la historia 1 y
  comprueba que el resumen llegó a ese canal y no a Telegram, sin cambiar la página ni el
  servicio.
- **Canal sin sender**: un enlace cuyo canal no tiene sender registrado (por ejemplo,
  `"whatsapp"` en producción antes de que exista) responde en todas las rutas `/pedir/…` con una
  página clara, `503`: «Este canal todavía no está disponible. Vuelve al chat y escríbenos.» No
  se guarda nada. Tiene su prueba.
- **Quién envía**: el servicio devuelve el resultado con `channel` y `chat_ref`, y la ruta pública
  envía con el canal registrado. El aviso al dueño sigue yendo por su chat de Telegram, como hoy.
- **Prueba de arquitectura**: se amplía `CHANNEL_ADAPTERS` con `app/routers/catalog_page.py` y
  `app/services/channels.py`. Los nombres prohibidos suman `effective_price`, `next_quote_number`
  y `list_active_products_with_variants`, y ningún adaptador puede importar `app.repositories`. Así
  ninguno calcula precios, numera ni lee el catálogo por su cuenta.

**Alternativas descartadas**:

- **Llamar a `TelegramBot` desde la ruta pública**: ata la página a Telegram (FR-020).
- **Un canal «prueba» en la base**: el esquema de producción tendría un valor que solo existe para
  las pruebas. `"whatsapp"` ya es un valor válido del dominio.

### R4. Dónde vive la selección (escenarios 2, 4, 9 y 10; FR-022, FR-023)

**Decisión** (con la corrección del autor del 2026-12-23): en la **dirección de la página**, con
HTMX y sin JavaScript propio:

- **Formato**: la selección viaja en la consulta, como `?s=12x2&s=7:3x1` (`producto[:variante]` ×
  cantidad).
- **Botones** (corrección aprobada por el autor el 2026-12-24): hay **un solo formulario**
  `GET`, `<form id="seleccion">`, dentro de la barra, con la selección actual en campos ocultos
  `s`. «Agregar», «+», «−» y «Quitar» son botones de ese formulario (`form="seleccion"`) que
  envían una operación: `op=mas:<ítem>` («Agregar» y «+»), `op=menos:<ítem>` y
  `op=quitar:<ítem>`. El servidor aplica la operación a la selección.
  - **Con HTMX**: cada botón lleva `hx-get`, `hx-include="#seleccion"`, `hx-target="#p-{id}"`,
    `hx-swap="outerHTML"` y `hx-push-url="true"`. La respuesta trae la tarjeta del producto y la
    barra (`hx-swap-oob`), que trae el formulario con la selección nueva. La dirección canónica,
    sin `op`, va en la cabecera `HX-Push-Url`.
  - **Sin HTMX** (o si no carga): el botón envía el formulario a su `formaction`, que lleva el
    ancla `#p-{id}`, y la ruta responde 303 a la dirección canónica con el ancla. Así, recargar
    no repite el toque.
  - La ruta distingue los dos casos por la cabecera `HX-Request`.
  - **Por qué no un formulario por botón con la selección ya calculada** (la propuesta
    anterior): con HTMX solo se reemplazan una tarjeta y la barra, así que los formularios de las
    demás tarjetas quedarían con la selección vieja y el siguiente toque la perdería.
- **Límite de 30 ítems** (FR-008): con 30 ítems distintos, el «Agregar» de un ítem nuevo queda
  deshabilitado y sin `name`, y la página dice por qué con `role="alert"`. Si aun así llega la
  operación, no cambia la selección.
- **HTMX**: se carga desde el CDN con integridad (SRI), como Pico.css. La web ya lo tiene en su
  stack (CLAUDE.md, principio IV) aunque hoy no lo cargue. No hay JavaScript propio.
- **«Ver pedido»**: lleva la misma consulta a `/pedir/{token}/pedido`. «Seguir eligiendo» vuelve
  con ella.
- **Volver y recargar** (escenario 9): conservan la selección sin ayuda, porque está en la
  dirección.
- **Sin selección** (escenario 10): «Ver pedido» se muestra deshabilitado, y
  `/pedir/{token}/pedido` redirige al catálogo.
- **Cantidad y total**: los calcula el servidor con el catálogo vigente en cada respuesta y se
  muestran en la barra fija de abajo (escenario 4).
- **Entrega opcional** (FR-024): la dirección y el día aparecen solo si se elige cómo recibirlo,
  con CSS `:has()` y sin JavaScript.

**Por qué**: cada toque sigue siendo una petición HTTP, con o sin HTMX. Así, el máximo de 5 toques
(FR-022) se cuenta en una prueba con `TestClient`, sin navegador y sin dependencias nuevas (R9).
Las pruebas comprueban la respuesta parcial con `HX-Request` y la página entera con el ancla sin
esa cabecera. No hay estado del cliente en el servidor ni nada que borrar. Funciona igual dentro
de Telegram, en WhatsApp y en cualquier navegador.

**Lo que cuesta**: un viaje al servidor por toque, unos cientos de milisegundos con la aplicación
despierta, pero sin recargar la página ni perder el lugar.

**Alternativas descartadas**:

- **`localStorage` con unas 60 líneas de JavaScript**: la respuesta es instantánea, pero contar los
  toques exigiría un navegador de pruebas (Playwright), que es una dependencia nueva. Además
  duplica en el navegador el cálculo del total que debe ser del servidor.
- **Carrito en el servidor**, una tabla por enlace con HTMX: guarda datos del cliente que luego hay
  que borrar, y cada toque escribe en la base.
- **Solo formularios con recarga completa**: era la propuesta inicial. El autor la corrigió el
  2026-12-23, porque recargar la página en cada toque es menos fluido.
- **`hx-boost` en toda la página**: cambia todo el cuerpo en cada toque. El intercambio por zona es
  más preciso y no mueve al cliente de lugar.

### R5. «Pedir cotización» una sola vez (FR-011)

**Decisión**: cada vez que el servidor muestra el resumen, genera un `order_key` con
`secrets.token_urlsafe(16)` y lo pone en un campo oculto. La cotización guarda `order_key`, con
`UNIQUE (business_id, order_key)` en la base.

- **Doble toque o reenvío del formulario**: el segundo intento choca con la restricción única. La
  transacción entera se deshace, incluido el incremento del contador del enlace (R1), y se
  responde con la cotización que ya existe.
- **Después de guardar**: la respuesta es un `303` a `/pedir/{token}/listo/{order_key}`
  (Post/Redirect/Get), dentro del prefijo público. Recargar esa página no repite el pedido. Sin
  sesión responde 200 con el `order_key` de una cotización de ese enlace y 404, con la página de
  enlace no válido, si el `order_key` es ajeno o inventado. Deja de responder igual que el enlace
  cuando este vence. Para eso, el `order_key` se busca en las cotizaciones del negocio del enlace
  creadas desde ese enlace: la cotización guarda `catalog_link_id`, que no es llave foránea
  porque el enlace se borra al vencer.
- **Selección distinta**: si el cliente cambia la selección, el resumen se vuelve a generar con un
  `order_key` nuevo, así que no se confunde con el pedido anterior.

**Alternativas descartadas**:

- **Desactivar el botón con JavaScript**: no protege contra la recarga ni contra dos pestañas, y
  la garantía debe darla la base.
- **Llave foránea de la cotización al enlace**: el enlace se borra al vencer (R1). Con una llave
  compuesta, `ON DELETE SET NULL` también vaciaría `business_id`, y PostgreSQL admite la lista de
  columnas pero SQLite no.

### R6. Precio que cambia y producto que deja de estar (FR-009, casos límite)

**Decisión**: el formulario envía la selección (ítem y cantidad) y `seen_total`, el total que vio
el cliente. El servidor vuelve a armar las líneas con `list_quotable_items` del negocio del enlace,
la única fuente de precios. Antes de tocar el contador o la numeración:

- **Un ítem ya no es cotizable**: no se guarda nada. Se quita de la selección y el resumen se
  muestra de nuevo con «Ya no está disponible: …» y el resto intacto.
- **El total vigente no coincide con `seen_total`**: no se guarda nada. El resumen se muestra con
  el total nuevo, el aviso «El precio cambió» y el mismo botón. Confirmar otra vez es el toque que
  FR-022 no cuenta.

`seen_total` nunca se guarda ni se cobra. La IA no interviene en nada de esto (principio V).

### R7. Origen y `ai_outcome` de una cotización del catálogo (FR-013, escenario 8)

**Hoy**: `quote.ai_outcome` es un `VARCHAR(16)` con `CHECK ck_quote_ai_outcome IN (…)`, no un enum
de PostgreSQL (`app/models/quote.py`). Agregar un valor exige reemplazar el `CHECK`, no un
`ALTER TYPE`.

**Decisión**:

- **Columna nueva `quote.origin`**: `VARCHAR(10) NOT NULL DEFAULT 'mensaje'`, con
  `CHECK origin IN ('mensaje', 'catalogo')`. Las cotizaciones existentes quedan como «mensaje».
- **Valor nuevo de `AiOutcome`**: `NOT_USED = "not_used"`. Una cotización del catálogo no consultó
  la IA, y decir `ok` sería mentir. El `CHECK` se reemplaza en la migración, en modo `batch` para
  SQLite.
- **En la web**: `AI_NOTICES` no tiene `NOT_USED`, así que el detalle no muestra el aviso de falla.
  El detalle muestra «Llegó por el catálogo» cuando `origin = 'catalogo'`.
- **Aviso al dueño**: `owner_notice` trata `NOT_USED` como una respuesta buena, sin motivo de
  falla. **Nunca dice «la IA no pudo procesarla» para un pedido del catálogo** (prueba en A5).
  Recibe además el nombre del canal, para no decir «por Telegram» en un pedido de WhatsApp.

**Cada comparación con `AiOutcome` en `app/`** (revisada el 2026-12-23) y qué pasa con `NOT_USED`:

| Lugar | Comparación | Decisión |
|---|---|---|
| `app/services/telegram_replies.py:89` (`quote_reply`) | `ai_outcome != OK` → «Recibimos tu mensaje; el dueño lo revisará.» | Cambia a una función `ai_failed(quote)`: verdadero solo si `ai_outcome` no es `OK` ni `NOT_USED`. Una cotización del catálogo nunca dice que la IA falló. Además, el catálogo usa su propio `catalog_summary_text` |
| `app/services/telegram_replies.py:138` (`owner_notice`) | `ai_outcome != OK` → motivo «la IA no pudo procesarla» | Usa `ai_failed(quote)`: con `NOT_USED` no hay motivo de falla |
| `app/routers/quotes.py:207` (detalle) | `AI_NOTICES.get(AiOutcome(...))` | Sin cambio: `NOT_USED` no está en `AI_NOTICES`, así que no hay aviso. `AiOutcome("not_used")` debe existir para no romper la conversión; la prueba del escenario 8 lo cubre |
| `app/services/quotes.py:232` (decisión del canal) | `answer.outcome is OK` | Sin cambio: es el resultado de una consulta a la IA, que nunca produce `NOT_USED` |
| `app/services/quotes.py:334` (log de guardado) | `outcome is OK` | Sin cambio: solo lo alcanzan las cotizaciones de un mensaje |
| `app/services/quotes.py:270, 366, 371-375` | Producen `DISABLED`, `OK`, `TIMEOUT`, `PROVIDER_ERROR` e `INVALID_OUTPUT` | Sin cambio: `NOT_USED` solo lo produce `place_catalog_order` |

**Alternativas descartadas**:

- **`ai_outcome = NULL`**: cambia la nulabilidad, y cada comparación `!= OK` existente lo trataría
  como una falla.
- **`ai_outcome = 'ok'`**: es falso, y mezclaría las cotizaciones del catálogo con las de la IA en
  cualquier medición de la IA.
- **Deducir el origen de `ai_outcome`**: mezcla dos preguntas distintas, y FR-013 pide registrar
  el origen.

### R8. Rutas públicas y protegidas (RD-2)

**Hoy**: `require_owner` deja pasar solo las rutas **exactas** de `PUBLIC_PATHS`.

**Decisión**: se agrega `PUBLIC_PREFIXES = ("/pedir/",)` en la parte A y `"/fotos/"` en la parte
C. `require_owner` deja pasar una ruta si coincide exacta **o** empieza con un prefijo público. El
token o la llave de la foto protegen lo que hay debajo.

| Parte | Ruta | Métodos | Acceso |
|---|---|---|---|
| A | `/pedir/{token}` | GET | Pública, con enlace vigente |
| A | `/pedir/{token}/pedido` | GET, POST | Pública, con enlace vigente |
| A | `/pedir/{token}/listo/{order_key}` | GET | Pública, con enlace vigente y el `order_key` del pedido |
| B | `/secciones`, `/secciones/{id}`, `/secciones/{id}/eliminar`, `/secciones/orden`, `/productos/{id}/seccion` | GET, POST | Del dueño |
| C | `/fotos/{photo_key}` | GET | Pública (solo ver) |
| C | `/productos/{id}/foto`, `/productos/{id}/foto/eliminar` | POST | Del dueño |

**Prueba de RD-2**: recorre `app.routes` y, para cada ruta que no es pública y cada método que
declara, hace la petición sin sesión con valores de ejemplo en los parámetros. Comprueba que
responde 303 a `/login` y nunca 2xx. También comprueba que ninguna ruta de gestión empieza con un
prefijo público. Como recorre la aplicación, cubre las rutas de las partes B y C apenas existan.

**Alternativa descartada**: un decorador por ruta pública. Rompería el «denegar por defecto» de
`security.py` (research R1 de PED-15).

### R9. Cómo se prueban FR-022 y FR-007

**FR-022 (máximo 5 toques)**: un ayudante de prueba recorre la página como un cliente. Usa
`html.parser` de la biblioteca estándar para buscar el botón o el enlace por su texto visible y lo
envía con `TestClient`. La prueba cuenta los toques desde el botón del chat: «Ver catálogo», dos
veces «Agregar», «Ver pedido» y «Pedir cotización», y exige que sean 5 y que la cotización quede
guardada. Hay una variante con presentaciones (escenario 3). El recorrido se repite siguiendo
`hx-get` con `HX-Request` y sin HTMX: los dos deben contar 5.

**FR-007 (360 px, lector de pantalla)**: pruebas de estructura sobre el HTML:

- `meta viewport`;
- cada botón con nombre accesible, como `aria-label="Agregar Torta — Mediana"`;
- la barra inferior con `aria-live="polite"` para la cantidad y el total;
- los mensajes con `role="alert"`, ícono y texto (RD-4);
- en la parte C, `alt` con el nombre del producto;
- las reglas de CSS de toque mínimo de 44 px.

El ancho real de 360 px y la lectura con un lector de pantalla **no se pueden comprobar sin un
navegador**. Quedan como verificación manual en `quickstart.md`. Agregar Playwright para
automatizarlas es una dependencia nueva: **se le pregunta al autor** y no está en este plan.

### R10. La bienvenida, la guía y `/catalogo` con el botón (FR-001)

**Decisión**: los textos siguen saliendo de funciones y constantes de `telegram_replies.py`, y
dejan de mencionar `/catalogo`. El botón no es parte del texto: lo agrega el adaptador con
`reply_markup`.

- **`start_text(has_catalog: bool)`**: con catálogo, «¡Hola! Toca «Ver catálogo» para elegir tus
  productos, o escríbeme lo que quieres pedir.»; sin catálogo, el texto no ofrece el botón.
- **`NO_ORDER_TEXT`**: «No encontré un pedido en tu mensaje. Toca «Ver catálogo» para elegir, o
  escríbeme los productos y las cantidades.»
- **`/catalogo` y la respuesta a un pedido que no se reconoció**: llevan el botón.
- **Catálogo vacío**: no lleva botón ni lo menciona.
- **La IA falla** (tiempo agotado, error del proveedor, salida inválida o IA desactivada): la
  respuesta («Recibimos tu mensaje; el dueño lo revisará.») también lleva el botón, y el texto
  invita a elegir en el catálogo para tener una cotización exacta. Decisión del autor del
  2026-12-24. **Motivo**: el catálogo funciona sin la IA (SC-003), así que es lo que más le sirve
  al cliente en ese momento: no tiene que esperar a que el dueño revise el mensaje. El aviso al
  dueño no lleva botón.
- **Una cotización reconocida** (texto libre, FR-014): responde igual que antes, sin botón y sin
  emitir un enlace. Decisión del autor del 2026-12-24.

El canal decide si adjunta el botón según una marca que devuelve la función pura de respuestas, y
no por su cuenta.

**Pruebas de PED-117**: comparan con `start_text()` y `NO_ORDER_TEXT`, así que siguen valiendo; la
llamada pasa a `start_text(has_catalog=True)`. Hay **cuatro pruebas existentes que exigen
`/catalogo` en el texto**, y eso contradice FR-001 («Ningún texto al cliente DEBE exigirle conocer
un comando»):

- `tests/unit/test_telegram_replies.py:89` (`start_text` contiene `/catalogo`);
- `tests/unit/test_telegram_replies.py:261` (la guía contiene `/catalogo`);
- `tests/integration/test_telegram_webhook.py:235` (la respuesta a `/start` contiene `/catalogo`);
- `tests/integration/test_telegram_webhook.py:357` (el mensaje sin pedido contiene `/catalogo`).

El autor aprobó el 2026-12-23 cambiarlas en A5: las de las respuestas afirman que el texto no tiene
ningún comando (`re.search(r"/\w+", text) is None`), y las del webhook afirman además el botón
«Ver catálogo» en `reply_markup`.

### R11. Migraciones (todas aditivas)

- **Parte A**: tabla `catalog_link`. En `quote`, las columnas `origin` (con `server_default
  'mensaje'`), `order_key` (nula) y `catalog_link_id` (nula, sin llave foránea), `UNIQUE (business_id, order_key)` y el `CHECK` de
  `ai_outcome` ampliado.
- **Parte B**: tabla `catalog_section`, y la columna nula `product.section_id` con una llave
  compuesta `(section_id, business_id)`.
- **Parte C**: tabla `product_photo`.

Las tres llevan `business_id NOT NULL`, llaves compuestas y `UNIQUE (id, business_id)` como destino
de llaves, igual que PED-112 (principio VIII).

- **SQLite**: el `upgrade` y el `downgrade` se prueban en `tests/integration/test_migrations.py`,
  incluida la comparación con los modelos.
- **PostgreSQL 18 local**: se prueban con `TEST_POSTGRES_URL`. La prueba se omite sin esa
  variable, y la CI la omite hasta PED-113.
- **Producción**: ninguna prueba ni ningún comando toca la base de producción.
- **`downgrade` de la parte A**: borra `catalog_link`, las dos columnas y el valor nuevo. Antes de
  borrarlo, convierte las cotizaciones con `not_used` a `disabled`, porque el `CHECK` anterior no
  lo admite. Esa pérdida queda documentada en la migración.

### R12. Logs (principio VI)

- **Aplicación**: el registro de una cotización del catálogo lleva solo el número de cotización,
  la cantidad de líneas y el canal. Nunca el token, el hash, el chat, el @usuario ni el contenido.
  Un enlace rechazado registra solo el motivo (`vencido_o_inexistente` o `limite`), y vencido e
  inexistente comparten motivo.
- **uvicorn**: el registro de accesos (`uvicorn.access`) escribe la ruta de cada petición en
  stdout, que Render captura, como ya hace con los registros de la aplicación (`app/main.py`).
  Un `logging.Filter` instalado en
  `_configure_logging` cambia `/pedir/<token>` por `/pedir/***` antes de escribir. La prueba arma
  un registro con la forma de los de uvicorn y comprueba que el token no aparece.
- **Referer**: la página carga Pico.css desde un CDN. Para que la ruta con el token no viaje en la
  cabecera `Referer`, las páginas `/pedir/…` llevan `<meta name="referrer" content="no-referrer">`
  y la cabecera `Referrer-Policy: no-referrer`.
- **Peticiones HTTP de Render**: solo existen en planes Pro o superiores (fuente arriba). No
  aplican al plan gratuito, y se anota en `docs/despliegue.md` por si cambia el plan.

---

## Partes B y C (se implementan en sus propios PR)

### R13. Secciones (historia 3)

Tabla `catalog_section` con `name`, `name_key` (normalizado con `normalize_key`, como los
productos), `position`, y `UNIQUE (business_id, name_key)`, que hace cumplir el escenario 6 sin
importar mayúsculas ni tildes. Al borrar una sección, `product.section_id` pasa a `NULL` en la
misma transacción (escenario 5), por código y no con `ON DELETE SET NULL`, por la llave compuesta.
El catálogo agrupa por el orden de las secciones, deja «Otros» al final y no muestra secciones
vacías. Los saltos a cada sección son anclas sin JavaScript.

**Ampliación del diseño de la parte B** (aprobada por el autor el 2026-12-25):

- **Por qué no `ON DELETE SET NULL`**: sin lista de columnas, `SET NULL` pone en `NULL` todas las
  columnas de la llave, también `business_id`, que es `NOT NULL`, y el borrado fallaría. PostgreSQL
  admite desde la versión 15 una lista de columnas, `SET NULL [ ( column_name [, ... ] ) ]`, solo
  para `ON DELETE` («Allow foreign key ON DELETE SET actions to affect only specified columns»,
  https://www.postgresql.org/docs/release/15.0/, y la sintaxis en
  https://www.postgresql.org/docs/18/sql-createtable.html, consultados el 2026-12-25), así que
  `ON DELETE SET NULL (section_id)` funcionaría en producción. Se descarta igual por la paridad con
  las pruebas: SQLite describe `SET NULL` sobre «the child key columns» sin lista de columnas
  (https://www.sqlite.org/foreignkeys.html, consultado el 2026-12-25), y SQLite 3.54.1, el de la
  suite, rechaza `ON DELETE SET NULL (section_id)` con un error de sintaxis (comprobado el
  2026-12-25). Una llave distinta en cada base rompería la comparación de los modelos con la
  migración y dejaría el escenario 5 probado solo en PostgreSQL. Por eso eliminar es por código, en
  una transacción: primero los productos a `NULL`, luego la sección.
- **El nombre**: se limpia de espacios, es obligatorio y tiene hasta 50 caracteres (`SectionInput`).
  `name_key` sale de `normalize_key`, y `SectionInput` valida también que `name_key` quepa en 50,
  con el mismo mensaje de largo: `casefold()` puede alargar el texto («ß» → «ss», «ﬁ» → «fi»), y un
  nombre de 50 caracteres daría una clave más larga que su columna en PostgreSQL (el mismo problema
  en productos y presentaciones es PED-120, fuera de esta parte). El servicio no consulta antes de
  guardar: el choque de `UNIQUE (business_id, name_key)` lo detecta
  la base, y el `IntegrityError` se convierte en `DuplicateSectionError` con rollback; cualquier
  otro `IntegrityError` se vuelve a lanzar, como en `catalog_orders`. Renombrar una sección a su
  propio nombre con otras mayúsculas o tildes se permite, porque la fila es la misma. Descartado:
  consultar antes y confiar en esa consulta (dos pedidos simultáneos pasarían los dos).
- **El orden**: botones «Subir» y «Bajar», cada uno un `POST /secciones/orden` con `section_id` y
  `direction`, con Post/Redirect/Get. Intercambia con la vecina y renumera 1…n en una sola
  transacción. Sin `UNIQUE (business_id, position)`: el intercambio la violaría a mitad de camino y
  exigiría una restricción diferible. Descartado: arrastrar (exige JavaScript propio y se usa mal en
  el celular y con lector de pantalla) y escribir el número de posición (más fácil equivocarse).
- **Eliminar**: `GET /secciones/{id}/eliminar` muestra la confirmación con cuántos productos
  quedarán sin sección, y su `POST` elimina. Descartado: el diálogo `confirm()` de JavaScript.
- **Asignar**: en el detalle del producto, un selector con «Sin sección» y las secciones del
  negocio, y «Guardar» (`POST /productos/{id}/seccion`), sin depender de PED-97. Una sección o un
  producto de otro negocio responde 404, igual que uno inexistente (FR-021); la llave compuesta lo
  impide también en la base.
- **El catálogo agrupado**: `catalog_view` arma los grupos en el servicio: las secciones en su
  orden (posición y, a igualdad, id), «Otros» al final, y solo las que tienen algún producto
  disponible (escenario 4: se cuenta con `list_quotable_items`, no con los productos de la
  sección). Sin ningún producto disponible con sección, una sola lista sin títulos (escenario 3).
  Los títulos llevan el ancla `#s-{id}` (`#s-otros` para «Otros»), y la fila de saltos aparece
  con dos grupos o más: con uno solo no hay a dónde saltar.
- **La sección activa en guayaba (RD-3)** (aprobado por el autor el 2026-12-25): sin JavaScript se
  marca la sección **a la que se saltó**, con `:target` y `:has()`. Cada sección es un
  `<section id="s-{id}">` con su título y sus tarjetas, y la plantilla genera por cada una la regla
  `main:has(#s-{id}:target, #s-{id} :target) a[href="#s-{id}"]`: marca el salto a la sección y
  también la sección que contiene la tarjeta `#p-{id}` a la que vuelve la redirección sin HTMX. Los
  títulos llevan `scroll-margin-top` para que la barra fija no los tape. Lo que no se puede sin
  JavaScript es seguir la sección visible al desplazarse (el prototipo lo hace con un `onscroll`).
  Con HTMX, el primer toque pierde la marca, porque `hx-push-url` cambia la dirección y el `:target`
  deja de existir; se acepta: el salto es opcional y el título de cada sección se ve al llegar.
- **Las rutas del dueño**: `app/routers/sections.py`, con el convertidor `{section_id:int}` en la
  ruta y no solo el tipo del parámetro: con solo el tipo, si `/secciones/{section_id}` se declara
  antes, `POST /secciones/orden` coincide con ella y FastAPI responde 422 en vez de pasar a la ruta
  siguiente; con el convertidor, «orden» no coincide. El negocio sale solo de `BusinessIdDep`; la guarda de
  PED-112 no se amplía. Todas exigen sesión, y `test_sin_sesion_toda_ruta_no_publica_redirige_al_login`
  las cubre sin cambiarla.
- **Límite de secciones**: 20 por negocio (FR-019, aprobado por el autor el 2026-12-25). Al
  llegar al límite, crear otra se rechaza con `SectionLimitError` y el mensaje «Ya tienes 20
  secciones, el máximo. Elimina una que no uses para crear otra.». Se comprueba en el servicio,
  contando las secciones del negocio antes de guardar. **Riesgo aceptado** (autor, 2026-12-25):
  dos creaciones simultáneas podrían pasar las dos la cuenta y dejar 21. Con un solo dueño por
  negocio, que crea secciones de a una desde su página, no ocurre en la práctica, y una sección de
  más no rompe nada: el catálogo la muestra igual. No se agrega bloqueo (como el `UPDATE … RETURNING`
  del contador de enlaces) porque sumaría complejidad sin un caso real; se revisa si un negocio llega
  a tener varios administradores.

### R14. Fotos (historia 2, ADR 0008)

- **Tabla `product_photo`**: `(id, business_id, product_id, content BYTEA, media_type, photo_key)`,
  con `UNIQUE (product_id, business_id)` (una foto por producto) y la llave compuesta al producto.
  La lista del catálogo no carga las imágenes (ADR 0008).
- **Dirección de la foto**: `/fotos/{photo_key}`, donde `photo_key` es aleatorio y cambia con cada
  foto nueva. Se sirve con `Cache-Control: public, max-age=31536000, immutable`, así que una foto
  cambiada tiene otra dirección (escenario 2). Una llave de otro negocio, o inexistente, responde
  404.
- **Subida**: JPEG, PNG o WebP de hasta 10 MB. Se lee el tipo real del archivo, no la extensión.
  Se reduce a WebP de 150 KB como máximo, bajando la calidad y el tamaño por pasos, sin EXIF ni
  metadatos (escenario 5).
- **Dependencia nueva, solo en la parte C**: Pillow, para decodificar, reducir y quitar los
  metadatos. Se justifica en ese PR (principio IV). La biblioteca estándar no decodifica JPEG,
  PNG ni WebP.
- **Imagen genérica**: un SVG en línea, así que no hace falta una ruta más.
