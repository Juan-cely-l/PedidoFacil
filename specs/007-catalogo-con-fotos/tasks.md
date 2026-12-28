---
description: "Tareas de PED-118 · HU-25 Catálogo con fotos (partes A, B y C)"
---

# Tareas: PED-118 · HU-25 Catálogo con fotos

**Entrada**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/](contracts/), [quickstart.md](quickstart.md).

**Entrega**: tres partes, cada una con su propio PR. **Esta rama implementa solo la parte A**; las
partes B y C quedan planeadas para que el diseño sea coherente.

**Pruebas**: obligatorias (TDD estricto, principio I). Cada ciclo sigue estos pasos:

1. **Rojo**: se escriben las pruebas del ciclo. Lo que todavía no existe se crea como esqueleto con
   la firma tipada y `raise NotImplementedError`, o como modelo sin migración. Nunca debe fallar
   por importación, sintaxis o configuración.
2. Se corre `uv run pytest` y se muestra que **cada** prueba nueva falla por la razón que indica la
   tarea.
3. **⛔ ALTO**: el autor revisa las pruebas. Con su aprobación, commit `test(PED-118): …`.
4. **Verde**: el código mínimo. Con `uv run pytest`, `uv run ruff check .` y `uv run mypy` en
   verde, commit `feat(PED-118): …`.
5. **Mutación**: después del commit verde, cada prueba marcada **(regresión)**, que no tuvo rojo
   natural, se verifica rompiendo a propósito el código que debe detectar. Se restaura solo el
   archivo mutado, que estaba limpio antes de mutar. La fecha, la mutación y el fallo exacto van
   en su docstring, en un commit `test(PED-118): evidencia de mutación …`.
6. **Refactor** si hace falta, con las mismas comprobaciones: commit `refactor(PED-118): …`.

**Reglas**:

- `git add` siempre con rutas explícitas, y antes de cada commit `git diff --cached --stat`.
- Nunca entran `.kin/`, `.agents/`, `.codex/`, `AGENTS.md`, `.gitattributes`, `.env`, `.mcp.json`
  ni `skills-lock.json`. Nunca `--no-verify`.
- Ninguna prueba toca producción ni llama de verdad a Gemini, Telegram o WhatsApp.
- Si una prueba existente contradice la especificación, se muestra con la explicación antes de
  tocarla.

## Formato: `[ID] [P?] [Historia] Descripción`

- **[US1]** pedir tocando; **[US2]** fotos; **[US3]** secciones; **[US4]** otro canal.
- **⛔ ALTO**: revisión obligatoria del autor.

---

## Preparación

- [x] T001 Comprobar que `main` tiene PED-117 (b794dd1) y que la copia está limpia; crear `feature/PED-118-catalogo-con-fotos` y apuntar `.specify/feature.json` (no versionado) a `specs/007-catalogo-con-fotos`.
- [x] T002 Línea base: pytest (1117 pasan, 1 omitida, 99,69 %), ruff check, ruff format --check y mypy, todo en verde.

---

# Parte A: historia 1 y canal de prueba (SC-005) 🎯 esta rama

**Objetivo**: con productos sin foto ni sección, el cliente abre el enlace que le dio el bot, elige
dos productos y pide la cotización en 5 toques. La cotización se guarda sin la IA, el resumen llega
a su chat (por Telegram o por el canal de prueba) y el dueño recibe el aviso.

### Ciclo A1: modelo y migración (FR-013, R7, R11)

- [x] T003 [US1] Rojo: modelos sin migración:
  - `CatalogLink` en `app/models/catalog_link.py`, con las columnas, `CHECK` y llaves de [data-model.md](data-model.md);
  - en `app/models/quote.py`: `Quote.origin` (`QuoteOrigin`: `mensaje` o `catalogo`, por defecto `mensaje`), `Quote.order_key` con `UNIQUE (business_id, order_key)`, `Quote.catalog_link_id` (nulo, sin llave foránea) y `AiOutcome.NOT_USED = "not_used"`.

  Pruebas en `tests/integration/test_migrations.py`:
  - (a) `test_migraciones_coinciden_con_los_modelos` ya existe y debe fallar por las diferencias;
  - (b) `upgrade` crea `catalog_link` y las columnas nuevas, y una cotización existente queda con `origin = 'mensaje'`;
  - (c) el `CHECK` admite `not_used` y rechaza un valor desconocido;
  - (d) `downgrade` borra todo lo nuevo y convierte `not_used` en `disabled`;
  - (e) `CHECK quote_count BETWEEN 0 AND 5` y el `CHECK` de `channel`.

  En `tests/integration/test_migrations_postgres.py` (nuevo, se omite sin `TEST_POSTGRES_URL`): (f) `upgrade` y `downgrade` de la parte A en PostgreSQL 18 local.

  Fallo esperado: las tablas y columnas no existen y la comparación con los modelos reporta diferencias.
- [x] T004 [US1] ⛔ ALTO del rojo A1. Commit `test(PED-118): …` con los modelos y las pruebas.
- [x] T005 [US1] Verde: la migración `migrations/versions/20261223_5d0c3e7a9b21_catalogo_por_enlace.py`, aditiva, con `batch_alter_table` para SQLite. Correr (f) contra PostgreSQL 18 local en Podman, con `TEST_POSTGRES_URL` solo como variable del comando, y apagar Podman al terminar. Commit `feat(PED-118): …`.
  - **Hecho** (f3511fe rojo, a34dfb1 verde). La prueba de PED-112 `test_la_reversion_con_dos_negocios_falla_y_no_cambia_nada` se ajustó con aprobación del autor: baja primero a `281a92525a72` y toma ahí la foto de «antes», porque ahora hay una migración encima. `docs/despliegue.md` registra lo que pierde la reversión.

### Ciclo A2: enlaces (FR-003, FR-004, FR-005, FR-021, R1)

- [x] T006 [US1] Rojo: esqueleto `app/services/catalog_links.py` (`issue_link`, `resolve_link` y `purge_expired_links`, las constantes `LINK_LIFETIME` y `LINK_MAX_QUOTES`) y `app/repositories/catalog_links.py`. Pruebas en `tests/unit/test_catalog_links.py`:
  - (a) el token tiene al menos 43 caracteres URL-safe y dos emisiones dan tokens distintos;
  - (b) en la base solo está `sha256(token)`: ninguna columna contiene el token;
  - (c) `resolve_link` lo encuentra antes de las 23 h y devuelve `None` justo a las 23 h (time-machine);
  - (d) un token inventado, uno vencido y uno con formato inválido dan el mismo `None`;
  - (e) **el chat ya no existe después del vencimiento**: emitir, avanzar 23 h, abrir cualquier otro enlace y comprobar que la fila con ese `chat_ref` ya no está;
  - (f) el enlace guarda su negocio, y un enlace del negocio 2 resuelve con `business_id = 2`;
  - (g) los logs no contienen el token, el hash, el chat ni el usuario;
  - (h) ~~al arrancar la aplicación se borran los vencidos~~: **retirada** el 2026-12-23 (c88a536). Choca con la especificación 001, SC-008 (el arranque no toca la base, para que Neon pueda suspenderse); el borrado queda al emitir y al abrir un enlace (research R1);
  - (i) en `tests/integration/test_catalog_links_postgres.py` (se omite sin `TEST_POSTGRES_URL`): con time-machine y fechas con zona, el enlace sirve a las 23 h menos 1 s, ya no sirve a las 23 h, y el borrado conserva el vigente.

  Fallo esperado: `NotImplementedError`.
- [x] T007 [US1] ⛔ ALTO del rojo A2. Commit.
- [x] T008 [US1] Verde de los enlaces. Commit.
- [x] T009 [US1] Mutación de las regresiones de A2, si alguna pasó antes del verde (por ejemplo (d), con `None` del esqueleto). Evidencia y commit.
  - **Hecho**: 02cf1d6 rojo (con la prueba del arranque y la de PostgreSQL con time-machine), c88a536 retira las pruebas del borrado al arrancar (especificación 001, SC-008), 4416577 verde, 4ae039a evidencia.

### Ciclo A3: selección y precios (FR-006, FR-008, FR-009, FR-021, R4, R6)

- [x] T010 [US1] Rojo: esqueleto `app/services/catalog_orders.py` (`parse_selection`, `price_selection` y los tipos `CatalogSelection` y `PricedSelection`). Pruebas en `tests/unit/test_catalog_orders.py`:
  - (a) `parse_selection` lee `7x2` y `7:3x1`, descarta entradas inválidas, cantidades fuera de 1–999 y repetidos, y se queda con 30 ítems como máximo;
  - (b) `price_selection` toma la etiqueta y el precio de `list_quotable_items`, y suma el total en pesos enteros;
  - (c) un producto con presentaciones solo se cotiza por presentación, y una presentación sin precio propio usa el precio vigente de su producto (regla de `effective_price`);
  - (d) un ítem desactivado o de otro negocio va a «no disponibles» y no suma (FR-021).

  Fallo esperado: `NotImplementedError`.
- [x] T011 [US1] ⛔ ALTO del rojo A3. Commit.
- [x] T012 [US1] Verde. Commit. Si alguna prueba de A3 pasó contra el esqueleto, se verifica por mutación con evidencia en su docstring, en un commit aparte.
  - **Hecho**: dbe94cb rojo (con la presentación sin precio propio), 368265a verde, 73c0a89 evidencia.

### Ciclo A4: el pedido (FR-009 a FR-012, SC-002, SC-003, R5, R6, R7)

- [x] T013 [US1] Rojo: esqueleto de `place_catalog_order` y de los tipos de `CatalogOrderResult`. Pruebas en `tests/unit/test_catalog_orders.py`:
  - (a) guarda con `origin = 'catalogo'`, `ai_outcome = 'not_used'` y el siguiente número del negocio, con todas las líneas listas, sin por revisar, y la entrega (escenario 6, SC-002);
  - (b) **no consulta la IA**: en `tests/unit/test_arquitectura_canales.py`, con `ast`, `app/services/catalog_orders.py` no importa `pydantic_ai`, `app.services.quote_ai` ni `app.services.quotes` (reemplaza la prueba de la firma, por decisión del autor). La prueba de punta a punta con la IA desactivada es A7 (q);
  - (c) el total vigente distinto de `seen_total` → `PriceChanged`, sin guardar ni subir el contador ni el número;
  - (d) un ítem que dejó de estar → `ItemsUnavailable` con su etiqueta, sin guardar;
  - (e) **el mismo `order_key` dos veces → una sola cotización**: la segunda vez es `AlreadyPlaced` y el contador no cambia. El `order_key` se comprueba **antes** que el límite y que el precio: el doble toque del quinto pedido da `AlreadyPlaced` y no `LinkLimitReached`, y reintentar un pedido ya guardado después de un cambio de precio da `AlreadyPlaced` con la cotización original;
  - (f) **el sexto pedido con el mismo enlace → `LinkLimitReached`**, y el número del negocio no cambia;
  - (g) selección vacía → `EmptySelection`;
  - (h) FR-021: con el enlace del negocio 2 y un ítem del negocio 1 → `ItemsUnavailable`.

  En `tests/integration/test_catalog_links_postgres.py` (nuevo, se omite sin `TEST_POSTGRES_URL`): (i) 10 pedidos simultáneos con `order_key` distintos sobre un enlace con 0 dejan exactamente 5 cotizaciones y `quote_count = 5`; (j) 2 pedidos simultáneos con el **mismo** `order_key` dejan 1 cotización y 1 `AlreadyPlaced`, sin errores, con el contador en 1 y el número del negocio subido una sola vez.

  Fallo esperado: `NotImplementedError`.
