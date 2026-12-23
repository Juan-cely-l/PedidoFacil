# Plan de implementación: PED-117 · HU-24 Un saludo al bot no se guarda como cotización

**Rama**: `feature/PED-117-mensajes-sin-pedido` | **Fecha**: 2026-12-23 | **Spec**: [spec.md](spec.md)

**Entrada**: especificación aprobada de `specs/008-mensajes-sin-pedido/spec.md`, con la
corrección del 2026-12-23: FR-004 y el escenario 6 se aplican con al menos un producto en el
catálogo.

## Resumen

Hoy el bot guarda como cotización todo texto que no sea un comando. Con esta historia, el
servicio decide si un mensaje de un canal se guarda, y el número de cotización se pide solo
cuando se va a guardar. La entrega se apoya en cinco decisiones ([research](research.md)):

- **Resultado de tres casos**: `QuoteSaved(quote) | GreetingOnly() | NoOrder()`, una unión de
  clases inmutables. Telegram elige el texto con `match` y `assert_never` (R1, FR-008).
- **El origen se indica con la función que se llama**: la web sigue con `quote_message -> Quote`
  sin cambios (FR-006), y los canales llaman a `quote_channel_message -> ChannelResult`. Las dos
  comparten el núcleo del servicio (R2, FR-005).
- **Saludos con una función pura**: `is_greeting` en `app/services/greetings.py` reutiliza
  `normalize_key`, cambia signos y emojis por espacios y exige que el texto entero sea una o
  varias frases de la lista (R3, FR-001).
- **Orden**: mensaje vacío o largo → catálogo vacío → saludo → IA → decisión → número. El número
  se pide solo en el último paso (R4, FR-002 a FR-004).
- **Aviso del escenario 5**: `owner_notice` da el motivo «sin productos, solo datos de entrega»
  cuando la cotización guardada no tiene líneas pero sí algún dato de entrega
  (`has_delivery_data`). Sin datos de entrega sigue devolviendo `None` (R5, FR-007).

Sin migraciones ni dependencias nuevas. La web no cambia.

## Contexto técnico

**Lenguaje/versión**: Python 3.12 (uv)

**Dependencias principales**: FastAPI, SQLModel, Pydantic AI, httpx2 (bot). **Ninguna nueva**.
`re` y `unicodedata` son de la biblioteca estándar.

**Almacenamiento**: sin cambios de esquema. Se usa el contador por negocio de PED-112
(`next_quote_number`).

**Pruebas**: pytest. Las unitarias van en `tests/unit`: `test_greetings.py` (nuevo),
`test_quote_service.py` y `test_telegram_replies.py`. Las de integración van en
`tests/integration`: `test_telegram_webhook.py` y `test_quote_pages.py`. La IA se simula con
`FunctionModel` y los modelos de `tests/doubles.py`, y Telegram con `httpx2.MockTransport`.
Línea base al crear la rama: **948 pasan y 1 se omite**, con una cobertura del 99,68 %.

**Plataforma**: Render y Neon, sin cambios de despliegue.

**Tipo de proyecto**: aplicación web monolítica en capas (routers → services → repositories).

**Rendimiento**: un saludo ahorra la consulta a la IA. `is_greeting` usa una expresión compilada
una vez, sobre textos de hasta 2000 caracteres.

**Restricciones**: los logs no llevan el texto del cliente (principio VI). Ninguna prueba llama a
Gemini ni a Telegram de verdad.

**Escala**: un adaptador de canal (Telegram); WhatsApp hereda la regla más adelante (ADR 0006).

## Verificación de la constitución

*Antes de la fase 0 y otra vez después del diseño.*

| Principio | Cumplimiento |
|---|---|
| I. TDD | Cada tarea de código va precedida de su prueba en `tasks.md`. Las regresiones sin rojo natural se verifican por mutación, y la evidencia queda en su docstring. |
| II. Pruebas deterministas | IA simulada con `FunctionModel`, `ALLOW_MODEL_REQUESTS=False`, Telegram con `MockTransport`, SQLite en memoria. Nada contra PostgreSQL. |
| III. Calidad | pytest con cobertura ≥ 80 %, `ruff check`, `ruff format --check` y `mypy --strict` al cerrar. |
| IV. Stack y YAGNI | Sin dependencias nuevas. La regla vive en el servicio y no en el adaptador del canal (ADR 0006). El módulo nuevo tiene un uso actual. |
| V. La IA asiste | La IA no fija precios; un saludo ni siquiera la consulta. Con la IA caída se guarda y se avisa, como respaldo manual. |
| VI. Seguridad y privacidad | El log de descarte lleva solo el motivo, y una prueba lo comprueba. El aviso al dueño sigue siendo privado. |
| VII. Trazabilidad | Rama `feature/PED-117-…` y commits `tipo(PED-117)`. |
| VIII. Aislamiento | El servicio del canal recibe `business_id` y no consulta datos de otro negocio. El número se pide por negocio, como en PED-112. |

