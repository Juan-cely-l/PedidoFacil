---
description: "Tareas de PED-90 · HU-16 Aviso al cliente al confirmar (partes A, B y C)"
---

# Tareas: PED-90 · HU-16 Aviso al cliente al confirmar

**Entrada**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/quote-confirmation.md](contracts/quote-confirmation.md),
[quickstart.md](quickstart.md).

**Entrega**: tres partes, cada una con su PR: **A** (migración y captura del chat), **B**
(confirmar, aviso, página) y **C** (limpieza de los 30 días). Cada parte sale de `main` con la
anterior ya fusionada.

**Pruebas**: obligatorias (TDD estricto, principio I). Cada ciclo sigue estos pasos:

1. **Rojo**: se escriben las pruebas del ciclo. Lo que todavía no existe se crea como esqueleto con
   la firma tipada y `raise NotImplementedError`, o como declaración sin efecto (un parámetro que
   todavía no se usa). Nunca debe fallar por importación, sintaxis o configuración.
2. Se corre `uv run pytest` y se muestra que **cada** prueba nueva falla por la razón que indica la
   tarea.
3. **⛔ ALTO**: el autor revisa las pruebas. Con su aprobación, commit `test(PED-90): …`.
4. **Verde**: el código mínimo. Con `uv run pytest`, `uv run ruff check .` y `uv run mypy` en
   verde, commit `feat(PED-90): …`.
5. **Mutación**: después del commit verde, cada prueba marcada **(regresión)**, que no tuvo rojo
   natural, se verifica rompiendo a propósito el código que debe detectar. Se restaura solo el
   archivo mutado, que estaba limpio y confirmado antes de mutar. La fecha, la mutación y el fallo
   exacto van en su docstring, en un commit `test(PED-90): evidencia de mutación …`.
6. **Refactor** si hace falta, con las mismas comprobaciones: commit `refactor(PED-90): …`.

**Reglas**:

- `git add` siempre con rutas explícitas, y antes de cada commit `git diff --cached --stat`.
- Nunca entran `.kin/`, `.agents/`, `.codex/`, `AGENTS.md`, `.gitattributes`, `.env`, `.mcp.json`
  ni `skills-lock.json`. Nunca `--no-verify`.
- Ninguna prueba toca producción ni llama de verdad a Gemini, Telegram o WhatsApp.
- Si una prueba existente contradice la especificación, se muestra con la explicación antes de
  tocarla.
- **[PG]** marca las pruebas contra PostgreSQL local (`TEST_POSTGRES_URL`): se saltan sin la
  variable, nunca apuntan a Neon, y la CI las omite hasta PED-113.

## Formato: `[ID] [P?] [Historia] Descripción`

- **[US1]**: la única historia de la spec (P1): el dueño confirma y el cliente recibe el aviso.
- **[P]**: se puede hacer en paralelo con la tarea anterior (otro archivo, sin dependencia).

---

## Fase 1: Preparación

- [ ] T001 Confirmar la línea base en `main` 4dfa2eb con `uv run pytest`: **1488 pasan y 16 se
  omiten** (ya medido el 2026-12-30 al crear la rama). Sin archivos.

---

## Fase 2: Parte A · Modelo, migración y captura del chat (PR 1)

**Objetivo**: la cotización tiene dónde guardar la confirmación, el aviso y el contacto del
cliente, y toda cotización que llega por un canal lo guarda al crearse (FR-001, FR-004, FR-006).

**Prueba independiente**: después de la parte A, una cotización pedida por Telegram o por el
catálogo tiene `channel`, `chat_ref` y `customer_username` en la base; una de la web no.

### Ciclo A1 · Estado, columnas y CHECK (FR-001, FR-006; data-model.md)