- [x] T014 [US1] ⛔ ALTO del rojo A4. Commit.
- [x] T015 [US1] Verde de `place_catalog_order` (contrato [catalog-links.md](contracts/catalog-links.md), pasos 1 a 8). Correr (i) y (j) en PostgreSQL 18 local. Commit.
  - **Hecho**: 4e10d15 y 398901d rojo, e845cac verde, 3cd232e evidencia de 9 mutaciones. Decisiones del autor: el `order_key` va primero; **opción A**: `place_catalog_order` recibe `business_id` por nombre y lanza `ValueError` si no es el del enlace, así que la guarda de PED-112 `test_solo_el_puente_conoce_el_negocio_1` pasa sin tocarla; un `IntegrityError` solo se convierte en `AlreadyPlaced` si existe la cotización con ese `order_key`. `item_key` y `MAX_LINES` pasaron a los modelos.
- [x] T016 [US1] Mutación:
  - para (f) y (i): quitar `quote_count < 5` del `UPDATE` en PostgreSQL;
  - para (e): quitar el `UNIQUE (business_id, order_key)` del modelo o el manejo de `IntegrityError`;
  - para (c): comparar con el total guardado en lugar del vigente;
  - para (b): importar `app.services.quotes` en `catalog_orders.py`;
  - para el orden: comprobar el `order_key` después del límite o del precio.

  Evidencia y commit.

### Ciclo A5: textos, botón y canales (FR-001, FR-020, R2, R3, R10)

- [x] T017 [US1] Cambiar las 4 pruebas existentes que exigen `/catalogo` y contradicen FR-001, como aprobó el autor el 2026-12-23: `tests/unit/test_telegram_replies.py:89` y `:261` afirman que el texto no tiene ningún comando (`re.search(r"/\w+", text) is None`); `tests/integration/test_telegram_webhook.py:235` y `:357` afirman además el botón «Ver catálogo» en `reply_markup`. No se usa «no contiene /». **Cómo quedó**: las dos de respuestas, en el rojo de A5 (57c4d0a). Las dos del webhook se partieron: la parte del texto sin comandos (regex) va en A5 (f86c500), porque el texto cambia en el verde de A5 y sin ella la suite no pasaba; la parte del botón «Ver catálogo» en `reply_markup` va en el **rojo de A6** (T021), cuando el adaptador lo agrega.
- [x] T018 [US1] Rojo. En `tests/unit/test_telegram_replies.py`:
  - (a) `start_text(has_catalog=True)` y `NO_ORDER_TEXT` no contienen «/» y mencionan «Ver catálogo»;
  - (b) `start_text(has_catalog=False)` no menciona el botón;
  - (c) `catalog_summary_text(quote)` trae cada línea, el total igual a `quote_total(quote)` y no trae ids ni enlaces internos;
  - (d) `owner_notice` de una cotización del catálogo (`not_used`) **no dice «la IA no pudo procesarla»** y usa `channel_label`;
  - (d2) `ai_failed` es falso con `ok` y con `not_used`, y verdadero con `timeout`, `provider_error`, `invalid_output` y `disabled`; `quote_reply` de una cotización `not_used` no responde «Recibimos tu mensaje; el dueño lo revisará.»;

  En `tests/unit/test_channels.py` (nuevo):
  - (e) `TelegramBot.send_message` con `reply_markup` lo envía en el JSON y sin él no envía la clave (`MockTransport`);
  - (f) `TelegramSender.send_with_catalog_button` usa `web_app` con un chat privado y `https`;
  - (g) usa `url` en un grupo o con `http`;
  - (h) el texto del botón es «Ver catálogo».

  Esqueletos con `NotImplementedError`.
- [x] T019 [US1] ⛔ ALTO del rojo A5. Commit.
- [x] T020 [US1] Verde. Commit. Si alguna prueba de A5 pasó contra el esqueleto, se verifica por mutación con evidencia en su docstring, en un commit aparte.
  - **Hecho**: 57c4d0a rojo, f86c500 webhook sin comandos, 10eb71d verde, be4ee46 evidencia (send_message sin teclado y el texto del botón).

### Ciclo A6: el bot entrega el botón (FR-001, FR-014, escenario 1)

- [x] T021 [US1] Rojo en `tests/integration/test_telegram_webhook.py`. Incluye la parte pendiente de T017: `test_start_y_los_comandos_desconocidos_responden_el_saludo` y `test_un_mensaje_sin_pedido_explica_como_pedir_sin_avisar_al_duenio` afirman además el botón «Ver catálogo» en `reply_markup`. Y:
  - (a) un saludo recibe `start_text(has_catalog=True)` con el botón, y se crea un enlace para ese chat y ese negocio;
  - (b) la guía (mensaje sin pedido) y `/catalogo` traen el botón;
  - (c) un pedido en el que nada se reconoció trae el botón;
  - (d) **con el catálogo vacío**, ningún mensaje lleva el botón ni se crea un enlace;
  - (e) **(regresión)** un pedido por texto libre sigue funcionando igual (FR-014);
  - (f) en un grupo, el botón es `url`;
  - (g) los logs no llevan el token ni el chat;
  - (h) con la IA caída, la respuesta («Recibimos tu mensaje…», que ahora invita al catálogo para una cotización exacta) trae el botón y el aviso al dueño no (decisión del autor del 2026-12-24, research R10);
  - (i) el webhook envía por `app.state.channel_senders["telegram"]` (un `RecordingSender` inyectado recibe la respuesta y el aviso, y el bot nada);
  - (j) `create_app` registra solo `"telegram"` con el bot configurado, y nada sin él.

  Decisiones del autor del 2026-12-24: una cotización reconocida responde sin botón ni enlace, y la guía con datos de entrega lleva el botón. `channel_senders` se crea en este ciclo (antes en A7); las pruebas inyectan el bot simulado como hoy, envuelto en un `TelegramSender`.

  Fallo esperado: no hay `reply_markup`, no se crea el enlace, `REVIEW_TEXT` no menciona el catálogo y `channel_senders` no existe.
- [x] T022 [US1] ⛔ ALTO del rojo A6. Commit.
- [x] T023 [US1] Verde en `app/routers/telegram.py`: emitir el enlace con `issue_link` y enviar con `channel_senders["telegram"]`. Commit.
- [x] T024 [US1] Mutación de (e) y de los tres casos de (d) que pasan sin código nuevo (`/catalogo`, saludo y pedido con el catálogo vacío). Evidencia y commit.
  - **Hecho**: e845e52 rojo (22 fallan), d1b6025 verde, bdf1684 evidencia de 3 mutaciones. `app.state.channel_senders` y `RecordingSender` (`tests/doubles.py`) ya existen; A7 solo los usa. El botón va en la última parte de un mensaje partido.

### Ciclo A7: las páginas del catálogo (escenarios 2 a 10, casos límite, SC-004, SC-005, FR-021)

**Partido en tres sub-ciclos** (decisión del autor del 2026-12-24), cada uno con su rojo, su alto, su verde y sus mutaciones. La referencia visual es el prototipo que aprobó el autor (fuera del repositorio): dos pantallas, barra inferior con un único botón principal, tarjetas con «Agregar» y los botones de cantidad, y guayaba solo en lo que se toca. Si choca con la especificación, gana la especificación.

- **A7a** ✅ (`tests/integration/test_catalog_page.py`, más `PUBLIC_PREFIXES` en `test_route_protection.py`): `GET /pedir/{token}`; enlace vigente, vencido, inventado y mal formado (l); selección en la dirección; HTMX (w); escenarios 2, 3, 4, 9 y 10 (a, b, c, la parte de (g) que recarga y la de (h) que deshabilita «Ver pedido»); límite de 30 (y); FR-021 (p).
  - **Hecho**: 2d9e4b1 rojo (27 fallan por `NotImplementedError`; `PUBLIC_PREFIXES` entró en el rojo, por decisión del autor, para no fallar por el 303 al login), 1728eed la ampliación de la guarda (T025b, adelantada de A7b porque el verde de A7a ya toma el negocio del enlace), 439df91 verde, y la evidencia de la mutación de T025b. Ninguna prueba de la página pasó sin código nuevo. `apply_operation` y `catalog_view` viven en `app/services/catalog_orders.py`.
- **A7b** ✅: resumen y pedido: (d), (e), (f), «Seguir eligiendo» de (g), `GET /pedido` sin selección de (h), (i), (j), (k), (n), (o), (v) y (x). T025b ya está hecha.
  - Decisiones del autor del 2026-12-24: «Pedir cotización» es un `POST`; el resumen al chat y el aviso al dueño salen **después del commit**, en `BackgroundTasks` como el webhook, para que la página no espere a Telegram (una prueba ordena el fin de la respuesta y los envíos con un envoltorio ASGI); si el envío falla, la cotización queda y el log lleva solo el tipo de error. Post-redirect-get a `/pedir/{token}/listo/{order_key}`: recargar no repite el pedido ni el envío. El resumen de `/listo` y el del chat salen de la misma función (`catalog_summary_text`), con el total de `quote_total` (SC-004).
  - El fixture `page_app` registra un `RecordingSender` como `"telegram"` y el chat del dueño: con el 503 de (x), las pruebas de A7a lo necesitan.
  - **Hecho**: 9f74958 rojo (22 por `NotImplementedError` y el escenario 8 por aserción), 0db1730 verde, y la evidencia de 6 mutaciones: el envío en segundo plano, la fecha de Colombia (hoy y mañana), el enlace inválido en el resumen y en el `POST`, y el aviso sin chat del dueño. Las dos últimas son regresiones agregadas después del verde, porque su código no tenía prueba. El dueño recibe el aviso por el sender de `"telegram"` sea cual sea el canal del cliente. Pendiente para A7c o para A8: una fecha de entrega con formato inválido en el `POST` hoy da 500 (`DeliveryInput` la rechaza); el campo es `type="date"`, así que solo llega a mano.