**Resultado**: pasa sin violaciones, antes y después del diseño. La sección de complejidad queda
vacía.

## Estructura del proyecto

### Documentación (esta historia)

```text
specs/008-mensajes-sin-pedido/
├── spec.md
├── plan.md                    # este archivo
├── research.md                # R1 a R7
├── data-model.md              # tipos en memoria; sin cambios de esquema
├── quickstart.md
├── contracts/quote-service.md # cambios al contrato de la 004
└── tasks.md                   # lo genera /speckit-tasks
```

### Código fuente

```text
app/
├── services/
│   ├── greetings.py         # NUEVO: is_greeting (FR-001)
│   ├── quotes.py            # quote_channel_message, ChannelResult, has_delivery_data, núcleo compartido
│   └── telegram_replies.py  # owner_notice: motivo del escenario 5
└── routers/
    └── telegram.py          # llama a quote_channel_message y elige el texto por caso

tests/
├── unit/
│   ├── test_greetings.py        # NUEVO
│   ├── test_quote_service.py
│   └── test_telegram_replies.py
└── integration/
    ├── test_telegram_webhook.py
    └── test_quote_pages.py      # «hola» en la web se guarda (FR-006)
```

**Decisión de estructura**: se mantienen las capas. `app/routers/quotes.py` no cambia.

## Documentación que se actualiza al cerrar

- `specs/004-cotizacion-con-ia/contracts/quote-service.md`: `quote_channel_message`,
  `ChannelResult`, `is_greeting` y `has_delivery_data`.
- `specs/005-bot-telegram/spec.md`: nota de que el escenario 9 (y D7) cambió con PED-117, porque
  el mensaje sin pedido ya no deja borrador.

## Pruebas existentes que tocan el comportamiento

Se revisaron contra la especificación nueva y ninguna la contradice:

- `test_un_mensaje_sin_pedido_explica_como_pedir_sin_avisar_al_duenio` (webhook): «buenas
  tardes, estan abiertos hoy?» no es solo un saludo, así que va a la IA, termina en `NoOrder` y
  recibe la guía sin aviso. Sigue pasando, y la prueba nueva del escenario 2 agrega que no se
  guarda.
- `test_un_mensaje_sin_pedido_no_avisa_al_duenio` (respuestas): una cotización sin líneas ni
  datos de entrega sigue sin aviso (R5).
- `test_si_la_ia_falla_el_cliente_sabe_que_el_duenio_revisara_y_se_le_avisa`: «dos tortas
  medianas» con la IA caída o desactivada se guarda (escenario 6).
- `test_con_el_catalogo_vacio_responde_que_no_hay_productos_sin_avisar_al_duenio`: sin cambios.

Si durante la implementación alguna contradice la especificación, se muestra antes de tocarla.

## Precisiones del autor al aprobar (2026-12-23)

1. `is_greeting` vuelve a colapsar los espacios después de cambiar signos y emojis, antes del
   `fullmatch`. Casos de prueba: «¡¡Hola!!», «hola,buenas», «  HOLA  » y «Buenos días 🙂».
   Ninguna frase de la lista lleva ñ (research R3).
2. «Sin llamar a la IA» se prueba con el contador de llamadas del `ScriptedModel`
   (`model.calls == 0`), también con la IA caída; no basta con mirar `ai_outcome`.
3. «No consume número»: descartado → pedido → pedido, con números consecutivos y
   `last_quote_number` del negocio sin cambios después del descartado.
4. El log de descarte se prueba con su texto exacto (`Mensaje descartado: motivo=saludo` o
   `motivo=sin_pedido`) y sin el mensaje del cliente.

## Seguimiento de complejidad

Sin violaciones que justificar.