- [ ] T002 [US1] **Rojo** en `tests/integration/test_migrations.py` y, como esqueleto,
  `app/models/quote.py`. En el modelo, solo declaraciones: `QuoteStatus.CONFIRMADA =
  "confirmada"`, y los `StrEnum` `NoticeStatus` (`sin_destinatario`, `pendiente`, `enviado`,
  `fallido`) y `NoticeError` (`bloqueado`, `tiempo_agotado`, `red`, `canal_no_disponible`,
  `otro`), **sin columnas nuevas ni CHECK nuevos**. Pruebas:
  - (a) después de `upgrade head`, `quote` tiene `confirmed_at` (`DateTime(timezone=True)`),
    `channel` (`VARCHAR(16)`), `chat_ref` (`VARCHAR(64)`), `customer_username` (`VARCHAR(64)`),
    `notice_status` (`VARCHAR(16)`) y `notice_error` (`VARCHAR(20)`), las seis anulables;
  - (b) la base rechaza, una por una: `status = 'enviada'`; `confirmada` sin `confirmed_at`;
    `confirmada` sin `notice_status`; `borrador` con `confirmed_at`; `borrador` con
    `notice_status`; `notice_status = 'raro'`; `notice_error = 'TimeoutError: …'`; `fallido` sin
    `notice_error`; `enviado` con `notice_error`; `chat_ref` sin `channel`; `channel = 'sms'`;
  - (c) la base acepta una confirmada con `fallido` + `bloqueado`, otra con `sin_destinatario` y
    un borrador con `channel`, `chat_ref` y `customer_username`;
  - (d) una cotización creada en `b7c41e9d2a50` sigue en `borrador` con las seis columnas nulas
    después de `upgrade head`;
  - (e) `downgrade b7c41e9d2a50` con una confirmada `fallido` la deja en `borrador`, sin las seis
    columnas, y `ck_quote_status` vuelve a rechazar `confirmada`.
  Cada prueba empieza con un ayudante `_require_ped90_columns(connection)` que hace `assert`
  sobre las columnas del inspector. **Razón del rojo**: `AssertionError: faltan columnas de
  PED-90: confirmed_at, channel, …` en (a) a (d), y en (e) la misma aserción después del
  `upgrade`. Ninguna falla por `OperationalError: no such column`.
- [ ] T003 [US1] **Verde**: `app/models/quote.py` (seis campos con los largos de
  `app/models/catalog_link.py`: `CHAT_REF_MAX_LENGTH` y `USERNAME_MAX_LENGTH`; los siete CHECK de
  data-model.md con `_sql_values`) y
  `migrations/versions/20261230_c3d8e1f4a6b0_aviso_al_confirmar.py` (revisa a `b7c41e9d2a50`;
  `batch_alter_table("quote")` como `20261223_5d0c3e7a9b21_catalogo_por_enlace.py:56-67`; el
  `downgrade` primero hace `UPDATE quote SET status = 'borrador', confirmed_at = NULL,
  notice_status = NULL, notice_error = NULL WHERE status = 'confirmada'` y después borra CHECK y
  columnas; docstring con la pérdida de información). `test_migraciones_coinciden_con_los_modelos`
  sigue en verde.
- [ ] T004 [US1] **Mutación** de (b): quitar de la migración cada CHECK nuevo, uno a la vez, y
  anotar qué prueba falla. Archivo: `tests/integration/test_migrations.py` (docstrings).
- [ ] T005 [P] [US1] **[PG] (regresión)** `tests/integration/test_migrations_postgres.py`:
  `test_upgrade_y_downgrade_de_ped_90_en_postgresql`, como `…_de_la_parte_c_…` (`:202`): sube a
  `head`, comprueba las seis columnas y un CHECK (`ck_quote_confirmation`), inserta una confirmada
  y baja a `b7c41e9d2a50`. Sin PostgreSQL local se salta; se corre una vez con
  `TEST_POSTGRES_URL` antes de cerrar la parte.

### Ciclo A2 · Captura en el catálogo (FR-004, `origin=catalogo`; research R2)

