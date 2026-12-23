---
description: "Tareas de PED-117 · HU-24 Un saludo al bot no se guarda como cotización"
---

# Tareas: PED-117 · HU-24 Un saludo al bot no se guarda como cotización

**Entrada**: documentos de diseño en `specs/008-mensajes-sin-pedido/`

**Prerrequisitos**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/quote-service.md](contracts/quote-service.md),
[quickstart.md](quickstart.md)

**Pruebas**: obligatorias (TDD estricto, principio I). Hay cuatro ciclos y cada uno sigue estos
pasos:

1. **Rojo**: se escriben las pruebas del ciclo. Si hace falta, lo que todavía no existe (un
   módulo, una función o un tipo) se crea como esqueleto, con la firma tipada y
   `raise NotImplementedError`. Las líneas de prueba que usan código inexistente llevan
   `# type: ignore[<código>]`.
2. Se ejecuta `uv run pytest` y se comprueba que **cada** prueba nueva falla por la razón que
   indica la tarea. Nunca puede ser por `ImportError` ni por un error de sintaxis.
3. **⛔ ALTO, revisión del autor**: no se escribe código de producción hasta que el autor apruebe
   las pruebas. Con su aprobación se hace el commit `test(PED-117): …`.
4. **Verde**: el código mínimo para que todo pase. Con `uv run pytest`, `uv run ruff check .` y
   `uv run mypy` en verde se hace el commit `feat(PED-117): …`, que retira los `# type: ignore`
   del rojo.
5. **Mutación**: después del commit verde, cada prueba marcada **(regresión)** se verifica por
   mutación: se rompe a propósito el código que debe detectar, se muestra el fallo y se restaura
   solo ese archivo, que estaba limpio antes de mutar. La fecha, la mutación y el fallo exacto
   van al docstring de la prueba, en un commit `test(PED-117): evidencia de mutación …`. Ninguna
   mutación entra en un commit. Una regresión es una prueba que pasaría contra un esqueleto
   trivial, como `return False`, o que ya pasa con el código actual.
6. **Refactor** (si hace falta): con todo en verde y las mismas tres comprobaciones, commit
   `refactor(PED-117): …`.

`git add` siempre con rutas explícitas, y antes de cada commit `git diff --cached --stat`. Nunca
entran `.kin/`, `.agents/`, `.codex/`, `AGENTS.md`, `.gitattributes`, `.env`, `.mcp.json` ni
`skills-lock.json`. Nunca `--no-verify`. Si una prueba existente contradice la especificación, se
muestra con la explicación antes de tocarla. Ningún push ni PR sin pedirlo.

## Formato: `[ID] [P?] [Historia] Descripción`

- **[P]**: se puede hacer en paralelo (archivos distintos, sin dependencias pendientes).
- **[US1]**: la historia única de la especificación.
- **⛔ ALTO**: punto de revisión obligatorio del autor.

---

## Fase 1: Preparación

- [x] T001 Comprobar que el PR 37 está fusionado, actualizar `main` y crear la rama `feature/PED-117-mensajes-sin-pedido`; apuntar `.specify/feature.json` (no versionado) a `specs/008-mensajes-sin-pedido`.
- [x] T002 Línea base: `uv run pytest` (948 pasan, 1 omitida, 99,68 %), `uv run ruff check .`, `uv run ruff format --check .` y `uv run mypy`, todo en verde.
- [x] T003 Corregir FR-004 y el escenario 6 en `specs/008-mensajes-sin-pedido/spec.md` («con al menos un producto en el catálogo») y hacer el commit `docs(PED-117)` (14c217b).

## Fase 2: Base

No hay tareas bloqueantes compartidas: sin migraciones, sin dependencias y sin configuración
nueva.

---

## Fase 3: Historia única (P1) 🎯 MVP

**Objetivo**: un saludo o un mensaje sin pedido que llega por un canal no se guarda, no consume
número y no avisa al dueño. Todo lo demás se guarda como hoy, y la web siempre guarda.

**Prueba independiente**: enviar «hola» al webhook con la IA activa y con la IA caída; el cliente
recibe la bienvenida y la lista de cotizaciones no cambia.

### Ciclo 1: reconocer saludos (FR-001)

