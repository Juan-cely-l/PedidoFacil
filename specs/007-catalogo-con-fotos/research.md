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

Lo que sigue es la ampliación del diseño de la parte C (2026-12-26). Lo que ya decían R14 y el
ADR 0008 se conserva, salvo la dirección de la foto, que cambió el autor el 2026-12-26 (punto e).

- **a. Pillow, la única dependencia nueva** (principio IV; se justifica también en `plan.md`). La
  biblioteca estándar no decodifica JPEG, PNG ni WebP, y FR-017 exige reducir y quitar los datos
  ocultos, así que hace falta un decodificador. Se agrega `pillow>=13.0.0` con `uv add`, solo en la
  rama de la parte C.
  - Versión 13.0.0, del 2026-10-16, para Python 3.11 o superior, con licencia `MIT-CMU`
    (https://pypi.org/pypi/pillow/json, consultado el 2026-12-26).
  - Avisos de seguridad (https://github.com/python-pillow/Pillow/security/advisories, consultado el
    2026-12-26). La 13.0.0 corrige los que tocan lo que se usa aquí: GHSA-8g5g-8vmr-9782 (JPEG con
    `draft()`), GHSA-g4qv-2jxx-769h (EXIF de PNG), GHSA-wqgw-9xfh-qf2g (EXIF y TIFF),
    GHSA-v9pv-5gc8-w2m6 y GHSA-78g4-xqwv-q3g8 (OpenJPEG). Todos dicen «Patched versions: 13.0.0»
    en su página. Sigue abierto GHSA-rr9w-vmjp-9cg9, que afecta hasta la 13.0.0 y se corrige en la
    13.1.0. Está en los operadores de división y módulo de `ImageMath`
    (https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9, consultado el
    2026-12-26), y esta parte no usa `ImageMath`. La 13.1.0 todavía no estaba publicada en PyPI ese
    día.
  - **Superficie mínima**: `Image.open(..., formats=["JPEG", "PNG", "WEBP"])`. Pillow solo prueba esos
    tres decodificadores, así que un archivo TIFF, PSD, PDF o GIF nunca llega a sus decodificadores,
    que concentran la mayoría de los avisos de la lista.
  - Descartados: ImageMagick con Wand y pyvips (exigen una biblioteca del sistema en Render y
    traen una superficie mayor); reducir en el navegador con `canvas` (exige JavaScript propio y el
    servidor igual tendría que desconfiar del archivo).

- **b. La tabla `product_photo` y la lectura del catálogo.** Las columnas están en `data-model.md`,
  parte C. La migración es aditiva: crea solo la tabla, y su `downgrade` la borra y conserva los
  productos. Se prueba en SQLite y en PostgreSQL 18 local, que también prueba el `BYTEA` con una
  foto de 150 KB ida y vuelta, byte a byte. `content` es `LargeBinary`, que es `BYTEA` en
  PostgreSQL y `BLOB` en SQLite.
  - **Listar el catálogo nunca carga el contenido** (ADR 0008). La única consulta de fotos del
    catálogo es:
    `SELECT product_photo.product_id, product_photo.photo_key FROM product_photo WHERE
    product_photo.business_id = :business_id`.
  - `ProductPhoto` no tiene relación con `Product`, para que nada la cargue por accidente.
  - Una prueba escucha `before_cursor_execute` durante `GET /pedir/{token}` y exige que ninguna
    sentencia nombre `product_photo.content`.
  - Descartados: una columna en `product`, porque se cargaría con cada producto, que es lo que el
    ADR evita; una relación con carga perezosa, porque la protección dependería de no tocar el
    atributo.

- **c. La subida segura**, en `app/services/photos.py`, como una función pura. Recibe el archivo y
  devuelve los bytes del WebP o un error. Nada se escribe hasta que la reducción salió bien, así
  que un archivo inválido conserva la foto anterior (escenario 3).
  - **El tipo real**: lo decide Pillow con los tres formatos admitidos. El nombre del archivo y el
    `Content-Type` del navegador no se consultan. Un PNG llamado `.jpg` se acepta como PNG, y un
    texto llamado `.png` se rechaza.
  - **10 MB**: son 10 000 000 bytes. FR-017 dice «hasta 10 MB», y el valor decimal es el que no se
    pasa de ninguna de las dos lecturas (10 MiB serían 10 485 760). Dos controles (ajuste del autor
    del 2026-12-26):
    1. **Antes de procesar el formulario**: responde 413 sin leer el cuerpo si falta
       `Content-Length` (una subida con `Transfer-Encoding: chunked` no lo trae) o si pasa de
       10 016 384 bytes, es decir, 10 MB más 16 384 bytes de margen para los límites y las cabeceras
       del multipart. El formulario solo tiene el archivo, así que el margen sobra.
    2. **Después de procesarlo**: `UploadFile.size` se compara con 10 000 000, porque el margen deja
       pasar un archivo de unos pocos bytes más de 10 MB.

    Si cabe, Starlette guarda en un archivo temporal, y no en memoria, cada archivo de más de 1 MB
    (`spool_max_size` en `starlette/formparsers.py`). Lo rechazado no toca la base, así que la foto
    anterior se conserva.
  - **Bombas de descompresión**: el tope de 40 megapíxeles se revisa con `Image.open`, que solo lee
    la cabecera, antes de `load()`. `Image.open` es perezoso: identifica el archivo, pero los
    píxeles no se leen hasta `load()` (https://pillow.readthedocs.io/en/stable/reference/Image.html,
    consultado el 2026-12-26). Antes de `load()` se comprueba un tope propio de 40 megapíxeles.
    Pillow avisa recién por encima de `MAX_IMAGE_PIXELS` (89 478 485, «approximately 0.25GB for a
    24-bit image») y falla en el doble (misma página). Ese margen es demasiado para una instancia
    gratuita de Render, que tiene 512 MB de RAM (glosario de https://render.com/docs/free,
    consultado el 2026-12-26). 40 megapíxeles admiten las fotos de 12 y de 48 megapíxeles de un
    celular. `MAX_IMAGE_PIXELS` queda con su valor por omisión, porque cambiarlo afecta a todo el
    proceso. Su `DecompressionBombError` se trata como archivo inválido.
  - **Orientación**: `ImageOps.exif_transpose` se aplica antes de reducir. Así la foto queda derecha
    aunque se borre el EXIF.
  - **Reducción por pasos** al WebP: (800 px, calidad 80), (800, 65), (640, 65), (512, 60),
    (384, 55) y (256, 50), lado mayor y calidad. Se guarda el primero que pesa 150 KB o menos:
    150 000 bytes, por la misma razón que los 10 MB. Si ninguno cabe, el archivo se rechaza como inválido.
    - En la prueba, ruido aleatorio a 800 px y calidad 80 pesa unos 277 KB (medido el 2026-12-26
      con Pillow 13.0.0), así que obliga a bajar por pasos. Una foto real queda muy por debajo.
    - La tarjeta muestra la foto a 104 px CSS; 800 px alcanzan para tres píxeles por punto y para el
      detalle del dueño.
    - Los JPEG llaman a `draft("RGB", (800, 800))` antes de `load()`. Así se decodifican ya
      reducidos a 1/2, 1/4 o 1/8 del tamaño, sin bajar de 800 px
      (https://pillow.readthedocs.io/en/stable/handbook/image-file-formats.html, consultado el
      2026-12-26), lo que baja la memoria. La prueba lo comprueba con un espía sobre `draft`.
  - **Sin metadatos**: se guarda sin pasar `exif`, `icc_profile` ni `xmp`, las opciones con que el
    WebP de Pillow incluye esos datos (misma página). La prueba lo comprueba sobre lo guardado.
    Medido el 2026-12-26: un JPEG con EXIF de ubicación y orientación, y con perfil ICC, sale sin
    `exif` ni `icc_profile`.
    - El perfil de color se descarta sin convertir a sRGB, así que una foto en Display P3 puede
      verse un poco menos saturada. Convertir con `ImageCms` está en Pillow, pero no hace falta
      para un catálogo (YAGNI).
  - **Animaciones**: de un PNG o un WebP animado se toma el primer cuadro.
  - **Reemplazar** (ajuste del autor del 2026-12-26): `set_photo` reduce la foto antes de tocar la
    base. Si el producto ya tiene foto, actualiza esa misma fila (contenido, tipo, llave nueva y
    `updated_at`) en vez de borrar e insertar, así que reemplazar nunca choca con
    `UNIQUE (product_id, business_id)`.
  - **Riesgo aceptado**: dos primeras subidas simultáneas del mismo producto podrían pasar las dos
    la búsqueda sin foto, y la segunda chocaría con esa restricción en el INSERT. No se maneja ese
    `IntegrityError`:
    - Solo el dueño sube fotos, desde la página del producto, de a una.
    - El choque no deja datos a medias: la base guarda la primera, y la segunda termina en la página
      de error de la base («No pudimos completar la operación. Inténtalo de nuevo»), como cualquier
      falla de la base.
    - Al reintentar, el producto ya tiene foto y se reemplaza sin choque.
    - Manejarlo exigiría código sin una prueba que lo pidiera.

    Se revisa si un negocio llega a tener varios administradores, como el límite de secciones
    (R13).
  - **Mensajes** (FR-025, RD-4), en el detalle del producto, con `role="alert"`, ícono y texto:
    - tipo no admitido o archivo dañado: 422, «Ese archivo no es una foto JPEG, PNG o WebP. Elige
      otra foto.»;
    - más de 40 megapíxeles: 422, «La foto es demasiado grande. Elige una de menor resolución.»;
    - más de 10 MB: 413, «La foto pesa más de 10 MB. Elige una más liviana.».
  - Descartados: confiar en la extensión o en el tipo que manda el navegador (los dos se falsifican);
    `Image.verify()` (no sirve para cargar después y no protege de las bombas); un tope fijo de
    lado en vez de megapíxeles (rechaza panorámicas que caben en memoria).

- **d. El formulario.** En el detalle del producto: `<form method="post"
  action="/productos/{id}/foto" enctype="multipart/form-data">` con
  `<input type="file" name="photo" accept="image/jpeg,image/png,image/webp" required>`, y «Quitar
  foto» en otro formulario. Sin `capture`: MDN dice que si falta, «the user agent is free to decide
  on its own what to do», y que en un sistema con cámara se ofrece elegir «from an existing file or
  the creating of a new one»
  (https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/input/file y
  https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Attributes/capture, consultados el
  2026-12-26). `capture` pide la cámara directamente y dejaría fuera la galería. `accept` es solo
  una ayuda: «doesn't validate the types of the selected files» (misma página), así que el servidor
  valida igual.
  - `python-multipart` 0.0.33 ya está, por `fastapi[standard]` (`uv tree --invert --package
    python-multipart`); no se agrega nada.
  - La ruta procesa el formulario ella misma (`await request.form(max_files=1, max_fields=1)`)
    para poder mirar `Content-Length` antes (punto c).
  - Descartado: subir con HTMX o con JavaScript (el formulario clásico ya funciona en el celular, y
    el detalle del dueño no usa HTMX).

- **e. Servir la foto: `GET /fotos/{business_id:int}/{photo_key}`** (decisión del autor del
  2026-12-26).
  - Busca por negocio y llave, así que una llave con otro negocio, o inexistente, responde 404,
    como pide el ADR 0008 («mostrar una foto también exige conocer su negocio»). Cuando llegue
    PED-114, la consulta ya trae el negocio que necesita Row-Level Security.
  - `photo_key` es `secrets.token_urlsafe(16)`: 22 caracteres, que caben en `VARCHAR(32)`. La
    llave se valida con su formato exacto, `[A-Za-z0-9_-]{22}`, antes de consultar la base, como el
    token del catálogo. Una llave que no tiene ese formato responde 404 sin ninguna consulta, y la
    prueba lo comprueba contando las sentencias.
  - Responde `image/webp` con `Cache-Control: public, max-age=31536000, immutable` y
    `X-Content-Type-Options: nosniff`. Una foto nueva tiene otra llave, así que la anterior deja de
    existir y responde 404 (escenario 2).
  - `"/fotos/"` entra en `PUBLIC_PREFIXES`, y la lista duplicada `EXPECTED_PUBLIC_PREFIXES` de
    `test_route_protection.py` se actualiza también, como pide su propio comentario («ampliar lo
    público exige tocar dos sitios»). `POST /productos/{id}/foto` y
    `POST /productos/{id}/foto/eliminar` quedan bajo `/productos/`, así que esa prueba los sigue
    recorriendo como protegidos, sin cambios.
  - El id numérico del negocio se ve en la dirección de la imagen. No permite nada sin la llave, y
    FR-003 se refiere al enlace del catálogo, que sigue sin exponerlo.
  - El registro de accesos no oculta `/fotos/…`: la llave no es un secreto, porque la foto es pública
    (RD-2).
  - Descartados: `/fotos/{photo_key}` solo con la llave (no hay negocio con qué comparar y PED-114
    necesitaría una excepción); `/pedir/{token}/fotos/{photo_key}` (cada enlace nuevo vuelve a
    descargar todas las fotos, el token va en más direcciones y el detalle del dueño necesitaría
    otra ruta).

- **f. La imagen genérica**: un `<svg>` en línea de 104 × 104, gris neutro, con un pictograma
  simple, `role="img"` y `aria-label` con el nombre del producto (FR-007). Se puede pedir igual
  (escenario 4) y no agrega peticiones. La foto real lleva `alt` con el nombre, `width` y `height`
  de 104 (sin saltos de diseño al cargar), `decoding="async"` y, desde la quinta tarjeta,
  `loading="lazy"`. Descartados: un PNG genérico servido por una ruta (una petición más); `alt=""`
  (FR-007 pide el nombre).

- **g. SC-006** (30 fotos, primera pantalla en menos de 3 s en 4G), sin herramienta nueva:
  - **Automática**: con 30 productos con foto de 150 KB, el HTML del catálogo pesa menos de 60 KB,
    cada `<img>` tiene `width` y `height`, solo las cuatro primeras se cargan sin `loading="lazy"`
    y ninguna foto guardada pasa de 150 KB. Es lo que la página controla: la primera pantalla pide
    el HTML, Pico.css, Figtree y como mucho cuatro fotos.
  - **Manual**, en `quickstart.md`: Chrome DevTools trae los perfiles «fast 4G» y «slow 4G»
    (https://developer.chrome.com/docs/devtools/network/reference#throttling, consultado el
    2026-12-26). Esa página no da sus cifras. Con la aplicación despierta, la caché desactivada y
    «Slow 4G», el panel Performance debe mostrar el *Largest Contentful Paint* en menos de 3 s.
    Chrome no es una dependencia del proyecto. Como DevTools no publica las cifras de sus
    perfiles, «4G» queda como «Slow 4G», el más lento de los dos: si cumple ahí, cumple en el
    otro.
  - Descartado: Lighthouse en la CI o Playwright (herramientas nuevas: se preguntaría al autor, R9).

### R15. Acabado visual de la página del cliente (parte C)

Fuente visual: el prototipo que aprobó el autor (`prototipo-pedido.html`, fuera del repositorio).
Solo se toma su aspecto: nada de su JavaScript.

- **h. Lo que se toma**, en el catálogo, el resumen y la confirmación:
  - Figtree en 400, 600 y 800.
  - **La tarjeta**: una cuadrícula con la foto cuadrada de 104 px, redondeada en sus cuatro
    esquinas (16 px, como el prototipo; corrección del autor del 2026-12-27), y al lado el nombre en
    negrita y el precio en gris.
    - Con presentaciones, «Elige el tamaño» o el texto de su tipo («el sabor», «el peso», «el
      color», «la marca»), y una fila por presentación con su valor y su precio.
    - Si mezcla tipos, «Elige una opción».
    - El tipo sale del rótulo de la variante (`Tamaño: Mediana`), que arma `ProductVariant.label`
      con las etiquetas de `VariantKind`.
    - El nombre accesible de cada botón no cambia («Agregar Torta de chocolate — Tamaño: Mediana»).
  - **Los botones de la tarjeta**: «Agregar» suave (fondo guayaba muy claro y texto guayaba). Con
    cantidad, el contador «− n +» en una píldora guayaba, con «Quitar» al lado.
  - **Las secciones** como píldoras en una fila que se desplaza de lado y queda fija arriba
    (`position: sticky`). La activa va en guayaba, con la regla `:target`/`:has()` de la parte B.
  - **La barra de abajo**: «Ver pedido (n)» y el total, en un botón grande.
  - **El resumen**: el total grande, «Domicilio» y «Lo recojo» como dos botones grandes (los mismos
    radios de hoy, con su `label` como botón) y «Pedir cotización» abajo.
  - **La confirmación**: el resumen y «Pedir algo más», con el mismo acabado.

  **Lo que no se toma**: el seguimiento de la sección visible al desplazarse (exige JavaScript),
  el marco del celular, el chat simulado y el fondo rosado, que es del marco de la maqueta.

- **i. Figtree desde la propia aplicación.**
  - **El archivo**: `figtree-latin-wght-normal.woff2` (19 472 bytes) del paquete
    `@fontsource-variable/figtree` 6.0.0, con licencia `OFL-1.1`
    (https://data.jsdelivr.com/v1/packages/npm/@fontsource-variable/figtree@6.0.0 y su
    `package.json`, consultados el 2026-12-26). Es la fuente variable, con un eje `wght` de 300 a
    900 (https://github.com/google/fonts/blob/main/ofl/figtree/METADATA.pb, consultado el
    2026-12-26), así que un solo archivo da los tres pesos.
  - **La licencia**: SIL Open Font License 1.1, «Copyright 2022 The Figtree Project Authors»
    (https://github.com/google/fonts/blob/main/ofl/figtree/OFL.txt, consultado el 2026-12-26). Junto
    al woff2, en `app/static/fuentes/`, van el texto de la licencia (`OFL.txt`) y su origen
    (`ORIGEN.md`): paquete, versión, la URL de descarga y la fecha.
  - **Cómo se sirve**: `GET /fuentes/figtree-latin-wght-normal.woff2`, en `app/routers/fonts.py`, una `APIRoute` que lee el
    archivo del repositorio, con `font/woff2` y `Cache-Control: public, max-age=31536000,
    immutable`. Es una ruta pública exacta en `PUBLIC_PATHS`, no un prefijo. La prueba de RD-2 la
    ve como cualquier ruta, y su lista duplicada `EXPECTED_PUBLIC` se actualiza.
  - **Cómo se usa**: `@font-face` con `font-display: swap`, y
    `font-family: Figtree, system-ui, sans-serif` como respaldo.
  - **Por qué así**: la fuente sale del mismo origen, así que no hay un servicio nuevo, nadie
    externo ve la visita y el token tampoco sale (las páginas ya llevan `Referrer-Policy:
    no-referrer`).
  - **Las tildes**: el subconjunto «latin» se verifica a mano en `quickstart.md` (tildes, «ñ»,
    «¿» y «¡»).
  - Descartados: Google Fonts (otro servicio que ve la IP de cada cliente); montar `StaticFiles`
    (queda fuera del mecanismo de dependencias, y la prueba de RD-2 recorre solo `APIRoute`); tres
    archivos de peso fijo (tres descargas en vez de una).

- **j. Pico sigue siendo la base** (RD-1). El acabado son variables y reglas propias encima de
  Pico, en un solo lugar: el `<style>` de `catalog_page/layout.html`.
  - Los `<style>` sueltos de `summary.html` y `done.html` pasan ahí.
  - Las variables propias llevan el prefijo `--pf-`: superficie, texto, gris, línea y guayaba
    suave, en claro y en oscuro.
  - **RD-3 se mantiene**: guayaba solo en lo que se toca y en la sección activa.
    - El guayaba de los botones sigue saliendo de `--pico-primary`, que hoy solo se define en
      `button`, `[role="button"]` e `input[type="radio"]`.
    - «Agregar» toma su texto de `--pf-agregar`, que se define dentro de la regla de lo que se
      toca: `#c4183c` en claro y `#ffb3c2` en oscuro (punto l).
    - **Dos piezas nuevas llevan guayaba sin ser un botón**: la píldora del contador
      (`.producto .cantidad`, que envuelve «−» y «+») y la opción de entrega elegida
      (`.entrega label:has(input:checked)`). Las dos son lo que se toca.
    - La prueba `test_rd3_el_guayaba_solo_va_en_lo_que_se_toca_y_en_la_seccion_activa`
      (`tests/integration/test_catalog_sections.py`) solo admite los tres selectores de hoy y la
      sección activa. **Se propone agregar esos dos selectores a su lista `TOUCHABLE`**, con su
      motivo en el docstring. No contradice la especificación: la prueba es más estricta que RD-3.
      Se le muestra al autor antes de tocarla.

- **k. La fila de secciones fija arriba.** Con `position: sticky; top: 0`, la fila taparía lo que
  queda debajo de ella al saltar. Por eso `.seccion` y también `.producto` llevan
  `scroll-margin-top` igual a la altura de la fila más un margen. La redirección sin HTMX salta a
  `#p-{id}`, y la tarjeta no debe quedar debajo de la fila. La prueba lo exige para los dos
  selectores.

- **l. Modo oscuro y contraste.** Medido el 2026-12-26 con la fórmula de WCAG 2.1, «(L1 + 0.05) /
  (L2 + 0.05)» con la luminancia relativa de sRGB y el umbral 0.04045
  (https://www.w3.org/TR/WCAG21/#dfn-contrast-ratio y
  https://www.w3.org/TR/WCAG21/#dfn-relative-luminance, consultados el 2026-12-26). El mínimo para
  texto es 4,5:

  | Uso | Texto sobre fondo | Contraste |
  |---|---|---|
  | Botón guayaba, claro | `#ffffff` sobre `#c4183c` | 5,93 |
  | Botón guayaba, oscuro | `#ffffff` sobre `#cf2c4e` | 5,09 |
  | «Agregar» suave, claro | `#c4183c` sobre `#fdeaee` | 5,13 |
  | «Agregar» suave, oscuro | `#ffb3c2` sobre `#3d1a22` | 9,11 |
  | Descartado: el guayaba oscuro de RD-3 sobre el fondo suave oscuro | `#cf2c4e` sobre `#3d1a22` | 3,01 |
  | Precio en gris, claro | `#6b5b56` sobre `#ffffff` | 6,45 |
  | Precio en gris, oscuro | `#bfaea8` sobre `#13171f` | 8,41 |
  | Texto, claro | `#241a17` sobre `#ffffff` | 17,00 |
  | Texto, oscuro | `#ffffff` sobre `#13171f` | 17,95 |
  | Píldora de sección, claro | `#241a17` sobre `#fdeaee` | 14,72 |
  | Píldora de sección, oscuro | `#f7efec` sobre `#3d1a22` | 13,52 |

  - En oscuro, la superficie se fija en `#13171f` con una variable propia, para no depender del
    valor interno de Pico.
  - En oscuro, «Agregar» usa `#ffb3c2` en vez de `#cf2c4e`. El tono oscuro de RD-3 sobre la
    superficie suave da 3,01, por debajo de 4,5. Por eso su color va en una variable propia,
    `--pf-agregar`, y la prueba calcula el contraste con esta fórmula a partir de los valores del
    CSS, en claro y en oscuro.
  - El modo se elige con `prefers-color-scheme`, como hoy.

- **m. Lo que no se toca**: `base.html` y las plantillas del dueño, que son de PED-119. La única
  página del dueño que cambia es el detalle del producto, para subir y quitar la foto, con los
  estilos actuales de Pico.