- [ ] T006 [US1] **Rojo** en `tests/unit/test_catalog_orders.py`: `place_catalog_order` con un
  enlace de `telegram`, `chat_ref="123"` y `customer_username="ana"` guarda la cotización con esos
  tres valores; con un enlace sin usuario, `customer_username` es `None`. **Razón del rojo**:
  `AssertionError: assert None == 'telegram'` (`_new_quote` no los copia).
- [ ] T007 [US1] **Verde**: `app/services/catalog_orders.py` (`_new_quote` copia `channel`,
  `chat_ref` y `customer_username` del `CatalogLink`).
- [ ] T008 [P] [US1] **Rojo** en `tests/integration/test_catalog_page.py`: el recorrido completo
  por la página (enlace emitido por el webhook → «Pedir cotización») deja la cotización con el
  canal, el chat y el usuario del enlace. **Razón del rojo**: la misma aserción que T006, si se
  escribe antes de T007; si ya está T007, es **(regresión)** y se muta T007.

### Ciclo A3 · Captura en el mensaje (FR-004, `origin=mensaje`; D2)

- [ ] T009 [US1] **Rojo** en `tests/unit/test_quote_service.py` y, como esqueleto,
  `app/services/quotes.py`: la dataclass congelada `ChatContact(channel: Channel, chat_ref: str,
  customer_username: str | None)` y el parámetro `contact: ChatContact` por nombre en
  `quote_channel_message`, **todavía sin usar**. Pruebas:
  - (a) un mensaje que guarda cotización (`QuoteSaved`) guarda los tres valores del contacto;
  - (b) un saludo (`GreetingOnly`) y un mensaje sin pedido (`NoOrder`) no guardan ninguna
    cotización **(regresión: ya lo garantiza PED-117; se muta haciendo que `_save_quote` corra
    antes del descarte)**;
  - (c) `quote_message` (la web) deja los tres nulos **(regresión; se muta pasando un contacto fijo
    desde `quote_message`)**.
  **Razón del rojo** de (a): `AssertionError: assert None == '555'`.
- [ ] T010 [US1] **Rojo** en `tests/integration/test_telegram_webhook.py`: un mensaje privado con
  `chat.id = 555` y `from.username = "ana"` que la IA (`FunctionModel`) reconoce deja la
  cotización con `channel = 'telegram'`, `chat_ref = '555'` y `customer_username = 'ana'`; sin
  `username`, queda `None`. Telegram con `httpx2.MockTransport`. **Razón del rojo**:
  `AssertionError: assert None == '555'`.
- [ ] T011 [US1] **Verde**: `app/services/quotes.py` (`_save_quote` recibe `contact: ChatContact |
  None` y lo guarda) y `app/routers/telegram.py` (`_quote` recibe el `_Message` entero en lugar
  de `(text, username)`, `:149` y `:181`, y arma `ChatContact(Channel.TELEGRAM,
  str(message.chat_id), message.username)`). La regla de qué se guarda queda en el servicio
  (ADR 0006).
- [ ] T012 [US1] **Mutación** de T009 (b) y (c) y de T008 si fue regresión. Archivos: sus pruebas
  (docstrings).

### Cierre de la parte A

- [ ] T013 `uv run pytest` (cobertura ≥ 80 % con ramas), `uv run ruff check .`,
  `uv run ruff format --check .`, `uv run mypy`; T005 con `TEST_POSTGRES_URL`. Sin archivos nuevos.
- [ ] T014 Push y PR **solo cuando el autor lo pida**. Antes de fusionar: el autor crea en Neon la
  rama de respaldo de producción con la fecha en el nombre (esta tarea no la crea). Después del
  despliegue, comprobación de solo lectura que el autor autorice: `alembic_version` =
  `c3d8e1f4a6b0`.

---

## Fase 3: Parte B · Confirmar, avisar y solo lectura (PR 2)

**Objetivo**: escenarios 1 a 6. El dueño confirma, el cliente recibe un solo aviso, y la
cotización queda de solo lectura con el estado del aviso a la vista.