- [x] T004 [US1] Rojo: crear el esqueleto `app/services/greetings.py` con `GREETING_PHRASES` (las diez frases del FR-001 escritas como en la especificación, con tildes) e `is_greeting(text: str) -> bool` con `raise NotImplementedError`. Crear `tests/unit/test_greetings.py` con:
  - (a) cada frase de la lista es un saludo, en minúsculas, en mayúsculas, sin tildes y con tildes (parametrizado);
  - (b) signos, emojis y espacios: «Buenas tardes!!», «¡Hola!», «¡¡Hola!!», «¿qué tal?», «hola 👋», «Buenos días 🙂», «hola.», «  HOLA  »;
  - (c) combinaciones y repeticiones: «hola, buenas tardes», «hola,buenas» (sin espacio), «hola buenas», «buenas, cómo están?», «hola hola»;
  - (d) **(regresión)** no son saludo: «hola, quiero 2 panes», «👋» solo, «!!», «», «hola 2», «holaaa», «tardes», «buenas tardes quiero pan», «¿hasta qué hora atienden?», «buenas tardes, estan abiertos hoy?»;
  - (e) **(regresión)** ningún mensaje de `tests/banco_mensajes.py` con `esperado` no vacío es saludo (SC-002).

  Fallo esperado: `NotImplementedError` en todas.
- [x] T005 [US1] ⛔ ALTO: mostrar el fallo de cada prueba nueva y esperar la aprobación. Con ella, commit `test(PED-117): reconocer un saludo sin consultar la IA`.
- [x] T006 [US1] Verde: implementar `is_greeting` en `app/services/greetings.py` según research R3:
  - pasar el texto por `normalize_key` (de `app/models/catalog.py`);
  - cambiar por un espacio todo carácter que no sea letra ni dígito, incluido `_`;
  - volver a colapsar los espacios (los signos y emojis cambiados dejan espacios dobles o en los extremos);
  - exigir `fullmatch` de `F( F)*`, con las frases normalizadas y ordenadas de la más larga a la más corta;
  - si el texto queda vacío, devolver `False`.

  Commit `feat(PED-117): …`.
- [x] T007 [US1] Mutación de las regresiones de T004 (d) y (e) en `app/services/greetings.py`; por ejemplo, `search` en lugar de `fullmatch`, o devolver `True` con un texto vacío. Evidencia en los docstrings de `tests/unit/test_greetings.py` y commit.

### Ciclo 2: servicio del canal (FR-002, FR-003, FR-004, FR-005, FR-008)

- [x] T008 [US1] Rojo: crear en `app/services/quotes.py` los tipos `QuoteSaved(quote: Quote)`, `GreetingOnly()` y `NoOrder()` (`@dataclass(frozen=True)`), el alias `ChannelResult` y dos esqueletos con `raise NotImplementedError`: `quote_channel_message(...)`, con la misma firma por nombre que `quote_message`, y `has_delivery_data(quote: Quote) -> bool`. Agregar a `tests/unit/test_quote_service.py`:
  - (a) SC-001: cada frase de `GREETING_PHRASES` devuelve `GreetingOnly()`, no llama a la IA, no guarda ninguna cotización y no cambia el contador del negocio. Se parametriza por frase y por modo de IA: activa, que falla (`failing_model`), que tarda (`slow_model`) y sin extractor. «Sin llamar a la IA» se afirma con el contador del `ScriptedModel` (un `FunctionModel` que registra sus llamadas): `model.calls == 0` en los tres modos con modelo; no basta con mirar `ai_outcome`. Sin extractor no hay modelo que contar y se afirman solo el resultado, que no se guardó nada y el contador;
  - (b) con el catálogo vacío, un saludo lanza `NothingToQuoteError` y `model.calls == 0`;
  - (c) escenario 2: «¿hasta qué hora atienden?» con la IA respondiendo sin líneas ni entrega devuelve `NoOrder()`, no guarda nada y no cambia el contador;
  - (d) escenario 3: «hola, quiero 2 panes» con la IA devolviendo la línea del pan devuelve `QuoteSaved` con la línea lista;
  - (e) escenario 4: un producto no reconocido devuelve `QuoteSaved` con la línea «Por revisar»;
  - (f) escenario 5: con la IA sin líneas y un solo dato de entrega devuelve `QuoteSaved` sin líneas y `has_delivery_data(quote)` es verdadero. Parametrizado por fecha, fecha que no se puede interpretar, hora, hora que no se puede interpretar, modalidad y dirección;
  - (g) escenario 6: un mensaje que no es saludo, con la IA que falla, tarda o está desactivada, devuelve `QuoteSaved` con su `ai_outcome`;
  - (h) «👋» solo consulta la IA (`model.calls == 1`) y, sin líneas ni entrega, devuelve `NoOrder()`;
  - (i) numeración (FR-003), parametrizada por saludo y por mensaje sin pedido: descartado → pedido → pedido. Se afirma que `Business.last_quote_number` del negocio es el mismo antes y después del descartado, y que los dos pedidos tienen números consecutivos que siguen al valor inicial del contador (n + 1 y n + 2);
  - (j) logs: un saludo deja exactamente el registro `Mensaje descartado: motivo=saludo` y un mensaje sin pedido exactamente `Mensaje descartado: motivo=sin_pedido` (se compara `record.getMessage()` completo en `pedidofacil.quotes`), y ningún registro contiene el mensaje del cliente;
  - (k) `has_delivery_data`: falso para una cotización sin datos de entrega; verdadero con cada uno de fecha, hora, modalidad, dirección, `delivery_date_needs_review` y `delivery_time_needs_review`;
  - (l) **(regresión)** `quote_message` (la web) guarda «hola» y un mensaje sin pedido como borradores y consulta la IA (`model.calls == 1`) (FR-006);
  - (m) un «saludo» de más de 2000 caracteres (`"hola " * 500`) lanza `MessageTooLongError` y `model.calls == 0` (research R4, paso 1).

  Fallo esperado: `NotImplementedError` en (a) a (k) y en (m). La (l) pasa con el código actual.
