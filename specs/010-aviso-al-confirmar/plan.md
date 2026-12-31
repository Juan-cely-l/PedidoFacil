# Plan de implementación: PED-90 · HU-16 Aviso al cliente al confirmar

**Rama**: `feature/PED-90-aviso-al-confirmar` | **Fecha**: 2026-12-30 | **Spec**: [spec.md](spec.md)

**Entrada**: especificación aprobada de `specs/010-aviso-al-confirmar/spec.md` (PR 48, 4dfa2eb),
con las dos enmiendas que el autor aprobó durante este plan (research R9).

## Resumen

El dueño toca «Confirmar pedido» en una cotización lista. Una sola actualización condicional la
pasa a `confirmada`, y solo la petición que la gana le envía al cliente el resumen por el canal
del que llegó, a través de `ChannelSender`. El chat se guarda en la cotización al crearla, se
borra en cuanto se conoce el resultado del envío, y el contacto entero se borra a los 30 días. Una
cotización confirmada no se puede editar. La IA no interviene. La historia se entrega en tres PR:

| Parte | Contenido | Migración | Dependencia nueva |
|---|---|---|---|
| **A** | Estado `confirmada` y seis columnas en `quote`; captura del chat en `origin=catalogo` y `origin=mensaje` | Sí, la única (respaldo de Neon antes de fusionar) | Ninguna |
| **B** | Servicio de confirmar, texto del aviso, ruta, guarda de edición y página | No | Ninguna |
| **C** | Limpieza de los 30 días con `time-machine` | No | Ninguna |

## Decisiones

El detalle, con las fuentes y sus fechas de consulta, está en [research.md](research.md).

| # | Tema | Decisión | Descartado (motivo) |
|---|---|---|---|
| a | Modelo (FR-001, FR-006) | `QuoteStatus.CONFIRMADA`; seis columnas anulables en `quote` (largos de `catalog_link`); siete CHECK `ck_quote_…`; una migración en la parte A. Las cotizaciones existentes quedan en `borrador` con todo nulo (escenario 4) | Tabla de avisos aparte (sin uso propio; más RLS); dos migraciones (R1) |
| b | Captura (FR-004, D2) | `ChatContact` en el servicio. El catálogo copia los tres campos del enlace; el webhook arma el contacto con el `chat_id` y lo pasa a `quote_channel_message`. Web, saludos y mensajes sin pedido no guardan nada | Leer el enlace al confirmar (se borra a las 23 h) (R2) |
| c | Confirmar (FR-002, FR-005) | `UPDATE … WHERE status = 'borrador' AND` las condiciones de FR-002 `RETURNING`, con `notice_status` en el mismo `UPDATE`; commit **antes** del envío; resultado y `chat_ref = NULL` en una segunda transacción; si falla, queda `pendiente`. Envío en la misma petición | Leer y después escribir (doble aviso); `BackgroundTasks` (la página mostraría siempre `pendiente`); enviar dentro de la transacción; outbox con reintentos (R3) |
| d | Qué falta (escenario 2) | `confirmation_blockers(quote)`, pura, con las mismas condiciones del `UPDATE`; `quantity_assumed` no bloquea | Bloquear por cantidad supuesta (cambiaría FR-002) (R4) |
| e | Errores (FR-006) | `bloqueado` (403), `tiempo_agotado`, `red`, `canal_no_disponible`, `otro`, por estado HTTP y clase de error de `httpx2`, nunca por `description` | Clasificar por el texto de Telegram (no es contrato) (R5) |
| f | Editar contra confirmar (FR-007) | Guarda `UPDATE quote SET status = status WHERE … AND status = 'borrador' RETURNING id` al principio de cada edición, en su misma transacción: en PostgreSQL toma el candado de la fila y serializa con la confirmación. Prueba de la carrera en PostgreSQL | `SELECT … FOR UPDATE` (no se prueba en SQLite); condición solo en la línea (no serializa); solo esconder formularios (R6) |
| g | Texto (FR-003, FR-008) | `confirmation_text(quote)`, nueva e independiente del canal; reutiliza `pesos` y `SEPARATOR`. Entrega solo con lo indicado. Cierre: «Si quieres cambiar algo, escríbenos aquí los productos y las cantidades.» | Reutilizar `catalog_summary_text` (dice «te escribirá para confirmarla»); «respóndenos por aquí» (el bot no reenvía respuestas al dueño) (R7) |
| h | Página y ruta (FR-007) | `POST /cotizaciones/{número}/confirmar`: 303 / 409 / 404. Formulario sin JavaScript. Confirmada: sin formularios, con la fecha y un texto por estado del aviso. Las cuatro rutas de edición responden 409 | HTMX (después de confirmar cambia toda la página) (R10) |
| i | Limpieza (FR-009, D6) | `UPDATE` de los tres campos con `created_at <= now − 30 días`, de todos los negocios, después del commit de la cotización (tres caminos) y del enlace, en su propia transacción; si falla, no impide nada. **No al arrancar** (enmienda del autor) | Al arrancar (SC-008 de la spec 001); job de GitHub Actions (R8) |