**Prueba independiente**: con un `RecordingSender`, confirmar una cotización lista que llegó por
un canal produce un solo envío, la página dice «Confirmada» con el estado del aviso, y ninguna
ruta de edición cambia nada.

### Ciclo B1 · Qué falta para confirmar (FR-002 enmendado; research R4)

- [ ] T015 [US1] **Rojo** en `tests/unit/test_confirmations.py` (nuevo) con el esqueleto
  `app/services/confirmations.py`: `Blocker` (`sin_productos`, `lineas_por_revisar`,
  `fecha_por_confirmar`, `hora_por_confirmar`, `modalidad_por_confirmar`) y
  `confirmation_blockers(quote) -> list[Blocker]` con `NotImplementedError`. Pruebas, sobre
  objetos `Quote` sin base: lista y sin marcas → `[]`; sin líneas → `[SIN_PRODUCTOS]`; una línea
  por revisar y otra lista → `[LINEAS_POR_REVISAR]`; solo líneas por revisar → `[SIN_PRODUCTOS,
  LINEAS_POR_REVISAR]`; cada marca de entrega → su `Blocker`; las tres a la vez → las tres, en ese
  orden; `quantity_assumed=True` no bloquea. **Razón del rojo**: `NotImplementedError` en cada
  prueba.
- [ ] T016 [US1] **Verde**: `app/services/confirmations.py`. En
  `tests/unit/test_service_boundary.py`, sumar `"app.services.confirmations"` a `SERVICE_MODULES`
  (pasa desde que existe el módulo: **(regresión)**, se muta importando `app.config` en el módulo).

### Ciclo B2 · Texto del aviso (FR-003, FR-008; research R7)

- [ ] T017 [P] [US1] **Rojo** en `tests/unit/test_confirmations.py` con `confirmation_text`
  esqueleto: (a) empieza con «¡Tu pedido está confirmado!»; (b) cada línea con etiqueta,
  `cantidad x $ precio = $ subtotal` y el total con `pesos`; (c) entrega: sin datos no hay renglón
  «Entrega» ni «Sin fecha»; solo modalidad («a domicilio» / «para recoger»); solo fecha
  («el 31/12/2026»); solo hora («a las 15:00»); las tres, unidas con comas; (d) la dirección no
  aparece; (e) termina con «Si quieres cambiar algo, escríbenos aquí los productos y las
  cantidades.»; (f) no contiene «/» seguida de letra (ningún comando) ni el número de la
  cotización. **Razón del rojo**: `NotImplementedError`.
- [ ] T018 [US1] **Verde**: `app/services/confirmations.py` (reutiliza `pesos` y `SEPARATOR` de
  `app/services/telegram_replies.py`).
- [ ] T019 [US1] **Refactor**: extraer el bloque de líneas idéntico de `catalog_summary_text` y
  `confirmation_text` a una función compartida en `app/services/telegram_replies.py`. Las pruebas
  de `tests/unit/test_telegram_replies.py` siguen en verde sin cambios.

### Ciclo B3 · Confirmar una vez (FR-001, FR-002, FR-005; research R3)

- [ ] T020 [US1] **Rojo** en `tests/unit/test_confirmations.py` con los esqueletos de
  `confirm_quote`, `Confirmed`, `AlreadyConfirmed` y `NotReady` en `app/services/confirmations.py`
  (`NotImplementedError`). Base SQLite en memoria y `RecordingSender` como `"telegram"`. Pruebas:
  - (a) lista con `chat_ref="555"`: devuelve `Confirmed`; `status = 'confirmada'`,
    `confirmed_at == now`, un envío a `"555"`, `notice_status = 'enviado'`, `notice_error` nulo y
    `chat_ref` nulo; `channel` y `customer_username` se conservan (D5);
  - (b) sin chat (web): `Confirmed`, `notice_status = 'sin_destinatario'` y **ningún** envío;
  - (c) confirmar dos veces seguidas: la segunda devuelve `AlreadyConfirmed` y hay **un** envío;
  - (d) con una línea por revisar, sin líneas o con una marca de entrega: `NotReady` con sus
    `Blocker`, nada cambia en la base y ningún envío;
  - (e) número inexistente o de otro negocio: `QuoteNotFoundError` y nada cambia;
  - (f) la transacción 1 está confirmada cuando se llama al canal: el `RecordingSender` de la
    prueba abre otra sesión dentro de `send_text` y ve `status = 'confirmada'` y
    `notice_status = 'pendiente'`.
  **Razón del rojo**: `NotImplementedError` en cada prueba.