- [x] T009 [US1] ⛔ ALTO: mostrar el fallo de cada prueba nueva y esperar la aprobación. Con ella, commit `test(PED-117): …`.
- [x] T010 [US1] Verde: en `app/services/quotes.py`, según research R4 y R5:
  - extraer `_prepare` (vacío, largo y catálogo) y `_save_quote` (número, armado y guardado) de `quote_message`, sin cambiar su comportamiento;
  - implementar `quote_channel_message` con el orden: vacío o largo → catálogo → `is_greeting` → IA → `_found_delivery` y líneas → número;
  - implementar `_found_delivery(extraction)` y `has_delivery_data(quote)`;
  - agregar el `logger.info` de descarte, con el motivo solamente.

  Commit `feat(PED-117): …`.
- [x] T011 [US1] Mutación de T008 (l): aplicar el descarte de saludos dentro de `quote_message` en `app/services/quotes.py`. Mutar también: que el núcleo se salte la IA si es saludo pero `quote_message` guarde igual, para (l) (`model.calls == 1`); pedir el número antes de decidir, para (i); quitar `_found_delivery`, para (f); y comprobar el saludo antes que el catálogo, para (b). Evidencia y commit.

### Ciclo 3: aviso del escenario 5 (FR-007)

- [x] T012 [P] [US1] Rojo: en `tests/unit/test_telegram_replies.py`, una cotización con la IA `OK`, sin líneas y con fecha de entrega produce un aviso con «sin productos, solo datos de entrega», el número y el enlace. Parametrizado por fecha, hora, modalidad, dirección y por las marcas de fecha y de hora por revisar. Fallo esperado: `owner_notice` devuelve `None` (`AssertionError`). La prueba existente `test_un_mensaje_sin_pedido_no_avisa_al_duenio` no se toca y debe seguir pasando.
- [x] T013 [US1] ⛔ ALTO: mostrar el fallo y esperar la aprobación. Con ella, commit `test(PED-117): …`.
- [x] T014 [US1] Verde: en `app/services/telegram_replies.py`, la rama de `owner_notice` para una cotización `OK` sin líneas da el motivo «: sin productos, solo datos de entrega» si `has_delivery_data(quote)` es verdadero y `None` si no; actualizar el docstring. Commit `feat(PED-117): …`.

### Ciclo 4: adaptador de Telegram y web (FR-002, FR-005, FR-006, FR-008, SC-001)

- [x] T015 [US1] Rojo: en `tests/integration/test_telegram_webhook.py`:
  - (a) escenario 1: «hola», «Buenas tardes!!» y «hola 👋» reciben la bienvenida (`start_text()`), no guardan nada, no avisan al dueño y `model.calls == 0`, tanto con la IA activa como con `failing_model(503)`;
  - (b) **(regresión)** catálogo vacío: «hola» recibe «Todavía no hay productos disponibles.», sin guardar ni avisar;
  - (c) escenario 2: «¿hasta qué hora atienden?» recibe la guía, no se guarda y no avisa;
  - (d) **(regresión)** escenario 3: «hola, quiero 2 panes» se guarda, recibe la cotización y avisa;
  - (e) **(regresión)** escenario 5: «para el sábado a las 3», con la IA devolviendo solo la fecha y la hora, recibe la guía, se guarda sin líneas y el dueño recibe el aviso con «sin productos, solo datos de entrega»;
  - (f) **(regresión)** escenario 6: «hola, quiero pan» con la IA caída recibe «Recibimos tu mensaje; el dueño lo revisará.», se guarda y avisa;
  - (g) **(regresión)** logs: después de un saludo y de un mensaje sin pedido, ningún registro contiene el texto ni el @usuario.

  Fallo esperado: (a) responde la cotización o el texto de revisión y guarda, porque el adaptador todavía llama a `quote_message`; (c) guarda. Pasan hoy, y se verifican por mutación: (b), porque el catálogo ya se revisa antes de la IA; (d) y (f); (e), porque el aviso llegó en el ciclo 3 y el adaptador actual ya guarda; (g), porque hoy ningún log lleva el texto. Escenario 4: lo cubre la prueba existente `test_lo_no_reconocido_se_explica_al_cliente_y_se_avisa_al_duenio`.

  En `tests/integration/test_quote_pages.py`: (h) **(regresión)** «hola» enviado en el formulario de nueva cotización redirige a un borrador nuevo (FR-006).