## Contexto técnico

**Lenguaje/versión**: Python 3.12 (uv)

**Dependencias principales**: FastAPI, SQLModel/Alembic, Jinja2, Pico.css y httpx2. **Ninguna
nueva.**

**Almacenamiento**: PostgreSQL (Neon) en producción y SQLite en pruebas. Sin tablas nuevas: seis
columnas en `quote` (parte A).

**Pruebas**: pytest con `TestClient`; Telegram con `httpx2.MockTransport`; canales con un
`ChannelSender` falso que registra llamadas (`RecordingSender` de `tests/doubles.py`, y un
`FailingSender` nuevo que lanza el error que se le dé); reloj con `time-machine`. Dos archivos contra PostgreSQL local con
`TEST_POSTGRES_URL`, que la CI omite hasta PED-113: la migración (ampliando
`test_migrations_postgres.py`) y las carreras de confirmar
(`test_quote_confirmation_postgres.py`). Línea base en `main` 4dfa2eb: **1488 pasan y 16 se
omiten**.

**Plataforma**: Render gratuito y Neon. La limpieza no corre al arrancar, para que Neon pueda
suspenderse (spec 001, SC-008).

**Rendimiento**: SC-001, menos de 5 s desde el toque hasta el aviso con Telegram respondiendo. El
envío va en la misma petición con el tope de 10 s del cliente de la Bot API.

**Restricciones**: los registros no llevan el texto, el chat ni el @usuario. La IA no interviene
en confirmar ni en el aviso.

## Verificación de la constitución

| Principio | Cumplimiento |
|---|---|
| I. TDD | Cada tarea de código es un ciclo rojo → verde → refactor con un alto en cada rojo. El rojo falla por aserción, contra esqueletos con `NotImplementedError` donde haga falta; nunca por importación. Las pruebas sin rojo natural llevan su mutación documentada |
| II. Pruebas deterministas | `MockTransport` para Telegram, `RecordingSender` para los canales, `time-machine` para los 30 días, SQLite en memoria. Solo la migración y las carreras usan PostgreSQL local (excepción 2.1.0: bloqueo de filas concurrente) |
| III. Calidad | Cobertura ≥ 80 % con ramas; ruff, format y mypy antes de cada commit verde y de cada refactor |
| IV. Stack y YAGNI | Sin dependencias nuevas, sin tablas nuevas, sin JavaScript. El aviso sale por el adaptador del canal (enmienda 2.2.0) y la lógica vive en `app/services/confirmations.py`, nunca en el adaptador (ADR 0006). Sin servicios de pago: Telegram envía sin costo a quien le escribió (spec, «Hechos de los canales») |
| V. La IA asiste | La IA no participa: el texto sale de las líneas guardadas, con precios copiados del catálogo. El dueño decide cuándo confirmar |
| VI. Seguridad y privacidad | El chat vive solo lo necesario (FR-009); los registros no llevan texto, chat ni usuario (una prueba lo fija); el aviso solo lleva datos de esa cotización. La ruta exige la sesión del dueño |
| VII. Trazabilidad | Rama `feature/PED-90-…`, commits `tipo(PED-90)` y un PR por parte, con squash |
| VIII. Aislamiento | Las columnas viven en `quote`, que ya tiene `business_id`. El `UPDATE` condicional, la guarda y sus subconsultas filtran por negocio. La limpieza global necesitará una política o un rol cuando llegue RLS (PED-114; research R8) |