- [ ] T021 [US1] **Verde**: `app/repositories/quotes.py` (`confirm_draft(session, quote_number, *,
  business_id, now) -> int | None` con el `UPDATE … RETURNING` de research R3 y
  `save_notice_result(session, quote_id, *, status, error)` con `WHERE notice_status =
  'pendiente'` y `chat_ref = NULL`; ninguna confirma: lo hace el servicio) y
  `app/services/confirmations.py` (`confirm_quote`: transacción 1 y `commit`; con 0 filas,
  `rollback` y lectura que explica; envío por `senders.get(quote.channel)` con `split_messages`;
  transacción 2; el texto es `confirmation_text` del ciclo B2).
- [ ] T022 [US1] **Mutación**: quitar del `UPDATE` cada condición de FR-002 (una a la vez) y la de
  `status = 'borrador'`, y anotar qué prueba falla. Archivo: `tests/unit/test_confirmations.py`.

### Ciclo B4 · Resultado del envío y códigos de error (FR-005, FR-006; research R5)

- [ ] T023 [US1] **Rojo** en `tests/unit/test_confirmations.py` y `tests/doubles.py`
  (`FailingSender(error: BaseException)`, que cumple `ChannelSender` y lanza `error` en
  `send_text`). Pruebas, cada una con `notice_status = 'fallido'`, su `notice_error` y
  `chat_ref` nulo:
  - `httpx2.HTTPStatusError` con 403 → `bloqueado`; con 400, 429 y 500 → `otro`;
  - `httpx2.ReadTimeout` → `tiempo_agotado`; `httpx2.ConnectError` → `red`;
  - cotización con `channel = 'whatsapp'` y sin sender `"whatsapp"` → `canal_no_disponible`;
  - un `TelegramSender` real sobre `TelegramBot` con `httpx2.MockTransport` que responde 403 →
    `bloqueado` (el adaptador de verdad, sin red);
  - un `ValueError` del canal se propaga y deja `notice_status = 'pendiente'` (no se disfraza de
    fallo);
  - aviso en dos partes (texto de más de 4096 caracteres) cuya segunda parte falla → `fallido`
    con el código de esa parte, y la primera sí se envió.
  **Razón del rojo**: `AssertionError: assert 'enviado' == 'fallido'` en las de error HTTP y
  de red, porque B3 todavía no clasifica. La del `ValueError` y la de las dos partes pueden pasar
  ya con B3: si pasan, son **(regresión)** y se mutan (capturar `Exception`; seguir enviando
  después de una parte fallida).
- [ ] T024 [US1] **Verde**: `app/services/confirmations.py` (clasificación de research R5 en una
  función `_notice_error(error) -> NoticeError`).

### Ciclo B5 · Segunda transacción y registros (FR-005, FR-006; principio VI)

- [ ] T025 [US1] **Rojo** en `tests/unit/test_confirmations.py`: con
  `repositories.quotes.save_notice_result` reemplazado (monkeypatch) por uno que lanza
  `sqlalchemy.exc.OperationalError`, `confirm_quote` devuelve `Confirmed`, la cotización queda
  `confirmada` con `notice_status = 'pendiente'` y se registra un `WARNING` con el tipo de error.
  La prueba llama a `confirm_quote` con un ayudante `_outcome(...)` que devuelve el resultado o
  la excepción, y hace `assert isinstance(outcome, Confirmed), outcome`. **Razón del rojo**:
  `AssertionError: OperationalError(...)`: la falla de la transacción 2 sale de `confirm_quote`.