- **A7c** ✅: (q), (r), (s), (m), (t) y FR-002 de punta a punta.
  - Agregado por el autor el 2026-12-24: una prueba parametrizada de entradas malformadas en `POST /pedir/{token}/pedido` (fecha con formato inválido, modalidad desconocida, dirección de más de 200 caracteres, `seen_total` no numérico o negativo, `order_key` ausente o mal formado, y `s` con basura). Ninguna responde 500: 422 con una página que dice qué hacer (FR-025), sin guardar ni enviar nada, y el log sin lo que se envió. Las rutas `GET` toleran la basura en `s` y en `op` por diseño (A7a): solo se ignora.
  - **Corrección del `order_key`**: el verde de A7b lo generaba con `token_urlsafe(32)` (43 caracteres), pero research R5 dice `token_urlsafe(16)` (22) y la columna es `VARCHAR(32)`: en PostgreSQL ningún pedido del catálogo se habría guardado. SQLite no aplica la longitud. El rojo de A7c corrige las dos pruebas de A7b que exigían 43 caracteres.
  - Agregado por el autor: `tests/integration/test_catalog_journey_postgres.py` (se omite sin `TEST_POSTGRES_URL`), el recorrido por las rutas contra PostgreSQL 18 con los valores más largos de cada columna nueva (`chat_ref` 64, `customer_username` 64, `token_hash` 64, el `order_key` generado y la dirección de 200). Contra el verde de A7b falló con `psycopg.errors.StringDataRightTruncation` (500). Largos frente a Telegram: el id de chat tiene «at most 52 significant bits» (https://core.telegram.org/bots/api, consultado el 2026-12-24), 17 caracteres con el signo, y cabe en `chat_ref`; ni la Bot API ni https://telegram.org/faq (consultados el 2026-12-24) dan un largo máximo del @usuario, así que se prueba el máximo de la columna (64).
  - Hallado en esa prueba: el manejador de errores de la base (`app/errors.py`) registraba `ruta=POST /pedir/<token>/pedido`. Una prueba exige que el token no llegue al log.
  - **Hecho**: 31b0a5f rojo (12 fallan; la de PostgreSQL, corrida contra PostgreSQL 18.7 local en Podman, con `StringDataRightTruncation`), 6fc549c verde (`fix`: el `order_key` vuelve a `token_urlsafe(16)`, `is_well_formed` en el servicio, 422 con el resumen y qué hacer, y el token oculto en el log de errores de la base), y la evidencia de 9 mutaciones. Las 8 pruebas de PostgreSQL pasan contra el verde. Siguiente: A8.

- [x] T025 [US1] Rojo: `PUBLIC_PREFIXES` en `app/security.py`, y el esqueleto de `app/routers/catalog_page.py` y de sus plantillas. Pruebas en `tests/integration/test_catalog_page.py`:
  - (a) escenario 2: «Agregar» deja cantidad 1, con «+», «−» y «Quitar»;
  - (b) escenario 3: cada presentación con su precio y su «Agregar», y el producto sin botón;
  - (c) escenario 4: la barra muestra la cantidad y el total del servidor;
  - (d) escenario 5 y FR-024: el resumen con la entrega opcional y «Pedir cotización»; los campos de dirección y día están dentro del bloque que aparece solo al elegir domicilio o recoger, y pedir sin ningún dato de entrega funciona;
  - (e) escenarios 6 y 7 y FR-002: sin sesión, sin registro y sin datos de contacto, se guarda sin otra confirmación, `303` a `/listo/{order_key}`, la página muestra el resumen, el canal recibe el mismo texto y el dueño el aviso;
  - (f) escenario 8: el detalle del dueño dice «Llegó por el catálogo» y no muestra el aviso de la IA;
  - (g) escenario 9: «Seguir eligiendo» conserva la selección, y recargar el resumen también;
  - (h) escenario 10: sin selección, «Ver pedido» está deshabilitado y `GET /pedido` redirige al catálogo;
  - (i) caso límite, precio que cambia: `409`, el total nuevo y nada guardado; al confirmar otra vez, se guarda;
  - (j) caso límite, producto que deja de estar: se nombra, se quita y el resto se conserva;
  - (k) caso límite, doble envío del mismo formulario: una sola cotización y el mismo `303`;
  - (l) caso límite, enlace vencido o inventado: el mismo `404` y el mismo texto en los dos;
  - (m) caso límite, enlace reenviado: la página no muestra el chat, el @usuario ni cotizaciones, y el resumen llega al chat original;
  - (n) caso límite, falla el envío al chat: la cotización queda, la página muestra el resumen y el dueño recibe el aviso;
  - (o) el sexto pedido: `429` con un mensaje que dice qué hacer;
  - (p) FR-021: el enlace del negocio 2 solo muestra y cotiza productos del negocio 2;
  - (q) SC-003: todo el recorrido con la IA desactivada (`extractor = None`);
  - (r) SC-004: el total del resumen en el chat es igual al total del detalle del dueño;
  - (s) **SC-005 e historia 4, escenario 1**: con un enlace de `"whatsapp"` y un `RecordingSender` de `tests/doubles.py` inyectado en `app.state.channel_senders`, el resumen llega a ese canal y Telegram no recibe nada para el cliente;
  - (t) los logs no contienen el token, el chat, el @usuario ni las etiquetas del pedido;
  - (u) **(regresión)** el pedido por texto libre en la web sigue igual (FR-014);
  - (v) confirmación: `GET /pedir/{token}/listo/{order_key}` sin sesión responde 200 con el `order_key` de una cotización de ese enlace, y 404 con la página de enlace no válido con un `order_key` de otro enlace o inventado; después del vencimiento (time-machine), 404 también con el propio;
  - (w) HTMX: «Agregar» con `HX-Request` responde solo la tarjeta del producto y la barra (`hx-swap-oob`), y la forma de la página lleva `hx-get`, `hx-push-url="true"` y `hx-target`; sin `HX-Request`, la página entera vuelve con el ancla `#p-{id}` en la acción del formulario; la página carga HTMX con `integrity`;
  - (y) FR-008 en la interfaz: con 30 ítems distintos elegidos, «Agregar» en un ítem nuevo no está disponible (deshabilitado y sin acción) y la página dice por qué («Ya elegiste 30 productos distintos, el máximo de una cotización.»), con `role="alert"`. `parse_selection` recorta a 30 solo como defensa: el cliente nunca pierde un producto sin aviso;
  - (x) un enlace de un canal sin sender registrado responde `503` con «Este canal todavía no está disponible…» en todas las rutas `/pedir/…`, sin guardar nada. Que `create_app` solo registre `"telegram"` ya lo prueba A6 (j).

  Fallo esperado: `NotImplementedError` o 303 al login (la ruta todavía no es pública).
- [x] T025b [US1] **Ampliación aprobada de la guarda de PED-112** (`tests/unit/test_business.py::test_solo_el_puente_conoce_el_negocio_1`), aprobada por el autor el 2026-12-23: la ruta pública obtiene el negocio con `resolve_link`, no con el puente. Se agrega `resolve_link` a los nombres reconocidos como fuente del negocio (junto a `provisional_business_id` y `BusinessIdDep`), con el docstring explicando que el enlace es la otra entrada que la especificación 007 le pide a DA-1, y se verifica por mutación (una función que llama a una función por negocio sin recibir `business_id`, sin puente y sin `resolve_link` → falla).
- [x] T026 [US1] ⛔ ALTO del rojo A7. Commit.
- [x] T027 [US1] Verde: rutas, plantillas `app/templates/catalog_page/*.html` (Pico.css, barra fija, color guayaba RD-3 y mensajes con ícono RD-4) y «Llegó por el catálogo» en `app/templates/quotes/detail.html`. Commit.
- [x] T028 [US1] Mutación de las regresiones de A7. Evidencia y commit.

### Ciclo A8: toques, accesibilidad, protección de rutas, arquitectura y logs de acceso (FR-007, FR-022, FR-023, RD-2, R3, R12)

- [x] T029 [US1] Rojo:
  - `tests/integration/test_catalog_taps.py`: (a) un ayudante con `html.parser` que toca por el texto visible cuenta 5 toques desde «Ver catálogo» para dos productos sin presentaciones y (b) para dos con presentaciones, y la cotización queda guardada (FR-022). El recorrido se hace dos veces: siguiendo `hx-get` con la cabecera `HX-Request` y la dirección de `hx-push-url`, y sin HTMX; los dos cuentan 5; (c) el recorrido tiene solo dos pantallas, catálogo y resumen, más la de confirmación, y cada una tiene un solo botón principal abajo que dice con palabras lo que hace (FR-023).
  - FR-007 (estructura): (d) `meta viewport`; (e) cada «Agregar» tiene nombre accesible con el producto; (f) la barra con `aria-live`; (g) los mensajes con `role="alert"` e ícono; (h) el CSS de toque mínimo de 44 px.
  - `tests/integration/test_route_protection.py`: (i) **(regresión)** cada ruta no pública de `app.routes`, en cada método que declara, responde 303 a `/login` sin sesión; (j) ninguna ruta de gestión empieza con un prefijo público.
  - `tests/unit/test_arquitectura_canales.py`: (k) **(regresión)** `CHANNEL_ADAPTERS` suma `app/routers/catalog_page.py` y `app/services/channels.py`, los nombres prohibidos suman `effective_price`, `next_quote_number` y `list_active_products_with_variants`, y ningún adaptador importa `app.repositories`.
  - `tests/unit/test_log_redaction.py`: (l) el filtro de `uvicorn.access` cambia `/pedir/<token>` por `/pedir/***`.
  - RD-3: (m) el CSS de la página define el color de acción `#c4183c` y `#cf2c4e` en modo oscuro.
  - Principio VI: (n) las páginas `/pedir/…` llevan `<meta name="referrer" content="no-referrer">` y la cabecera `Referrer-Policy: no-referrer`, para que el token no salga hacia el CDN de Pico.css.

  Fallo esperado: lo que falte de la estructura y `NotImplementedError` en el filtro. (i) y (k) pueden pasar desde el principio.

  Agregado por el autor el 2026-12-24: (l) se prueba con los loggers reales `uvicorn.access` y `uvicorn.error`, con un registro de la forma del de uvicorn; tampoco va la llave de `/listo/{order_key}`, ni en el mensaje ni en la traza de un error. RD-4 (ícono y texto en cada mensaje) y los 44 px tienen su propia prueba. (c) exige también un botón principal en la confirmación. Los toques se cuentan por nombre accesible (el texto visible «Agregar» se repite en cada tarjeta), y con HTMX se sigue `hx-get` y `HX-Push-Url`. `make_page_app` (en `test_catalog_page.py`) arma la app de prueba para los dos archivos.
- [x] T030 [US1] ⛔ ALTO del rojo A8. Commit.
- [x] T031 [US1] Verde, con el filtro instalado en `_configure_logging`. Commit.
- [x] T032 [US1] Mutación:
  - para (i): quitar `require_owner` de una ruta de gestión o agregar `"/productos"` a los prefijos;
  - para (k): importar `effective_price` en `catalog_page.py`.

  Evidencia y commit.
  - **Hecho**: a54ca5a rojo (13 fallan), cf34197 verde, y la evidencia de 8 mutaciones (FR-022 sin el resumen y sin `HX-Push-Url`, viewport, el nombre de «Agregar», el ícono de RD-4, `/productos` como prefijo público, `effective_price` en la página y un repositorio en los canales).

### Cierre de la parte A

- [x] T033 Contratos: `specs/004-cotizacion-con-ia/contracts/quote-service.md` (origen, `not_used` y `order_key`) y `specs/008-mensajes-sin-pedido/contracts/quote-service.md` (textos con el botón); `docs/despliegue.md` (borrado diferido del chat y filtro del registro de accesos).
- [x] T034 Refactor si hace falta. Correr `uv run pytest` (cobertura), `uv run ruff check .`, `uv run ruff format --check .` y `uv run mypy`.
  - **Hecho** (2026-12-24): sin refactor pendiente. 1318 pasan y 8 se omiten, con 99,69 % de cobertura; ruff, ruff format --check y mypy en verde; las 8 pruebas de PostgreSQL pasan contra PostgreSQL 18.7 local.
- [x] T035 Tabla de requisito, prueba y archivo para cada FR y SC de la parte A, marcando lo no cubierto y lo que es de B o C. SC-001 y SC-007 son pruebas con 5 personas: no se automatizan y quedan como verificación manual en `quickstart.md`. Marcar las casillas y hacer el commit `docs(PED-118): …`.

  **Tabla de la parte A** (2026-12-24). «Manual» quiere decir que se verifica con
  [quickstart.md](quickstart.md); «B» y «C», que es de esas partes.

  | Requisito | Prueba principal | Archivo |
  |---|---|---|
  | FR-001 | `test_a6_a_…`, `test_a6_b_…`, `test_a6_c_…`, `test_a6_h_…` (botón); `test_a6_d_…` (catálogo vacío); `test_start_y_los_comandos_desconocidos_responden_el_saludo` | `tests/integration/test_telegram_webhook.py`, `tests/unit/test_telegram_replies.py` |
  | FR-002 | `test_sc003_y_fr002_el_recorrido_completo_sin_ia_sin_sesion_y_sin_datos_de_contacto`; `test_escenario_5_…` (sin datos de contacto) | `tests/integration/test_catalog_page.py` |
  | FR-003 | `test_el_token_es_largo_y_va_seguro_en_una_direccion`, `test_en_la_base_solo_queda_el_hash_del_token`, `test_el_enlace_guarda_su_negocio`; `test_a6_a_…` | `tests/unit/test_catalog_links.py`, `tests/integration/test_telegram_webhook.py` |
  | FR-004 | `test_a_las_23_horas_el_enlace_ya_no_sirve`; `test_en_postgresql_el_enlace_vence_justo_a_las_23_horas`; `test_un_enlace_vencido_inventado_o_mal_formado_responde_404_igual` | `tests/unit/test_catalog_links.py`, `tests/integration/test_catalog_links_postgres.py`, `tests/integration/test_catalog_page.py` |
  | FR-005 | `test_al_vencer_el_chat_se_borra_con_la_siguiente_emision` y `…_apertura` (borrado diferido, desvío documentado en R1 y `docs/despliegue.md`) | `tests/unit/test_catalog_links.py` |
  | FR-006 | `test_un_enlace_vigente_muestra_el_catalogo_sin_sesion`; `test_escenario_4_el_total_sale_del_catalogo_aunque_el_precio_cambie` | `tests/integration/test_catalog_page.py` |
  | FR-007 | `test_fr007_…` (viewport, nombres, `aria-live`, 44 px); 360 px y lector de pantalla: manual | `tests/integration/test_catalog_taps.py` |
  | FR-008 | `test_fr008_…` (30 ítems); `test_mas_menos_y_quitar_…[mas_no_pasa_de_999]`; `test_descarta_lo_invalido_y_las_cantidades_fuera_de_1_a_999` | `tests/integration/test_catalog_page.py`, `tests/unit/test_catalog_orders.py` |
  | FR-009 | `test_si_el_precio_cambio_responde_409_…`, `test_tras_409_o_422_un_toque_…`; `test_si_el_precio_cambio_no_se_guarda_ni_gasta_numero_ni_contador` | `tests/integration/test_catalog_page.py`, `tests/unit/test_catalog_orders.py` |
  | FR-010 | `test_el_pedido_del_catalogo_no_importa_nada_que_consulte_la_ia`; `test_sc003_…` | `tests/unit/test_arquitectura_canales.py`, `tests/integration/test_catalog_page.py` |
  | FR-011 | `test_el_doble_envio_del_mismo_formulario_guarda_una_sola_cotizacion`; `test_dos_pedidos_simultaneos_con_la_misma_llave_dejan_una_sola_cotizacion` | `tests/integration/test_catalog_page.py`, `tests/integration/test_catalog_links_postgres.py` |
  | FR-012 | `test_el_sexto_pedido_con_el_mismo_enlace_responde_429_y_dice_que_hacer`; `test_con_pedidos_simultaneos_el_enlace_admite_exactamente_5` | `tests/integration/test_catalog_page.py`, `tests/integration/test_catalog_links_postgres.py` |
  | FR-013 | `test_escenario_8_el_detalle_dice_que_llego_por_el_catalogo_sin_aviso_de_la_ia`; `test_las_cotizaciones_existentes_quedan_con_origen_mensaje` | `tests/integration/test_catalog_page.py`, `tests/integration/test_migrations.py` |
  | FR-014 | `test_a6_e_un_pedido_por_texto_libre_sigue_igual_sin_boton_ni_enlace`; las pruebas de PED-93 y PED-117 sin cambios | `tests/integration/test_telegram_webhook.py` |
  | FR-015 a FR-018 | C (fotos) | — |
  | FR-019 | B (secciones) | — |
  | FR-020 | `test_a6_i_el_webhook_envia_por_el_canal_registrado_de_telegram`; `test_sc005_…`; `test_un_adaptador_de_canal_no_decide_la_regla_ni_reanaliza_el_mensaje` | `tests/integration/test_telegram_webhook.py`, `tests/integration/test_catalog_page.py`, `tests/unit/test_arquitectura_canales.py` |
  | FR-021 | `test_fr021_el_enlace_del_negocio_2_solo_muestra_y_suma_lo_suyo`; `test_un_enlace_de_otro_negocio_no_cotiza_productos_ajenos`; la guarda `test_solo_el_puente_conoce_el_negocio_1` (T025b). Fotos y secciones: B y C | `tests/integration/test_catalog_page.py`, `tests/unit/test_catalog_orders.py`, `tests/unit/test_business.py` |
  | FR-022 | `test_fr022_dos_productos_se_piden_en_5_toques` (con y sin presentaciones, con y sin HTMX) | `tests/integration/test_catalog_taps.py` |
  | FR-023 | `test_fr023_dos_pantallas_y_la_confirmacion_cada_una_con_un_boton_principal` | `tests/integration/test_catalog_taps.py` |
  | FR-024 | `test_escenario_5_…`, `test_pedir_con_entrega_la_guarda`, `test_una_fecha_de_entrega_anterior_a_hoy_en_colombia_queda_por_confirmar` | `tests/integration/test_catalog_page.py` |
  | FR-025 | `test_una_entrada_malformada_responde_422_con_que_hacer_sin_guardar_ni_enviar`; `test_rd4_cada_mensaje_tiene_role_alert_icono_y_texto` | `tests/integration/test_catalog_page.py`, `tests/integration/test_catalog_taps.py` |
  | RD-2 | `test_sin_sesion_toda_ruta_no_publica_redirige_al_login`, `test_ninguna_ruta_de_gestion_empieza_con_un_prefijo_publico` | `tests/integration/test_route_protection.py` |
  | RD-3 | `test_rd3_el_color_de_accion_es_guayaba_y_solo_en_lo_que_se_toca`; a la vista: manual | `tests/integration/test_catalog_taps.py` |
  | RD-4 | `test_rd4_cada_mensaje_tiene_role_alert_icono_y_texto` | `tests/integration/test_catalog_taps.py` |
  | Principio VI (registros) | `test_el_registro_de_accesos_de_uvicorn_oculta_el_token_y_la_llave`, `test_los_logs_del_recorrido_…`, `test_un_error_de_la_base_en_el_catalogo_no_deja_el_token_en_el_log`, `test_las_paginas_del_catalogo_no_envian_referer` | `tests/unit/test_log_redaction.py`, `tests/integration/test_catalog_page.py`, `tests/integration/test_catalog_taps.py` |
  | SC-001 | Manual, con 5 personas: **no cubierto aún** | `quickstart.md` |
  | SC-002 | `test_escenarios_6_y_7_…` (todas las líneas `lista`); `test_escenario_6_se_guarda_sin_ia_con_precios_vigentes_y_todo_listo` | `tests/integration/test_catalog_page.py`, `tests/unit/test_catalog_orders.py` |
  | SC-003 | `test_sc003_y_fr002_…` | `tests/integration/test_catalog_page.py` |
  | SC-004 | `test_sc004_el_total_que_recibe_el_cliente_es_el_que_ve_el_duenio`; `test_la_confirmacion_muestra_el_mismo_resumen_que_llego_al_chat` | `tests/integration/test_catalog_page.py` |
  | SC-005 | `test_sc005_el_recorrido_con_otro_canal_llega_a_ese_canal_y_no_a_telegram` | `tests/integration/test_catalog_page.py` |
  | SC-006 | C (30 fotos) | — |
  | SC-007 | Manual, con las 5 personas de SC-001: **no cubierto aún** | `quickstart.md` |
  | Largos en PostgreSQL | `test_el_recorrido_completo_con_los_valores_mas_largos_se_guarda_en_postgresql`; `test_el_id_de_chat_mas_largo_de_telegram_cabe_en_chat_ref` | `tests/integration/test_catalog_journey_postgres.py`, `tests/unit/test_catalog_links.py` |
- [x] T036 `git push -u origin feature/PED-118-catalogo-con-fotos`, mostrar `git log origin/main..HEAD --oneline` y pausar Kindex. Sin PR: lo abre el autor.

---

# Parte B: secciones (historia 3), en su propio PR

**Rama**: `feature/PED-118-catalogo-secciones`, desde `main` con la parte A (0665944). Mismo
proceso que la parte A: cada ciclo con su rojo (esqueletos con `NotImplementedError`, nunca un
fallo de importación), su ⛔ ALTO, su verde con la suite completa y la mutación de las pruebas sin
rojo natural. Línea base: 1321 pasan y 8 se omiten (99,69 %).

**Objetivo**: el dueño crea secciones con sus palabras, las ordena y pone cada producto en una; el
cliente ve el catálogo agrupado en ese orden, con «Otros» al final, y salta a una sección con un
toque. Pedir sigue tomando 5 toques: el salto es opcional (FR-022).

### Ciclo B1: modelo y migración (FR-019, FR-021, R13)

- [x] T037 [US3] Rojo: el modelo `CatalogSection` en `app/models/section.py` (sin migración) y `Product.section_id` con su llave compuesta. Pruebas en `tests/integration/test_migrations.py`:
  - (a) `test_migraciones_coinciden_con_los_modelos` ya existe y debe fallar por las diferencias;
  - (b) `upgrade` crea `catalog_section` con sus columnas, y `product.section_id` nulo: los productos existentes quedan sin sección;
  - (c) `UNIQUE (business_id, name_key)` rechaza el mismo nombre en un negocio y lo admite en otro;
  - (d) con `PRAGMA foreign_keys = ON`, la llave compuesta rechaza que un producto apunte a una sección de otro negocio;
  - (e) `downgrade` borra la tabla y la columna, y conserva los productos.

  En `tests/integration/test_migrations_postgres.py` (se omite sin `TEST_POSTGRES_URL`): (f) `upgrade` y `downgrade` de la parte B en PostgreSQL 18 local; (g) un nombre de 50 caracteres con tildes cabe en `name` y en `name_key` (SQLite no aplica el largo de `VARCHAR`, principio II); (h) la migración crea en PostgreSQL la llave compuesta: asignar la sección de otro negocio falla en la base, sin pasar por el servicio. (h) es parte de probar el DDL de la migración en PostgreSQL; la regla de la llave también se prueba en SQLite, en (d).

  Fallo esperado: la tabla y la columna no existen y la comparación con los modelos reporta diferencias.
- [x] T038 [US3] ⛔ ALTO del rojo B1. Commit `test(PED-118): …`. Verde: la migración aditiva `migrations/versions/2026122x_<rev>_secciones_del_catalogo.py`, con `batch_alter_table` para SQLite. Correr (f) a (h) en PostgreSQL 18 local con Podman, con `TEST_POSTGRES_URL` solo como variable del comando, y apagar Podman al terminar. Commit `feat(PED-118): …`. Mutación de lo que pase sin rojo natural.
  - **Hecho**: 26f49dc rojo (6 fallan en SQLite y 3 en PostgreSQL, por aserción), 72d0583 verde (migración `6961773b42b3`, con `batch_alter_table`; ida y vuelta upgrade → downgrade → upgrade sin diferencias con los modelos en SQLite y en PostgreSQL 18.7). Ninguna prueba pasó sin rojo natural: sin mutaciones.

### Ciclo B2: el servicio de secciones (escenarios 5 y 6, FR-019, FR-021)

- [x] T039 [US3] Rojo: esqueletos de `app/services/sections.py` (`list_sections`, `create_section`, `rename_section`, `move_section`, `delete_section`, `assign_section`; `DuplicateSectionError` y `SectionNotFoundError`), `app/repositories/sections.py` y `SectionInput` en `app/models/section.py`. Pruebas en `tests/unit/test_sections.py`:
  - (a) crear: el nombre se limpia de espacios, va al final del orden y `name_key` sale de `normalize_key`;
  - (b) nombre vacío, de solo espacios o de 51 caracteres, o de 50 cuyo `name_key` pasa de 50 (50 «ß» dan 100 «s»): rechazado al crear y al renombrar con el mensaje de largo, sin guardar nada;
  - (c) escenario 6: «tortas» o «Tórtas» con una «Tortas» ya creada se rechaza al crear y al renombrar otra; renombrar «Tortas» a «TORTAS» se permite;
  - (d) el choque lo garantiza la base: el servicio no consulta antes de guardar; el `IntegrityError` de `UNIQUE (business_id, name_key)` se convierte en `DuplicateSectionError`, con rollback, y deja la sesión usable; cualquier otro `IntegrityError` se vuelve a lanzar, como en `catalog_orders`;
  - (e) ordenar: subir y bajar intercambian con la vecina; subir la primera y bajar la última no cambian nada; las posiciones quedan 1…n;
  - (f) escenario 5: eliminar deja sus productos sin sección, en la misma transacción, y el orden de las demás se conserva sin huecos;
  - (g) asignar y quitar la sección de un producto;
  - (i) FR-019: con 20 secciones, crear la 21 se rechaza con `SectionLimitError` y su mensaje, y las de otro negocio no cuentan; eliminar una libera el cupo;
  - (j) en `tests/integration/test_sections_postgres.py` (se omite sin `TEST_POSTGRES_URL`): crear una sección de 50 «ß» contra PostgreSQL 18 local se rechaza con el mensaje de largo y nunca llega a la base como `DataError` (su `name_key` tendría 100 caracteres);
  - (h) FR-021: un negocio no ve, renombra, ordena, elimina ni asigna secciones de otro, ni asigna una sección a un producto de otro: todo responde `SectionNotFoundError` o `ProductNotFoundError`, igual que lo inexistente.

  Fallo esperado: `NotImplementedError`.
- [x] T040 [US3] ⛔ ALTO del rojo B2. Commit. Verde. Commit. Mutación de lo que pase sin rojo natural (por ejemplo, subir la primera): evidencia en su docstring, en un commit aparte.
  - **Hecho**: b75eaef rojo (32 por `NotImplementedError` y la de 50 «ß» en PostgreSQL), 567b486 verde, y la evidencia de la mutación de la prueba de contraste (`name_key` de 100 en la migración). El límite de 20 se cuenta antes de guardar: dos creaciones simultáneas podrían dejar 21, riesgo aceptado por el autor (research R13).

### Ciclo B3: las páginas del dueño (FR-015, FR-019, RD-2)

- [x] T041 [US3] Rojo: esqueleto de `app/routers/sections.py` y sus plantillas `app/templates/sections/*.html`, con los estilos actuales de las páginas de productos (sin adelantar PED-119). Pruebas en `tests/integration/test_section_pages.py`:
  - (a) `GET /secciones` lista en orden, con el formulario para crear, «Subir», «Bajar», «Renombrar» y «Eliminar» en cada una;
  - (b) `POST /secciones` crea y redirige (303); un nombre inválido responde 422 y uno repetido 409, con el mensaje junto al campo y lo escrito conservado;
  - (c) `POST /secciones/{id}` renombra con las mismas reglas;
  - (d) `POST /secciones/orden` con `section_id` y `direction` (`subir` o `bajar`) llega al ordenamiento (cambia el orden) y responde 303 a `/secciones`, sin chocar con `/secciones/{section_id:int}` aunque esta se declare antes;
  - (d2) con 20 secciones, `POST /secciones` responde 409 con el mensaje del límite;
  - (e) `GET /secciones/{id}/eliminar` pide confirmación y dice cuántos productos quedarán sin sección; `POST` elimina y redirige;
  - (f) el detalle del producto muestra un selector de sección con «Sin sección» y «Guardar»; `POST /productos/{id}/seccion` asigna o quita y vuelve al detalle;
  - (g) FR-021: una sección o un producto de otro negocio responde 404, igual que uno inexistente;
  - (h) `/productos` enlaza a `/secciones`.

  La prueba existente `test_sin_sesion_toda_ruta_no_publica_redirige_al_login` cubre las rutas nuevas sin cambiarla: su `_concrete_path` cambia `{section_id:int}` por `1` como cualquier otro parámetro (se comprueba en este ciclo). Fallo esperado: `NotImplementedError`.
- [x] T041b [US3] ⛔ ALTO del rojo B3. Commit. Verde. Commit. Mutaciones.
  - **Hecho**: 42c6e3a rojo (22 fallan: 20 por `NotImplementedError` y 2 por aserción, el selector del detalle y el enlace desde `/productos`), 45a6773 verde. Decisiones del autor en el ALTO: la sección 21 responde 409; un id no numérico en `/secciones/orden` responde 404 y una dirección desconocida 422; la confirmación sin productos dice «Esta sección no tiene productos.». En el verde, la prueba de la confirmación busca su formulario dentro de `<main>` (la barra trae «Cerrar sesión»). Las dos pruebas de RD-2 que pasaban desde el esqueleto se verificaron por mutación (sin `include_router` y con `/secciones` en `PUBLIC_PREFIXES`). Suite 1382 pasan y 13 omitidas (99,72 %); con PostgreSQL 18.7 local, 1395 pasan.

### Ciclo B4: el catálogo agrupado (escenarios 1 a 4, FR-021, FR-022, FR-023, RD-3)

- [x] T041c [US3] Rojo: la agrupación en `catalog_view` (`app/services/catalog_orders.py`) y en `app/templates/catalog_page/catalog.html`. Pruebas en `tests/integration/test_catalog_sections.py`:
  - (a) escenario 1: las secciones en el orden del dueño, cada una con su título y su ancla `#s-{id}`, y una fila de saltos con un enlace por sección;
  - (b) escenario 2: los productos sin sección, al final, bajo «Otros» (`#s-otros`);
  - (c) escenario 3: sin ningún producto disponible con sección, una sola lista sin títulos ni saltos (como hoy);
  - (d) escenario 4: una sección sin productos disponibles no aparece, ni en los títulos ni en los saltos, aunque tenga productos desactivados. C1: un producto activo con todas sus presentaciones desactivadas se cotiza como producto (R10 de la spec 002), así que su sección **sí** aparece, con un solo «Agregar» a su precio (decisión del autor del 2026-12-26);
  - (e) FR-021: el catálogo de un enlace solo agrupa con las secciones de su negocio;
  - (f) RD-3: por cada sección, una regla con `:target` y `:has()` marca en guayaba su salto cuando el `:target` es la sección o una tarjeta dentro de ella (la redirección sin HTMX a `#p-{id}`); los títulos llevan `scroll-margin-top`; sin JavaScript;
  - (g) FR-022 y FR-023 con secciones: dos productos de secciones distintas se piden en 5 toques, con y sin HTMX, y el catálogo sigue con un solo botón principal;
  - (h) HTMX: el toque responde solo la tarjeta y la barra, como en A7a, aunque la tarjeta esté dentro de una sección.

  Fallo esperado: no hay títulos, anclas ni saltos.
- [x] T042 [US3] ⛔ ALTO del rojo B4. Commit. Verde. Commit. Mutaciones. **Cierre de la parte B**: pytest con cobertura, ruff, ruff format --check y mypy; las pruebas de PostgreSQL contra PostgreSQL 18 local; `contracts/catalog-pages.md` (rutas del dueño y el catálogo agrupado); `quickstart.md` (crear dos secciones, ordenarlas y verlas en el celular; las páginas del dueño a 360 px); `docs/despliegue.md` (la migración, su verificación y su reversión); la tabla de requisito, prueba y archivo de la historia 3, FR-019 y lo de FR-015 y FR-021 que toca a las secciones. `git push -u origin feature/PED-118-catalogo-secciones`. El PR lo abre el autor, con la rama de respaldo de Neon creada antes de fusionar.
  - **Hecho** (2026-12-26): 9338264 rojo (14 fallan por aserción: no había grupos, saltos ni reglas `:target`; la del escenario 3 pasaba desde el rojo), 2006b1a verde, 78abc8b evidencia de la mutación del escenario 3 (sin el `return ()` de `_groups`). La fila de saltos no queda fija arriba, así que las tarjetas no necesitan `scroll-margin-top` (decisión del autor). Suite 1397 pasan y 13 omitidas (99,72 %); ruff, ruff format --check y mypy en verde; con PostgreSQL 18.7 local, 1410 pasan.

  **Tabla de la parte B** (2026-12-26). «Manual» quiere decir que se verifica con
  [quickstart.md](quickstart.md).

  | Requisito | Prueba principal | Archivo |
  |---|---|---|
  | Historia 3, escenario 1 | `test_escenario_1_las_secciones_en_el_orden_del_dueno_con_titulo_ancla_y_salto`; `test_subir_intercambia_con_la_anterior`, `test_bajar_intercambia_con_la_siguiente`; `test_ordenar_llega_al_ordenamiento_y_redirige` | `tests/integration/test_catalog_sections.py`, `tests/unit/test_sections.py`, `tests/integration/test_section_pages.py` |
  | Historia 3, escenario 2 | `test_escenario_2_los_productos_sin_seccion_van_al_final_en_otros` | `tests/integration/test_catalog_sections.py` |
  | Historia 3, escenario 3 | `test_escenario_3_sin_productos_disponibles_con_seccion_una_sola_lista` (verificada por mutación) | `tests/integration/test_catalog_sections.py` |
  | Historia 3, escenario 4 y C1 | `test_escenario_4_una_seccion_sin_productos_disponibles_no_aparece`; `test_c1_un_producto_sin_presentaciones_activas_se_cotiza_solo_y_su_seccion_aparece` | `tests/integration/test_catalog_sections.py` |
  | Historia 3, escenario 5 | `test_escenario_5_eliminar_deja_sus_productos_sin_seccion`, `test_eliminar_conserva_el_orden_sin_huecos`; `test_eliminar_redirige_y_deja_los_productos_sin_seccion`, `test_la_confirmacion_dice_cuantos_productos_quedaran_sin_seccion` | `tests/unit/test_sections.py`, `tests/integration/test_section_pages.py` |
  | Historia 3, escenario 6 | `test_escenario_6_crear_una_seccion_repetida_se_rechaza`, `test_escenario_6_renombrar_al_nombre_de_otra_se_rechaza`, `test_tras_un_nombre_repetido_la_sesion_sigue_usable`; `test_crear_una_seccion_repetida_responde_409_y_conserva_lo_escrito`; `test_el_mismo_nombre_de_seccion_se_permite_en_dos_negocios_y_no_en_uno` | `tests/unit/test_sections.py`, `tests/integration/test_section_pages.py`, `tests/integration/test_migrations.py` |
  | FR-015 (sección) | `test_el_detalle_del_producto_tiene_el_selector_de_seccion`, `test_asignar_y_quitar_la_seccion_desde_el_detalle`; `test_asignar_y_quitar_la_seccion_de_un_producto`. Las fotos: C | `tests/integration/test_section_pages.py`, `tests/unit/test_sections.py` |
  | FR-019 (nombre) | `test_un_nombre_invalido_se_rechaza_con_su_mensaje`, `test_un_nombre_de_50_caracteres_se_admite`; `test_crear_con_un_nombre_invalido_responde_422_y_conserva_lo_escrito`; `test_un_nombre_de_50_caracteres_con_tildes_cabe_en_postgresql`, `test_una_seccion_de_50_ss_se_rechaza_antes_de_llegar_a_postgresql` | `tests/unit/test_sections.py`, `tests/integration/test_section_pages.py`, `tests/integration/test_migrations_postgres.py`, `tests/integration/test_sections_postgres.py` |
  | FR-019 (límite de 20) | `test_la_seccion_20_se_admite_y_la_21_se_rechaza_con_su_mensaje`, `test_el_limite_cuenta_solo_las_secciones_del_negocio_y_eliminar_libera_el_cupo`; `test_la_seccion_21_muestra_el_mensaje_del_limite`. Dos creaciones simultáneas: riesgo aceptado (R13) | `tests/unit/test_sections.py`, `tests/integration/test_section_pages.py` |
  | FR-019 (una sección por producto, orden) | `test_la_migracion_crea_las_secciones_y_la_seccion_del_producto`, `test_crear_pone_la_seccion_al_final_del_orden`, `test_subir_la_primera_y_bajar_la_ultima_no_cambian_nada` | `tests/integration/test_migrations.py`, `tests/unit/test_sections.py` |
  | FR-021 (secciones) | `test_fr021_un_negocio_no_ve_las_secciones_de_otro`, `test_fr021_un_negocio_no_cambia_las_secciones_de_otro`, `test_fr021_no_se_asigna_la_seccion_de_otro_negocio_ni_a_un_producto_ajeno`; `test_fr021_lo_de_otro_negocio_responde_404_en_cada_ruta`; `test_fr021_el_enlace_del_negocio_2_solo_agrupa_con_sus_secciones`; `test_un_producto_no_puede_estar_en_una_seccion_de_otro_negocio` y su versión en PostgreSQL | `tests/unit/test_sections.py`, `tests/integration/test_section_pages.py`, `tests/integration/test_catalog_sections.py`, `tests/integration/test_migrations.py`, `tests/integration/test_migrations_postgres.py` |
  | FR-022 y FR-023 con secciones | `test_fr022_dos_productos_de_secciones_distintas_se_piden_en_5_toques` (con y sin HTMX), `test_fr023_con_secciones_el_catalogo_sigue_con_un_solo_boton_principal` | `tests/integration/test_catalog_sections.py` |
  | FR-007 con secciones | `test_cada_salto_mide_al_menos_44_px_y_no_es_un_boton`, `test_con_un_solo_grupo_hay_titulo_pero_no_fila_de_saltos`; 360 px: manual | `tests/integration/test_catalog_sections.py` |
  | RD-2 | `test_la_prueba_de_rutas_protegidas_cubre_las_rutas_de_secciones`, `test_las_rutas_de_secciones_exigen_sesion` (verificadas por mutación); `test_sin_sesion_toda_ruta_no_publica_redirige_al_login` sin cambios | `tests/integration/test_section_pages.py`, `tests/integration/test_route_protection.py` |
  | RD-3 | `test_rd3_cada_seccion_mostrada_tiene_su_regla_de_seccion_activa`, `test_rd3_el_guayaba_solo_va_en_lo_que_se_toca_y_en_la_seccion_activa`, `test_rd3_los_titulos_no_quedan_tapados_al_saltar_y_sin_javascript`; a la vista: manual | `tests/integration/test_catalog_sections.py` |
  | RD-4 (páginas del dueño) | `_alert` en cada prueba de 422 y 409 | `tests/integration/test_section_pages.py` |
  | HTMX con secciones | `test_htmx_el_toque_en_una_seccion_responde_solo_la_tarjeta_y_la_barra` | `tests/integration/test_catalog_sections.py` |
  | Migración `6961773b42b3` | `test_downgrade_de_la_parte_b_borra_las_secciones_y_conserva_los_productos`, `test_los_productos_existentes_quedan_sin_seccion`, `test_upgrade_y_downgrade_de_la_parte_b_en_postgresql`; `test_migraciones_coinciden_con_los_modelos` | `tests/integration/test_migrations.py`, `tests/integration/test_migrations_postgres.py` |

# Parte C: fotos (historia 2, ADR 0008) y acabado visual (R15), en su propio PR

**Rama**: `feature/PED-118-catalogo-fotos`, desde `main` con las partes A y B (62fff2b). Mismo
proceso: cada ciclo con su rojo (esqueletos con `NotImplementedError`, nunca un fallo de
importación), su ⛔ ALTO, su verde con la suite completa y la mutación de las pruebas sin rojo
natural, con la evidencia en su docstring. Línea base: 1397 pasan y 13 se omiten (99,72 %).

**Objetivo**: el dueño sube, cambia y quita la foto de un producto desde su celular; el cliente la
ve en el catálogo, o una imagen genérica; y la página del cliente se ve como el prototipo aprobado,
sin cambiar el recorrido de 5 toques. Las fotos de prueba se generan en cada prueba, nunca son
fotos reales.

- [x] T043 [US2] Pillow justificada en `plan.md` («Dependencia nueva de la parte C») y en research R14 (a), y agregada con `uv add "pillow>=13.0.0"` en esta rama (13.0.0). Commit `build(PED-118): …` con `pyproject.toml` y `uv.lock`, después del visto bueno del diseño.

### Ciclo C1: modelo y migración (FR-016, FR-018, FR-021; R14 b)

- [x] T044 [US2] Rojo: el modelo `ProductPhoto` en `app/models/photo.py` (sin migración). Pruebas en `tests/integration/test_migrations.py`:
  - (a) `test_migraciones_coinciden_con_los_modelos` ya existe y debe fallar por la tabla que falta;
  - (b) `upgrade` crea `product_photo` con sus columnas, `content` como binario y `photo_key` `UNIQUE`;
  - (c) `UNIQUE (product_id, business_id)`: una segunda foto del mismo producto se rechaza;
  - (d) con `PRAGMA foreign_keys = ON`, la llave compuesta rechaza la foto de un producto de otro negocio;
  - (e) `downgrade` borra la tabla y conserva los productos.

  En `tests/integration/test_migrations_postgres.py` (se omite sin `TEST_POSTGRES_URL`): (f) `upgrade` y `downgrade` de la parte C en PostgreSQL 18 local; (g) `content` es `bytea` y una foto de 150 KB (150 000 bytes) vuelve byte a byte; (h) la llave compuesta en PostgreSQL. Fallo esperado: la tabla no existe y la comparación con los modelos reporta diferencias.
- [x] T045 [US2] ⛔ ALTO del rojo C1. Commit `test(PED-118): …`. Verde: la migración aditiva `migrations/versions/2026122x_<rev>_fotos_de_productos.py`. Correr (f) a (h) en PostgreSQL 18 local con Podman, con `TEST_POSTGRES_URL` solo en el comando, y apagar Podman al terminar. Commit `feat(PED-118): …`. Mutación de lo que pase sin rojo natural.
  - **Hecho**: 471ed06 rojo (6 en SQLite y 3 en PostgreSQL, por aserción), 2f19e29 verde (migración `b7c41e9d2a50`, solo `create_table`; ida y vuelta sin diferencias con los modelos en SQLite y PostgreSQL 18.7). Sin mutaciones.

### Ciclo C2: reducir la foto (escenarios 3 y 5, FR-017; R14 c)

- [x] T046 [US2] Rojo: esqueleto de `reduce_photo` en `app/services/photos.py`, con `InvalidPhotoError`, `PhotoTooLargeError` y `PhotoTooManyPixelsError`. Pruebas unitarias en `tests/unit/test_photos.py`, con archivos generados en la prueba:
  - (a) un PNG con nombre `.jpg` se acepta por su tipo real (la función no recibe el nombre) y sale WebP;
  - (b) un texto con nombre `.png`, un GIF y un BMP se rechazan con `InvalidPhotoError` (solo JPEG, PNG y WebP);
  - (c) un archivo de más de 10 MB (10 000 000 bytes) se rechaza con `PhotoTooLargeError` sin decodificarlo;
  - (d) una imagen de más de 40 megapíxeles generada en la prueba (un PNG de 1 bit de 8000 × 5100, que pesa poco) se rechaza con `PhotoTooManyPixelsError`, y `load()` nunca se llama (espía): el tope se revisa con lo que `Image.open` lee de la cabecera;
  - (e) escenario 5: un JPEG con EXIF de ubicación y orientación 6, y con perfil ICC, sale derecho (ancho y alto intercambiados y un píxel de marca en su lugar) y sin `exif`, `icc_profile` ni `xmp`, y con `getexif()` vacío;
  - (f) una imagen de ruido que a 800 px y calidad 80 pasa de 150 KB baja por pasos hasta 150 KB o menos, y su lado mayor no pasa de 800;
  - (g) con un tope imposible (`max_bytes` muy chico), ningún paso cabe y se rechaza con `InvalidPhotoError`;
  - (h) un archivo dañado (un JPEG cortado) se rechaza con `InvalidPhotoError`, no con una excepción de Pillow;
  - (i) un PNG con transparencia conserva el canal alfa en el WebP;
  - (j) un JPEG grande generado en la prueba se decodifica con `draft("RGB", (800, 800))` antes de `load()` (espía sobre `draft`), y el resultado no pasa de 800 px.

  Fallo esperado: `NotImplementedError`.
- [x] T047 [US2] ⛔ ALTO del rojo C2. Commit. Verde. Commit. Mutaciones.
  - **Hecho**: 489f42c rojo (18 por `NotImplementedError`, con los casos del autor: bomba de Pillow, animaciones, CMYK y paleta con transparencia), 2f45571 verde. Sin mutaciones.

### Ciclo C3: guardar, reemplazar, quitar y leer (escenarios 2, 3 y 6, FR-016, FR-021)

- [x] T047b [US2] Rojo: esqueletos de `set_photo`, `remove_photo`, `get_photo` y `photo_keys` en `app/services/photos.py` y de `app/repositories/photos.py`. Pruebas en `tests/unit/test_photos.py`:
  - (a) `set_photo` guarda el WebP reducido con una `photo_key` de 22 caracteres;
  - (b) escenario 2: reemplazar cambia `photo_key`, deja una sola fila y la llave anterior ya no se encuentra;
  - (c) escenario 3: un archivo inválido deja la foto anterior igual (misma llave y mismo contenido);
  - (d) `remove_photo` la borra; quitar la de un producto sin foto no falla;
  - (e) FR-021: subir o quitar la foto de un producto de otro negocio da `ProductNotFoundError` y no cambia nada; `get_photo` con la llave de otro negocio da `PhotoNotFoundError`, igual que una inexistente;
  - (f) `photo_keys` devuelve `{product_id: photo_key}` del negocio, y la sentencia que ejecuta no nombra `product_photo.content` (`before_cursor_execute`);
  - (g) escenario 6: la foto vive en la base, así que una sesión nueva sobre la misma base la encuentra.

  Fallo esperado: `NotImplementedError`.
- [x] T047c [US2] ⛔ ALTO del rojo C3. Commit. Verde. Commit. Mutaciones.
  - **Hecho**: 9ad4259 rojo (9 por `NotImplementedError`), d085a99 verde (`set_photo` reduce antes de tocar la base y actualiza la misma fila), 2d5a1cd riesgo aceptado de dos primeras subidas simultáneas (R14 c). Sin mutaciones.

### Ciclo C4: las rutas (escenarios 1 a 3, FR-015, RD-2; R14 d y e)

- [x] T048 [US2] Rojo: esqueletos de `app/routers/photos.py` (`GET /fotos/{business_id:int}/{photo_key}`) y de `POST /productos/{product_id}/foto` y `POST /productos/{product_id}/foto/eliminar` en `app/routers/catalog.py`. Pruebas en `tests/integration/test_photo_pages.py`:
  - (a) escenario 1: subir desde el detalle (multipart) responde 303 al detalle, y el detalle muestra la foto con `alt` igual al nombre;
  - (b) el formulario es `multipart/form-data`, con `accept="image/jpeg,image/png,image/webp"` y sin `capture`; «Quitar foto» solo aparece con foto;
  - (c) `GET /fotos/{negocio}/{llave}` responde `image/webp` con `Cache-Control: public, max-age=31536000, immutable` y `X-Content-Type-Options: nosniff`, sin sesión;
  - (d) escenario 2: tras reemplazar, la dirección nueva es otra y la anterior responde 404;
  - (e) escenario 3: un archivo inválido responde 422 y uno de más de 10 MB 413, cada uno con su mensaje con `role="alert"`, ícono y texto (RD-4), y la foto anterior sigue en el detalle;
  - (f) antes de procesar el formulario, 413 sin leer el cuerpo si falta `Content-Length` (una subida con `Transfer-Encoding: chunked`) o si pasa de 10 016 384 bytes; en los dos casos la foto anterior se conserva;
  - (f2) después de procesarlo, un archivo de 10 000 001 bytes cuyo envío cabe en el margen responde 413 por `UploadFile.size`, y la foto anterior se conserva;
  - (g) FR-021: la llave con otro negocio, una inexistente y una mal formada responden 404; la mal formada (largo o caracteres distintos de `[A-Za-z0-9_-]{22}`) no ejecuta ninguna sentencia (`before_cursor_execute`); subir o quitar la foto de un producto ajeno responde 404 y no cambia nada;
  - (h) RD-2: sin sesión, las dos rutas de gestión redirigen al login; `/fotos/` está en `PUBLIC_PREFIXES` y en `EXPECTED_PUBLIC_PREFIXES` de `test_route_protection.py` (se actualizan las dos), y esa prueba sigue recorriendo las dos rutas de gestión como protegidas.

  Fallo esperado: `NotImplementedError` y, en (b), el detalle sin el formulario.
- [x] T048b [US2] ⛔ ALTO del rojo C4. Commit. Verde. Commit. Mutaciones.
  - **Hecho**: 71a9cde rojo (21: 17 por `NotImplementedError` y 4 por aserción; `test_route_protection.py` con `/fotos/` y su ruta, aprobado por el autor), 6704dcf verde (`upload_photo` con el `Request`, `Content-Length` antes de `request.form()`, `run_in_threadpool` y `form.close()` en un `finally`), c605ff6 mutaciones: la prueba de la sesión, y la de la misma fila, que no detectaba borrar e insertar con una sola foto y se corrigió.

### Ciclo C5: la foto en el catálogo (escenarios 1 y 4, FR-007, SC-006; R14 f y g)

- [x] T048c [US2] Rojo: la foto en `catalog_view` y en `_card.html`. Pruebas en `tests/integration/test_catalog_photos.py`:
  - (a) escenario 1: la tarjeta con foto lleva `<img>` con `src="/fotos/{negocio}/{llave}"`, `alt` igual al nombre, `width` y `height` de 104 y `decoding="async"`;
  - (b) escenario 4: sin foto, un `<svg>` en línea con `role="img"` y `aria-label` igual al nombre, y el producto se pide igual;
  - (c) las presentaciones usan la foto de su producto (FR-016): una sola imagen por tarjeta;
  - (d) listar el catálogo no carga el contenido de las fotos: ninguna sentencia de `GET /pedir/{token}` nombra `product_photo.content`;
  - (e) FR-021: el catálogo de un enlace solo muestra fotos de su negocio;
  - (f) HTMX: la tarjeta que responde un toque trae su foto;
  - (g) SC-006 automática: con 30 productos con foto, el HTML pesa menos de 60 KB, solo las cuatro primeras `<img>` van sin `loading="lazy"` y todas tienen `width` y `height`.

  Fallo esperado: la tarjeta no tiene imagen.
- [x] T049 [US2] ⛔ ALTO del rojo C5. Commit. Verde. Commit. Mutaciones.
  - **Hecho**: 3f33337 rojo (7 por aserción), f331917 verde, 0018d5d mutación de la prueba sin el campo `photo` y la medición de SC-006 en `quickstart.md`.

### Ciclo V1: Figtree y la base del acabado (R15 i, j y l)

- [x] T049a [US2] Rojo: esqueleto de `GET /fuentes/figtree-latin-wght-normal.woff2` en `app/routers/fonts.py`. Pruebas en `tests/integration/test_catalog_look.py`:
  - (a) la ruta responde `font/woff2`, sin sesión, con `Cache-Control: public, max-age=31536000, immutable`, y el contenido es un woff2 (empieza con `wOF2`);
  - (b) `PUBLIC_PATHS` y `EXPECTED_PUBLIC` de `test_route_protection.py` la incluyen como ruta exacta (se actualizan las dos);
  - (c) junto al woff2, `app/static/fuentes/OFL.txt` nombra la SIL Open Font License 1.1, y `ORIGEN.md` dice el paquete (`@fontsource-variable/figtree`), la versión (6.0.0), la URL de descarga y la fecha;
  - (d) las páginas del cliente (catálogo, resumen, confirmación y enlace no válido) declaran el `@font-face` con esa dirección, `font-display: swap` y `font-family: Figtree, system-ui, sans-serif`;
  - (e) las variables `--pf-` existen en claro y en oscuro (`prefers-color-scheme: dark`), y ninguna página del cliente tiene `<style>` fuera de `<head>`.

  Fallo esperado: `NotImplementedError` y aserción.
- [x] T049b [US2] ⛔ ALTO del rojo V1. Commit. Verde (el woff2 de `@fontsource-variable/figtree` 6.0.0, su `OFL.txt` y su `ORIGEN.md` en `app/static/fuentes/`). Commit. Mutaciones.
  - **Hecho**: f1cb144 rojo (8 por aserción), 301cf04 verde (el woff2 del tarball del registro de npm, comprobado con `dist.integrity`; SHA-256 en `ORIGEN.md` y en la prueba). Sin mutaciones.

### Ciclo V2: la tarjeta (R15 h y j)

- [x] T049c [US2] Rojo. Pruebas en `tests/integration/test_catalog_look.py`:
  - (a) la tarjeta es una cuadrícula con la foto de 104 px, redondeada en sus cuatro esquinas (16 px); el nombre en negrita y el precio en gris (las reglas existen sobre `.producto`);
  - (b) con presentaciones de un solo tipo, «Elige el tamaño» (o «el sabor», «el peso», «el color», «la marca») y una fila por presentación con su valor sin el tipo y su precio; con tipos mezclados, «Elige una opción»;
  - (c) «Agregar» lleva la clase del botón suave, con su texto en `var(--pf-agregar)` y su fondo en `var(--pf-suave)`; la prueba calcula el contraste de esos dos valores con la fórmula de WCAG 2.1, en claro y en oscuro, y exige 4,5 o más;
  - (d) con cantidad, «−», la cantidad y «+» van dentro de `.cantidad`, que es la píldora guayaba;
  - (e) los nombres accesibles de cada botón no cambian (FR-007);
  - (f) RD-3: el guayaba solo va en lo que se toca y en la sección activa.

  **Prueba existente que se propone cambiar** (se muestra antes de tocarla): `test_rd3_el_guayaba_solo_va_en_lo_que_se_toca_y_en_la_seccion_activa` agrega `.producto .cantidad` y `.entrega label:has(input:checked)` a su lista `TOUCHABLE`, porque los dos son lo que se toca (R15 j). Fallo esperado: aserción.
- [x] T049d [US2] ⛔ ALTO del rojo V2. Commit. Verde. Commit. Mutaciones.
  - **Hecho**: 5d7b55c rojo (4 por aserción; foto redondeada en sus cuatro esquinas y contraste de `--pf-agregar` por corrección del autor), aa435e2 R15, 972637e verde (`test_escenario_3` de la parte A ajustado con aprobación del autor). Sin mutaciones.

### Ciclo V3: la fila de secciones fija (R15 h y k; RD-3)

- [x] T049e [US2] Rojo. Pruebas en `tests/integration/test_catalog_look.py`:
  - (a) `.saltos` tiene `position: sticky` y `top: 0`, y su lista se desplaza de lado (`overflow-x: auto`) sin pasar a varias líneas;
  - (b) cada salto es una píldora de 44 px o más, y la activa sigue en guayaba con su regla `:target`/`:has()` de la parte B;
  - (c) `.seccion` y `.producto` llevan `scroll-margin-top` mayor que la altura mínima de la fila.

  Fallo esperado: aserción.
- [x] T049f [US2] ⛔ ALTO del rojo V3. Commit. Verde. Commit. Mutaciones.
  - **Hecho**: ab2f740 rojo (3 por aserción), 87dc43d verde. Comprobado a 360 × 740, en claro y oscuro, con `fastapi run` local: cada tarjeta queda completa entre la fila (56 px) y la barra (99 px). Sin mutaciones.

### Ciclo V4: la barra, el resumen y la confirmación (R15 h; FR-022, FR-023, FR-024)

- [x] T049g [US2] Rojo. Pruebas en `tests/integration/test_catalog_look.py`:
  - (a) la barra: «Ver pedido (n)» y el total, en un solo botón principal grande;
  - (b) el resumen: el total en grande; «Domicilio» y «Lo recojo» siguen siendo los radios de hoy, dentro de `.entrega`, y cada `label` es un botón grande de 44 px o más; la opción elegida, en guayaba; «Pedir cotización» abajo;
  - (c) la confirmación con el mismo acabado y «Pedir algo más»;
  - (d) sin cambios: FR-022 (5 toques, con y sin HTMX), FR-023 (un solo botón principal por pantalla), los 44 px de lo que se toca, y ningún `<script>` propio ni atributos `on*` en las tres pantallas.

  Fallo esperado: aserción.
- [x] T049h [US2] ⛔ ALTO del rojo V4. Commit. Verde. Commit. Mutaciones.
  - **Hecho**: bef96d8 rojo (3 por aserción; con los detalles de la tarjeta vistos a 360 px), 2f3e19f verde, cb6c860 mutaciones de (c) y (d).

### Ciclo F1: el registro de accesos con el formateador de uvicorn (principio VI; hallazgo del 2026-12-28)

Con `fastapi run` (el Start Command de producción) y con `uvicorn`, cada línea del registro de accesos terminaba en «Logging error»: `CatalogPathFilter` dejaba `record.args` en None, y `uvicorn.logging.AccessFormatter` desempaca sus 5 argumentos. La ruta salía oculta, pero la línea se perdía. Viene de la parte A (A8, research R12).

- [x] T049j Rojo, en `tests/unit/test_log_redaction.py`:
  - (a) un registro de `uvicorn.access` con sus 5 argumentos (cliente, método, ruta con `/pedir/<token>`, versión y estado) pasa por el filtro y después por `AccessFormatter` con el formato de uvicorn, y la línea sale completa con `/pedir/***`, sin el token;
  - (b) lo mismo con `/listo/<order_key>`;
  - (c) un registro de `uvicorn.error` con argumentos sigue saliendo sin el token, con su formateador.

  Fallo esperado: `TypeError: cannot unpack non-iterable NoneType object` en (a) y (b); (c) pasa desde el rojo y va a mutación.
- [x] T049k ⛔ ALTO del rojo F1. Commit. Verde: si `record.args` es una tupla, ocultar las credenciales en cada argumento de texto y conservar la tupla; solo sin argumentos, reescribir `record.msg`. Comprobar con `fastapi run` local que el registro de accesos ya no da «Logging error». Commit. Mutaciones.
  - **Hecho**: e9cc81a rojo (las 2 de accesos con el `TypeError` de producción), aec6bce verde (la tupla se conserva; una prueba nueva cubre la rama sin argumentos), bdf2101 mutaciones. Con `fastapi run` local, el registro de accesos escribe `"GET /pedir/***?s=1x1 HTTP/1.1" 200 OK`, sin «Logging error». Ninguna prueba anterior del filtro dependía de `args` en None.

### Cierre de la parte C

- [x] T049i Pytest con cobertura, ruff, ruff format --check y mypy; las pruebas de PostgreSQL contra PostgreSQL 18 local.
  - Actualizar `contracts/catalog-pages.md`: rutas de fotos, la fuente y el acabado.
  - Actualizar `quickstart.md` (pasos a mano):
  - **Hecho** (2026-12-28): 1479 pasan y 16 se omiten (99,75 %); ruff, ruff format --check y mypy en verde; con PostgreSQL 18.7 local, 1495 pasan. Contratos, `quickstart.md` y `docs/despliegue.md` actualizados.

  **Tabla de la parte C** (2026-12-28). «Manual» quiere decir que se verifica con
  [quickstart.md](quickstart.md).

  | Requisito | Prueba principal | Archivo |
  |---|---|---|
  | Historia 2, escenario 1 | `test_escenario_1_subir_la_foto_la_muestra_en_el_detalle`; `test_escenario_1_la_tarjeta_muestra_la_foto_con_el_nombre_como_texto_alternativo`; desde el celular: manual | `tests/integration/test_photo_pages.py`, `tests/integration/test_catalog_photos.py` |
  | Historia 2, escenario 2 | `test_escenario_2_reemplazar_cambia_la_llave_y_la_anterior_ya_no_existe`, `test_reemplazar_actualiza_la_misma_fila`; `test_escenario_2_reemplazar_cambia_la_direccion_y_la_anterior_responde_404` | `tests/unit/test_photos.py`, `tests/integration/test_photo_pages.py` |
  | Historia 2, escenario 3 | `test_escenario_3_un_archivo_rechazado_conserva_la_foto_anterior`; `test_escenario_3_un_archivo_invalido_responde_422_y_conserva_la_foto`, `test_sin_content_length_responde_413_sin_procesar_el_formulario`, `test_un_envio_de_mas_de_10_mb_y_el_margen_responde_413_sin_procesar_el_formulario`, `test_un_archivo_de_mas_de_10_mb_que_cabe_en_el_margen_responde_413`, `test_un_formulario_sin_el_archivo_responde_422` | `tests/unit/test_photos.py`, `tests/integration/test_photo_pages.py` |
  | Historia 2, escenario 4 | `test_escenario_4_sin_foto_hay_una_imagen_generica_y_se_pide_igual`; `test_quitar_la_foto_vuelve_a_la_imagen_generica` | `tests/integration/test_catalog_photos.py`, `tests/integration/test_photo_pages.py` |
  | Historia 2, escenario 5 | `test_escenario_5_la_foto_sale_derecha_y_sin_exif_ni_ubicacion_ni_icc`; con una foto real: manual | `tests/unit/test_photos.py` |
  | Historia 2, escenario 6 y FR-018 | `test_escenario_6_la_foto_vive_en_la_base_y_otra_sesion_la_encuentra`; `test_una_foto_de_150_kb_se_guarda_en_bytea_y_vuelve_igual` (ADR 0008: las fotos viven en PostgreSQL) | `tests/unit/test_photos.py`, `tests/integration/test_migrations_postgres.py` |
  | FR-015 (foto) | `test_el_formulario_permite_elegir_de_la_galeria_o_tomar_la_foto`, `test_quitar_foto_solo_aparece_con_foto`, `test_quitar_la_foto_la_borra_y_quitarla_otra_vez_no_falla` | `tests/integration/test_photo_pages.py`, `tests/unit/test_photos.py` |
  | FR-016 | `test_un_producto_tiene_como_maximo_una_foto`; `test_fr016_las_presentaciones_comparten_la_foto_de_su_producto` | `tests/integration/test_migrations.py`, `tests/integration/test_catalog_photos.py` |
  | FR-017 (tipos) | `test_un_png_con_nombre_jpg_se_acepta_por_su_contenido_y_sale_webp`, `test_lo_que_no_es_jpeg_png_ni_webp_se_rechaza`, `test_un_jpeg_cortado_se_rechaza_como_invalido`, `test_un_jpeg_en_cmyk_se_guarda_en_rgb`, `test_un_png_con_paleta_y_transparencia_se_guarda_en_rgba`, `test_de_una_animacion_se_guarda_un_webp_fijo_con_el_primer_cuadro` | `tests/unit/test_photos.py` |
  | FR-017 (10 MB y 150 KB) | `test_un_archivo_de_mas_de_10_mb_se_rechaza_sin_abrirlo`, `test_10_mb_justos_no_son_demasiado_pesados`, `test_una_foto_que_no_cabe_a_la_primera_baja_por_pasos_hasta_150_kb`, `test_si_ningun_paso_cabe_se_rechaza` | `tests/unit/test_photos.py` |
  | FR-017 (bombas y memoria) | `test_una_imagen_de_mas_de_40_megapixeles_se_rechaza_antes_de_leer_sus_pixeles`, `test_una_imagen_que_pillow_rechaza_al_abrirla_sale_como_demasiados_pixeles`, `test_un_jpeg_grande_se_decodifica_reducido_con_draft` | `tests/unit/test_photos.py` |
  | FR-021 (fotos) | `test_fr021_no_se_sube_ni_se_quita_la_foto_de_un_producto_ajeno` (servicio y rutas), `test_fr021_la_llave_de_otro_negocio_responde_como_inexistente`, `test_fr021_una_llave_con_otro_negocio_o_inexistente_responde_404`, `test_una_llave_mal_formada_responde_404_sin_consultar_la_base`, `test_fr021_el_catalogo_de_un_enlace_solo_muestra_fotos_de_su_negocio`, `test_la_foto_no_puede_ser_de_un_producto_de_otro_negocio` y su versión en PostgreSQL | `tests/unit/test_photos.py`, `tests/integration/test_photo_pages.py`, `tests/integration/test_catalog_photos.py`, `tests/integration/test_migrations.py`, `tests/integration/test_migrations_postgres.py` |
  | ADR 0008 (listar sin el contenido) | `test_las_llaves_del_catalogo_se_leen_sin_el_contenido`; `test_listar_el_catalogo_no_carga_el_contenido_de_las_fotos` | `tests/unit/test_photos.py`, `tests/integration/test_catalog_photos.py` |
  | FR-007 (fotos) | `alt` y `aria-label` con el nombre en las pruebas de los escenarios 1 y 4; lector de pantalla: manual | `tests/integration/test_catalog_photos.py` |
  | SC-006 | `test_sc006_con_30_fotos_el_html_es_liviano_y_solo_las_primeras_se_cargan_de_inmediato`; «Slow 4G» con el peso de las imágenes: manual | `tests/integration/test_catalog_photos.py` |
  | RD-2 | `test_la_foto_se_ve_sin_sesion_con_sus_cabeceras`, `test_subir_y_quitar_la_foto_exigen_sesion`, `test_v1_la_fuente_es_una_ruta_publica_exacta`; `test_la_lista_de_prefijos_publicos_es_la_esperada`, `test_ninguna_ruta_de_gestion_empieza_con_un_prefijo_publico` | `tests/integration/test_photo_pages.py`, `tests/integration/test_catalog_look.py`, `tests/integration/test_route_protection.py` |
  | Visual: Figtree | `test_v1_la_fuente_se_sirve_sin_sesion_como_woff2_inmutable`, `test_v1_junto_a_la_fuente_van_su_licencia_y_su_origen`, `test_v1_cada_pagina_del_cliente_declara_figtree_con_respaldo` | `tests/integration/test_catalog_look.py` |
  | Visual: base y modo oscuro | `test_v1_las_variables_propias_existen_en_claro_y_en_oscuro`, `test_v1_los_estilos_viven_en_un_solo_lugar`; a la vista: manual | `tests/integration/test_catalog_look.py` |
  | Visual: la tarjeta | `test_v2_la_tarjeta_es_una_cuadricula_con_la_foto_redondeada`, `test_v2_con_presentaciones_dice_que_elegir_y_una_fila_por_presentacion`, `test_v2_con_cantidad_el_contador_va_en_una_pildora_guayaba`, `test_v4_la_tarjeta_es_plana_con_precios_en_una_linea_y_botones_a_su_medida`; `test_escenario_3_cada_presentacion_tiene_su_precio_y_su_agregar` | `tests/integration/test_catalog_look.py`, `tests/integration/test_catalog_page.py` |
  | Visual: contraste (R15 l) | `test_v2_agregar_es_un_boton_suave_con_contraste_suficiente` (WCAG 2.1, en claro y oscuro) | `tests/integration/test_catalog_look.py` |
  | Visual: la fila de secciones | `test_v3_la_fila_de_secciones_queda_fija_arriba_y_se_desplaza_de_lado`, `test_v3_cada_salto_es_una_pildora_de_44_px_y_la_activa_sigue_en_guayaba`, `test_v3_secciones_y_tarjetas_no_quedan_debajo_de_la_fila`; a 360 px: manual | `tests/integration/test_catalog_look.py` |
  | Visual: barra, resumen y confirmación | `test_v4_el_boton_principal_es_grande_y_dice_cuantos_lleva_y_el_total`, `test_v4_el_resumen_tiene_el_total_grande_y_la_entrega_en_dos_botones`, `test_v4_la_confirmacion_tiene_el_mismo_acabado`; comparar con el prototipo: manual | `tests/integration/test_catalog_look.py` |
  | RD-3 | `test_rd3_el_guayaba_solo_va_en_lo_que_se_toca_y_en_la_seccion_activa` (con la píldora y la entrega elegida); `test_rd3_el_color_de_accion_es_guayaba_y_solo_en_lo_que_se_toca` | `tests/integration/test_catalog_sections.py`, `tests/integration/test_catalog_taps.py` |
  | RD-1, FR-022 y FR-023 sin cambios | `test_v4_ninguna_pantalla_tiene_javascript_propio_ni_atributos_on`; `test_fr022_dos_productos_se_piden_en_5_toques`, `test_fr022_dos_productos_de_secciones_distintas_se_piden_en_5_toques`, `test_fr023_dos_pantallas_y_la_confirmacion_cada_una_con_un_boton_principal` | `tests/integration/test_catalog_look.py`, `tests/integration/test_catalog_taps.py`, `tests/integration/test_catalog_sections.py` |
  | Principio VI (registro de accesos, F1) | `test_el_formateador_de_accesos_de_uvicorn_escribe_la_linea_completa_sin_credenciales`, `test_el_formateador_de_errores_de_uvicorn_sigue_ocultando_el_token`, `test_un_registro_sin_argumentos_tambien_oculta_el_token`; en Render: manual (`docs/despliegue.md`) | `tests/unit/test_log_redaction.py` |
    - subir una foto desde el celular, cambiarla y quitarla;
    - el catálogo a 360 px en claro y oscuro;
    - las tildes con Figtree;
    - SC-006 con «Slow 4G»;
    - comparar con el prototipo.
  - Actualizar `docs/despliegue.md`: la migración, sus consultas de verificación y su reversión.
  - La tabla de requisito, prueba y archivo de la historia 2, FR-015 a FR-018, SC-006 y lo visual.
  - `git push -u origin feature/PED-118-catalogo-fotos`. El PR lo abre el autor, con la rama de respaldo de Neon creada antes de fusionar.

---

## Dependencias

- Parte A: A1 → A2 → A3 → A4 → A5 → A6 → A7 → A8 → cierre. A5 solo depende de A1 y podría ir antes de A2, pero se mantiene en serie por los altos.
- La parte B necesita la A fusionada. La parte C necesita la A, y conviene que vaya después de la B para que el catálogo agrupado ya exista.
- Parte C: C1 → C2 → C3 → C4 → C5 → V1 → V2 → V3 → V4 → cierre. C2 no depende de C1, pero se mantiene en serie por los altos.

## Estrategia

El MVP es la parte A: el cliente pide tocando, sin fotos ni secciones, que es lo que pidió el autor
y ya cumple el criterio principal. B y C mejoran la presentación sin cambiar el recorrido de 5
toques.