**Resultado**: pasa sin violaciones. Se revisó otra vez después del diseño (fase 1): sigue sin
violaciones y la tabla de complejidad queda vacía.

## Estructura del proyecto

### Documentación

```text
specs/010-aviso-al-confirmar/
├── spec.md                         # enmendada: FR-002, FR-009 y D6 (research R9)
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/quote-confirmation.md
└── tasks.md                        # /speckit-tasks
```

### Código

```text
app/
├── models/quote.py                 # A: CONFIRMADA, NoticeStatus, NoticeError, columnas y CHECK
├── services/
│   ├── quotes.py                   # A: ChatContact y captura; B: guarda de edición; C: llamada a la limpieza
│   ├── catalog_orders.py           # A: copia el contacto del enlace; C: llamada a la limpieza
│   ├── catalog_links.py            # C: llamada a la limpieza al emitir
│   ├── confirmations.py            # B: nuevo (blockers, texto, confirm_quote)
│   └── telegram_replies.py         # B (refactor): bloque de líneas compartido
├── repositories/quotes.py          # B: confirmar, guardar resultado y guarda; C: purge_old_contacts
├── routers/
│   ├── telegram.py                 # A: pasa el contacto al servicio
│   └── quotes.py                   # B: ruta de confirmar y 409 en las ediciones
└── templates/quotes/detail.html    # B: botón, lo que falta y la vista confirmada
migrations/versions/20261230_c3d8e1f4a6b0_aviso_al_confirmar.py   # A
tests/
├── doubles.py                      # B: FailingSender
├── unit/                           # B y C: servicio de confirmar, texto, blockers, limpieza
└── integration/                    # A, B y C: migración, webhook, catálogo, páginas, registros
    └── test_quote_confirmation_postgres.py   # B (PostgreSQL)
```

**Decisión de estructura**: la misma aplicación en capas. El único módulo nuevo es
`app/services/confirmations.py`, porque confirmar y avisar es un caso de uso propio que la web hoy
y la API móvil después (ADR 0007) llaman igual.

## Partes y PR

- **A** (migración y captura): antes de fusionar, el autor crea en Neon una rama de respaldo de
  producción con la fecha en el nombre. Al desplegar, la migración solo agrega columnas
  anulables y cambia CHECK; las cotizaciones existentes no cambian.
- **B** (confirmar, aviso, página): sin migración. Con B desplegada, el dueño ya puede confirmar.
- **C** (limpieza): sin migración. Hasta que C se despliegue, los contactos de más de 30 días
  esperan; no hay ninguno antes de que A lleve 30 días en producción.

## Riesgos anotados

- **403 = bloqueado es una inferencia** de dos páginas de Telegram (research R5). Si Telegram
  cambiara el código, el aviso caería en `otro` y la página seguiría diciendo que no le llegó.
- **Respuestas del cliente**: el bot no reenvía al dueño un mensaje sin productos. El cierre del
  aviso se redactó para no prometerlo (research R7). Reenviar respuestas sería otra historia.
- **RLS (PED-114)**: la limpieza de todos los negocios necesitará permiso propio (research R8).
- **PostgreSQL en la CI (PED-113)**: las pruebas de la carrera existen, pero la CI las omite.

## Complejidad

Sin violaciones que justificar.