- [ ] T026 [US1] **Rojo** en `tests/integration/test_quote_logs.py`: en todo el flujo (crear por el
  webhook, confirmar con `RecordingSender`, confirmar otra con `FailingSender` 403) ningún
  registro contiene el texto del aviso, `"555"` ni `"ana"`, y aparecen `Cotización confirmada:` y
  `Aviso al cliente:` con número, negocio, estado y código. **Razón del rojo**:
  `AssertionError` por la ausencia de `Aviso al cliente:` (B3 aún no registra) si se escribe antes
  de T027.
- [ ] T027 [US1] **Verde**: `app/services/confirmations.py` (`try/except SQLAlchemyError` con
  `rollback` alrededor de la transacción 2; los dos `logger.info` de research R3).

### Ciclo B6 · Guarda de edición (FR-007; research R6)

- [ ] T028 [US1] **Rojo** en `tests/unit/test_quote_lines.py` (o `tests/unit/test_quote_service.py`,
  donde vivan las pruebas de edición) con `QuoteConfirmedError` declarada en
  `app/services/quotes.py`: sobre una cotización confirmada, `add_line`, `update_line`,
  `remove_line` y `update_delivery` lanzan `QuoteConfirmedError` y la base no cambia (mismas
  líneas, misma entrega). Sobre un borrador siguen como hoy (**(regresión)**: las pruebas de
  PED-16). **Razón del rojo**: `Failed: DID NOT RAISE QuoteConfirmedError`.
- [ ] T029 [US1] **Verde**: `app/repositories/quotes.py` (`lock_draft(session, quote_number, *,
  business_id) -> int | None` con `UPDATE quote SET status = status WHERE … AND status =
  'borrador' RETURNING id`, sin commit) y `app/services/quotes.py` (las cuatro funciones llaman a
  `lock_draft` primero; sin fila, `rollback` y `QuoteConfirmedError` o `QuoteNotFoundError`).
- [ ] T030 [US1] **[PG]** `tests/integration/test_quote_confirmation_postgres.py` (nuevo, patrón de
  `test_quote_numbering_postgres.py`, `WAITING_FOR_LOCK` incluido):
  - (a) dos `confirm_quote` simultáneos en hilos con sesiones propias: uno `Confirmed`, otro
    `AlreadyConfirmed`, **un** envío;
  - (b) una sesión toma `lock_draft` y agrega una línea sin confirmar; `confirm_quote` en otro hilo
    espera (una sesión en `wait_event_type = 'Lock'`); al confirmar la edición, la confirmación
    termina y el texto enviado incluye la línea agregada;
  - (c) una sesión ejecuta `confirm_draft` sin confirmar; `add_line` en otro hilo espera; al
    confirmar la primera, `add_line` lanza `QuoteConfirmedError` y la línea no existe.
  Se salta sin `TEST_POSTGRES_URL`. No tiene rojo en la suite normal: se corre en rojo con
  PostgreSQL local antes de T029 si está disponible; si no, se documenta como **(regresión)** con
  la mutación «quitar `lock_draft`» corrida en PostgreSQL local.

### Ciclo B7 · Ruta de confirmar y rutas de edición (FR-007, escenarios 5 y 6; contrato)