- [x] T016 [US1] ⛔ ALTO: mostrar el fallo y esperar la aprobación. Con ella, commit `test(PED-117): …`.
- [x] T017 [US1] Verde: en `app/routers/telegram.py`, `_Reply._quote` llama a `quote_channel_message` y elige el texto con `match`:
  - `QuoteSaved` → `quote_reply` y `owner_notice`;
  - `GreetingOnly` → `start_text()`, sin aviso;
  - `NoOrder` → `NO_ORDER_TEXT`, sin aviso;
  - termina en `assert_never`.

  Commit `feat(PED-117): …`.
- [x] T018 [US1] Mutación de T015 (b), (d), (e), (f), (g) y (h): el saludo antes del catálogo en `app/services/quotes.py`, para (b); `match` en lugar de `fullmatch` en `app/services/greetings.py`, para (d); sin `_found_delivery` en `app/services/quotes.py`, para (e); devolver `NoOrder` con la IA caída en `app/services/quotes.py`, para (f); registrar el texto del mensaje en el adaptador `app/routers/telegram.py`, para (g); y llamar a `quote_channel_message` desde `app/routers/quotes.py`, para (h). Evidencia y commit.

**Punto de control**: todos los escenarios de la especificación tienen prueba en verde.

---

## Fase final: cierre

- [x] T019 [P] Actualizar `specs/004-cotizacion-con-ia/contracts/quote-service.md` con `quote_channel_message`, `ChannelResult`, `is_greeting`, `has_delivery_data` y el nuevo motivo de `owner_notice`; agregar en `specs/005-bot-telegram/spec.md`, en el escenario 9 y en D7, una nota de que PED-117 cambió el comportamiento: el mensaje sin pedido ya no deja borrador.
- [x] T020 Refactor si hace falta. Correr `uv run pytest` (con cobertura), `uv run ruff check .`, `uv run ruff format --check .` y `uv run mypy`; guardar la salida larga en el scratchpad.
- [x] T021 Revisar el diff completo contra cada FR y SC y entregar una tabla: requisito, prueba que lo cubre y archivo, marcando lo que no quede cubierto. Marcar las casillas de este archivo y hacer el commit `docs(PED-117): …`.
- [x] T023 Prueba de arquitectura en `tests/unit/test_arquitectura_canales.py`, pedida por el autor tras T021 para cerrar lo parcial de FR-005 y FR-008: lee cada adaptador de `CHANNEL_ADAPTERS` (hoy `app/routers/telegram.py`; WhatsApp se agrega con una línea) con `ast` y afirma que no importa ni usa `is_greeting`, `has_delivery_data` ni `quote_message`, ni importa `app.services.greetings`. Pasa sin código nuevo (regresión): verificada por mutación con una llamada a `is_greeting` y con `quotes.quote_message` en el adaptador; evidencia en su docstring (5f970c2).
- [x] T022 ⛔ ALTO: sin push ni PR hasta que el autor lo pida. El autor pidió el push el 2026-12-23; el PR lo abre él.

---

## Dependencias

- La fase 1 ya está hecha.
- Ciclo 1 → ciclo 2, porque `quote_channel_message` usa `is_greeting`.
- Ciclo 2 → ciclo 3, porque `owner_notice` usa `has_delivery_data`.
- Ciclos 2 y 3 → ciclo 4, porque el adaptador usa los dos.
- El cierre va después del ciclo 4.

## Paralelo

Los ciclos van en serie por los altos de revisión. Dentro del ciclo 3, T012 toca solo
`tests/unit/test_telegram_replies.py` ([P]). En el cierre, T019 solo toca documentación ([P]).

## Estrategia

Hay una sola historia, así que el MVP es la historia completa: al terminar el ciclo 4, el bot
deja de guardar saludos. Cada ciclo deja `main` desplegable, porque el adaptador cambia solo en
el último.