- [ ] T031 [US1] **Rojo** en `tests/integration/test_quote_pages.py` con la ruta esqueleto
  `POST /cotizaciones/{quote_number}/confirmar` en `app/routers/quotes.py`
  (`raise NotImplementedError`). Con sesión del dueño y `RecordingSender` en
  `app.state.channel_senders`:
  - (a) lista → `303` al detalle; la cotización queda confirmada; un envío;
  - (b) el mismo POST otra vez → `303` y sigue habiendo **un** envío (escenario 6);
  - (c) incompleta → `409`, el HTML dice «Para confirmar el pedido falta:» y nada cambia;
  - (d) número de otro negocio → `404`;
  - (e) sobre una confirmada, las cuatro rutas de edición (`…/lineas`, `…/lineas/{id}`,
    `…/lineas/{id}/eliminar`, `…/entrega`) responden `409` con «Esta cotización ya está
    confirmada y no se puede cambiar», y las líneas y la entrega no cambian.
  **Razón del rojo**: (a) a (d) fallan con `NotImplementedError` (500 en el `TestClient` con
  `raise_server_exceptions`); (e) con `AssertionError: assert 303 == 409`.
- [ ] T032 [US1] **Verde**: `app/routers/quotes.py` (ruta `async` que llama a `confirm_quote` con
  `request.app.state.channel_senders` y `now`; `QuoteConfirmedError` → 409 en las cuatro rutas).
  `tests/integration/test_route_protection.py` cubre la ruta nueva sin cambios (**(regresión)**:
  se muta agregando la ruta a `PUBLIC_PATHS`).

### Ciclo B8 · Página de detalle y lista (escenarios 2 a 5; contrato)

- [ ] T033 [US1] **Rojo** en `tests/integration/test_quote_pages.py` (HTML leído con
  `html.parser`, como las pruebas existentes):
  - (a) borrador lista: hay un `<form method="post" action="/cotizaciones/{n}/confirmar">` con el
    botón «Confirmar pedido»;
  - (b) incompleta: no hay ese formulario; aparece cada texto de la tabla de `Blocker` del
    contrato que corresponda;
  - (c) confirmada: ningún formulario con `action` de `lineas` ni `entrega`, ni «Agregar producto»
    ni «Corregir la entrega»; aparece «Confirmada el dd/mm/aaaa HH:MM» en hora de Colombia
    (`time-machine`);
  - (d) los cuatro textos de `notice_status`, con y sin `customer_username`, y los cinco motivos
    de `notice_error`, tal como están en el contrato;
  - (e) la lista dice «Confirmada» para una y «Borrador» para otra **(regresión: la plantilla ya
    pinta `status | capitalize`; se muta quitando el estado de la lista)**.
  **Razón del rojo**: `AssertionError` (el formulario y los textos no existen).
- [ ] T034 [US1] **Verde**: `app/templates/quotes/detail.html` y `app/routers/quotes.py` (pasa
  `blockers`, los textos del aviso y la etiqueta del canal a la plantilla; los textos viven como
  constantes en el router, como `AI_NOTICES`).
- [ ] T035 [US1] Revisión manual a 360 px (quickstart §2.5) de la página borrador, incompleta y
  confirmada, sin agregar Playwright como dependencia. Capturas fuera del repo.

### Cierre de la parte B

- [ ] T036 `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy`;
  T030 con `TEST_POSTGRES_URL` si hay PostgreSQL local. Quickstart §2.
- [ ] T037 Push y PR **solo cuando el autor lo pida**. Sin migración: no hace falta respaldo.
  Después de desplegar, el autor recorre el quickstart §3 con el bot (SC-001: menos de 5 s;
  SC-002: un solo aviso con doble toque).

---

## Fase 4: Parte C · Limpieza de los 30 días (PR 3)

**Objetivo**: FR-009 enmendado. El contacto del cliente no vive más de 30 días (más el tiempo sin
actividad, D6).

**Prueba independiente**: con el reloj congelado, una cotización de 30 días exactos pierde
`channel`, `chat_ref` y `customer_username` al crear otra o al emitir un enlace; una de 30 días
menos un segundo los conserva; arrancar la app no toca la base.

### Ciclo C1 · La limpieza (research R8)

- [ ] T038 [US1] **Rojo** en `tests/unit/test_quote_contacts.py` (nuevo) con el esqueleto
  `purge_old_contacts(session, *, now) -> int` en `app/repositories/quotes.py`
  (`NotImplementedError`). Con `time-machine`: (a) creada hace 30 días menos un segundo → se
  conserva; (b) hace 30 días exactos → los tres a `NULL`; (c) de dos negocios distintos, en
  `borrador` y en `confirmada` → se limpian todas; (d) `notice_status`, `notice_error` y
  `confirmed_at` no cambian; (e) devuelve cuántas filas limpió y 0 si no hay nada; (f) `now` con
  zona de Bogotá da el mismo borde que en UTC. **Razón del rojo**: `NotImplementedError`.
- [ ] T039 [US1] **Verde**: `app/repositories/quotes.py` (el `UPDATE` de research R8; `now` a UTC
  como `app/services/catalog_links.py:48`).

### Ciclo C2 · Cuándo corre y que no estorbe

- [ ] T040 [US1] **Rojo** en `tests/integration/test_quote_pages.py`,
  `tests/integration/test_telegram_webhook.py`, `tests/integration/test_catalog_page.py` y
  `tests/unit/test_catalog_links.py`: con una cotización de 30 días exactos en la base, (a) crear
  una por la web, (b) por el webhook, (c) por el catálogo y (d) emitir un enlace la deja sin
  contacto; con 30 días menos un segundo, lo conserva. **Razón del rojo**:
  `AssertionError: assert '555' is None` (nadie llama a la limpieza).
- [ ] T041 [US1] **Rojo** en los mismos archivos: con `purge_old_contacts` reemplazado por uno que
  lanza `OperationalError`, la cotización se guarda igual (web, webhook y catálogo), el enlace se
  emite igual y se registra un `WARNING` con el tipo de error, sin el chat. **Razón del rojo**: por
  `TestClient`, `AssertionError: assert 500 == 303` (el manejador `handle_database_error`, `app/errors.py:15`, convierte
  la excepción en 500); en `issue_link`, el mismo ayudante `_outcome(...)` de T025 y
  `AssertionError` con la excepción.
- [ ] T042 [US1] **Verde**: un ayudante `purge_old_contacts_safely(session, *, now)` en
  `app/services/quotes.py` (`try/except SQLAlchemyError`, `rollback`, `logger.warning` con el
  tipo; registra cuántas limpió si fueron más de 0), llamado **después** del commit en
  `_save_quote`, en `place_catalog_order` (`app/services/catalog_orders.py`) y en `issue_link`
  (`app/services/catalog_links.py`).
- [ ] T043 [US1] **(regresión)** `tests/integration/test_seed_on_startup.py:41`
  (`test_sin_la_variable_el_arranque_no_toca_la_base_ni_registra_nada`) sigue en verde sin
  cambios: la limpieza no corre al arrancar (enmienda del autor, research R8). Sin archivos.

### Cierre de la parte C

- [ ] T044 `docs/despliegue.md`: una nota junto a la del borrado de enlaces vencidos: el contacto
  del cliente se borra a los 30 días en la siguiente actividad (crear una cotización o emitir un
  enlace), no al arrancar.
- [ ] T045 `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy`.
  Push y PR **solo cuando el autor lo pida**.

---

## Dependencias y orden

- A1 → A2 y A3 (los campos tienen que existir). A2 y A3 son independientes entre sí.
- La parte B empieza con la A fusionada. B1 → B2 (texto) → B3 → B4 → B5; B6 → B7 → B8. T030
  [PG] necesita B3 y B6.
- La parte C empieza con la A fusionada; no depende de la B, pero se entrega después.

## Paralelo

- T005 [PG] junto con A2.
- T008 junto con T006/T007 (otro archivo).
- B6 (guarda de edición) en paralelo con B2 a B5: toca `app/services/quotes.py`, no
  `confirmations.py`.

## Estrategia

El MVP es **A + B**: con las dos desplegadas, el dueño confirma y el cliente recibe el aviso. C
cierra la privacidad (FR-009) y no cambia nada que el dueño o el cliente vean.
