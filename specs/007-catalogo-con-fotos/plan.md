# Plan de implementación: PED-118 · HU-25 Catálogo con fotos

**Rama**: `feature/PED-118-catalogo-con-fotos` | **Fecha**: 2026-12-23 | **Spec**: [spec.md](spec.md)

**Entrada**: especificación aprobada de `specs/007-catalogo-con-fotos/spec.md` y
[ADR 0008](../../docs/adr/0008-almacenamiento-de-fotos.md).

## Resumen

El bot ofrece «Ver catálogo», un botón que abre una página por chat, con un enlace que vence a las
23 horas. Ahí el cliente elige con botones y pide su cotización, que se guarda con los precios
vigentes, sin la IA, y llega al chat por el mismo canal. La historia se planea completa y se
entrega en tres PR:

| Parte | Contenido | Dependencia nueva |
|---|---|---|
| **A** | Historia 1, pedir tocando, sin fotos ni secciones; canal de prueba de la historia 4 (SC-005) | Ninguna |
| B | Historia 3: secciones | Ninguna |
| C | Historia 2: fotos (ADR 0008) y acabado visual de la página del cliente | Pillow ≥ 13.0.0 (abajo, «Dependencia nueva de la parte C») |

El criterio que decide toda duda es el de la especificación: **pedir debe ser fácil e intuitivo**.

## Decisiones

El detalle, con las fuentes y sus fechas de consulta, está en [research.md](research.md).

| # | Tema | Decisión | Descartado (motivo) |
|---|---|---|---|
| a | Enlace (FR-003 a FR-005, FR-012) | `secrets.token_urlsafe(32)` en la ruta; se guarda solo su SHA-256; `expires_at = +23 h`. Al vencer se borra la fila entera, en cada emisión y cada apertura, que es cuando hay uso real (sin cron; el desvío frente a FR-005 está en R1). El máximo de 5 se cuenta con un `UPDATE … WHERE quote_count < 5 RETURNING` en la transacción de la cotización, con una prueba de concurrencia en PostgreSQL | Token firmado sin fila (no se puede contar ni borrar); token en claro; hash lento (innecesario con 256 bits); cron (Render gratis no lo da y `.github/` no se toca); borrado criptográfico (el dato sigue ahí); borrar al arrancar (choca con la especificación 001, SC-008: Neon debe poder suspenderse) (R1) |
| b | Botón de Telegram | `web_app` (Mini App) en un chat privado con una URL `https`; `url` en los demás casos. Se prueba leyendo `reply_markup` en el `MockTransport` | Solo `url` (saca al cliente de Telegram); solo `web_app` (falla en grupos y con `http`); botón de teclado o de menú (R2) |
| c | Envío por canal (FR-020) | `Protocol ChannelSender` en `app/services/channels.py` y `TelegramSender`; la aplicación de producción solo registra `"telegram"`. `RecordingSender` vive en `tests/` y se inyecta como `"whatsapp"`. Un enlace de un canal sin sender responde `503` con un mensaje claro. La prueba de arquitectura se amplía con la página y los canales | Llamar a `TelegramBot` desde la página; un canal «prueba» en la base (R3) |
| d | Selección (escenario 9) | En la dirección (`?s=7:3x2`). Agregar y cambiar cantidades no recargan la página: HTMX con `hx-get`, `hx-push-url` y cambio de la zona afectada. Sin HTMX, el mismo `GET` vuelve con el ancla `#p-{id}`. Sin JavaScript propio y sin estado en el servidor | `localStorage` con JavaScript (exige Playwright para contar toques y duplica el total en el navegador); carrito en el servidor (datos que borrar); recarga completa en cada toque (menos fluida); `hx-boost` en toda la página (R4) |
| e | Idempotencia (FR-011) | `order_key` aleatorio por resumen mostrado, con `UNIQUE (business_id, order_key)` en `quote`; Post/Redirect/Get a `/pedir/{token}/listo/{order_key}` (pública: 200 con un `order_key` del enlace, 404 si es ajeno o inventado, y deja de responder al vencer el enlace) | Desactivar el botón con JavaScript (no lo garantiza la base); llave foránea al enlace (el enlace se borra) (R5) |
| f | Cambio de precio (FR-009) | El servidor recalcula con `list_quotable_items`; `seen_total` solo detecta el cambio. Si cambió, o si un ítem ya no está, no se guarda nada y se vuelve a pedir la confirmación | (R6) |
| g | Origen (FR-013, escenario 8) | `quote.origin` (`mensaje` o `catalogo`, por defecto `mensaje`) y `AiOutcome.NOT_USED` (`not_used`), reemplazando el `CHECK` del `VARCHAR(16)`. Cada comparación con `AiOutcome.OK` está revisada en R7, y `owner_notice` nunca dice «la IA no pudo procesarla» para el catálogo | `ai_outcome` nulo (rompe los `!= OK`); `ok` (es falso); deducir el origen (R7) |
| h | Rutas (RD-2) | `PUBLIC_PREFIXES = ("/pedir/",)` y `"/fotos/"` en la parte C. Una prueba recorre `app.routes` y comprueba, por método, que sin sesión se responde 303 a `/login` | Un decorador por ruta pública (rompe «denegar por defecto») (R8) |
| i | FR-022 y FR-007 | Los toques se cuentan con `TestClient` y `html.parser`. La accesibilidad se prueba sobre el HTML; 360 px y el lector de pantalla, a mano (quickstart) | Playwright: dependencia nueva, **se pregunta al autor** (R9) |
| j | Botón en la bienvenida, la guía y `/catalogo` (FR-001) | Los textos dejan de mencionar comandos; el botón va en `reply_markup`. `start_text(has_catalog=…)`. Hay 4 pruebas que exigen `/catalogo` y contradicen FR-001: se le muestran al autor antes de tocarlas | (R10) |
| k | Migraciones | Aditivas, con `business_id` y llaves compuestas; `origin` con `server_default`. `upgrade` y `downgrade` probados en SQLite y en PostgreSQL 18 local | (R11) |
| l | Logs (principio VI) | La aplicación solo registra conteos y motivos; un filtro sobre `uvicorn.access` oculta el token de `/pedir/<token>` | (R12) |
| m | Fotos (parte C) | `product_photo` aparte, sin relación con `Product`; el catálogo lee solo `product_id` y `photo_key`. Subida reducida a WebP de 150 KB por pasos, sin metadatos, con tope de 10 MB y de 40 megapíxeles. `GET /fotos/{business_id}/{photo_key}` público e inmutable (decisión del autor del 2026-12-26) | `/fotos/{photo_key}` solo con la llave; `/pedir/{token}/fotos/…`; columna en `product`; ImageMagick o pyvips (R14) |
| n | Acabado visual (parte C) | El aspecto del prototipo aprobado sobre Pico, en un solo `<style>`; Figtree variable servida por la app en una ruta pública exacta; secciones fijas arriba con `scroll-margin-top` en secciones y tarjetas; sin JavaScript propio | Google Fonts; `StaticFiles`; seguir la sección visible con JavaScript (R15) |

## Contexto técnico

**Lenguaje/versión**: Python 3.12 (uv)

**Dependencias principales**: FastAPI, SQLModel/Alembic, Jinja2, Pico.css, HTMX (desde CDN con SRI, como Pico.css) y httpx2 (bot). **Ninguna
nueva en las partes A y B.** La parte C agrega Pillow (R14 y la sección siguiente).

**Almacenamiento**: PostgreSQL (Neon) en producción y SQLite en pruebas. Tablas nuevas:
`catalog_link` (A), `catalog_section` (B) y `product_photo` (C).

**Pruebas**: pytest con `TestClient`. Telegram se simula con `httpx2.MockTransport`, el reloj con
`time-machine` y el canal de prueba con `RecordingSender`. Hay dos pruebas contra PostgreSQL 18
local con `TEST_POSTGRES_URL`, que la CI omite hasta PED-113: la concurrencia del límite de 5 y
las migraciones. Línea base: **1117 pasan y 1 se omite**, con una cobertura del 99,69 %.

**Plataforma**: Render gratuito. La aplicación se apaga a los 15 minutos sin tráfico y tarda cerca
de un minuto en volver ([Render](https://render.com/docs/free), consultado el 2026-12-23).

**Rendimiento**: un viaje al servidor por toque (R4). SC-006, con 30 fotos en menos de 3 s, se
mide en la parte C.

**Restricciones**: los logs no llevan el token, el chat, el @usuario ni el pedido. La IA no
interviene en el pedido del catálogo.

## Verificación de la constitución

| Principio | Cumplimiento |
|---|---|
| I. TDD | Ciclos rojo → verde, con un alto en cada rojo. El rojo falla contra esqueletos que lanzan `NotImplementedError`, nunca por importación. Cada prueba sin rojo natural tiene su tarea de mutación |
| II. Pruebas deterministas | `MockTransport`, `time-machine`, SQLite en memoria. Solo la concurrencia y las migraciones usan PostgreSQL local, por la excepción 2.1.0 (bloqueo de filas concurrente) |
| III. Calidad | Cobertura ≥ 80 %, ruff, format y mypy al cerrar cada parte |
| IV. Stack y YAGNI | Jinja2, HTMX y Pico.css sin JavaScript propio; sin dependencias nuevas en A; Pillow justificada en C. La lógica vive en los servicios y no en el adaptador del canal (ADR 0006). Sin servicios de pago |
| V. La IA asiste | El pedido del catálogo no consulta la IA; los precios salen del catálogo; el dueño confirma como siempre |
| VI. Seguridad | Solo se guarda el hash del token. El chat se borra al vencer. Logs sin datos personales y con el token oculto en el acceso. La gestión exige sesión (RD-2) |
| VII. Trazabilidad | Rama `feature/PED-118-…`, commits `tipo(PED-118)` y un PR por parte |
| VIII. Aislamiento | `business_id` y llaves compuestas en las tablas nuevas; el enlace fija el negocio (FR-021). Las políticas de RLS llegan con PED-114, que debe incluir estas tablas y el borrado global de enlaces vencidos |

**Resultado**: pasa sin violaciones. Sin entradas en complejidad.

## Estructura del proyecto

```text
specs/007-catalogo-con-fotos/
├── spec.md · plan.md · research.md · data-model.md · quickstart.md · tasks.md
└── contracts/ catalog-links.md · catalog-pages.md

app/
├── security.py                    # A: PUBLIC_PREFIXES
├── main.py                        # A: channel_senders, filtro de uvicorn.access
├── models/catalog_link.py         # A (nuevo)
├── models/quote.py                # A: origin, order_key, AiOutcome.NOT_USED
├── repositories/catalog_links.py  # A (nuevo)
├── services/catalog_links.py      # A (nuevo): emitir, resolver y borrar enlaces
├── services/catalog_orders.py     # A (nuevo): selección, precios y pedido
├── services/channels.py           # A (nuevo): ChannelSender y TelegramSender
├── services/telegram.py           # A: reply_markup
├── services/telegram_replies.py   # A: textos sin comandos, resumen y owner_notice
├── routers/catalog_page.py        # A (nuevo): /pedir/…
├── routers/telegram.py            # A: emite el enlace y adjunta el botón
├── routers/quotes.py              # A: «Llegó por el catálogo»
├── templates/catalog_page/        # A (nuevo): catalog.html, order.html, done.html, invalid.html
├── models/section.py              # B (nuevo): CatalogSection y SectionInput
├── models/catalog.py              # B: Product.section_id con la llave compuesta
├── repositories/sections.py       # B (nuevo)
├── services/sections.py           # B (nuevo): crear, renombrar, ordenar, eliminar y asignar
├── services/catalog_orders.py     # B: catalog_view agrupa por sección
├── routers/sections.py            # B (nuevo): /secciones… (del dueño)
├── routers/catalog.py             # B: /productos/{id}/seccion
├── templates/sections/            # B (nuevo), con los estilos de las páginas de productos
├── models/photo.py                # C (nuevo): ProductPhoto
├── repositories/photos.py         # C (nuevo)
├── services/photos.py             # C (nuevo): reducir, guardar, reemplazar, quitar y leer
├── routers/photos.py              # C (nuevo): /fotos/{business_id}/{photo_key}
├── routers/fonts.py               # C (nuevo): /fuentes/figtree-latin-wght-normal.woff2
├── routers/catalog.py             # C: /productos/{id}/foto y /foto/eliminar
├── templates/catalog/detail.html  # C: la foto y su formulario
├── templates/catalog_page/        # C: la foto en la tarjeta y el acabado visual (R15)
└── static/fuentes/               # C (nuevo): Figtree woff2 y OFL.txt
migrations/versions/               # A, B y C: una migración por parte

tests/
├── unit/        test_catalog_links.py · test_catalog_orders.py · test_channels.py
│                test_telegram_replies.py · test_arquitectura_canales.py · test_log_redaction.py
└── integration/ test_catalog_page.py · test_catalog_taps.py · test_route_protection.py
                 test_telegram_webhook.py · test_quote_pages.py · test_migrations.py
                 test_catalog_links_postgres.py · test_migrations_postgres.py
```

## Documentación al cerrar la parte A

- `specs/004-cotizacion-con-ia/contracts/quote-service.md`: el origen, `not_used` y `order_key`.
- `specs/008-mensajes-sin-pedido/contracts/quote-service.md`: los textos con el botón.
- `docs/despliegue.md`: el borrado diferido del chat y el filtro del registro de accesos.

## Dependencia nueva de la parte C: Pillow

La constitución pide justificar en este plan toda dependencia nueva (principio IV).

- **Por qué**: FR-017 exige aceptar JPEG, PNG y WebP, reducirlos a 150 KB como máximo y quitarles
  los datos ocultos. La biblioteca estándar de Python no decodifica ninguno de esos formatos, así
  que sin un decodificador no se puede cumplir.
- **Cuál**: `pillow>=13.0.0`, con licencia `MIT-CMU`
  (https://pypi.org/pypi/pillow/json, consultado el 2026-12-26). Trae ruedas para Linux (`manylinux_2_28_x86_64` para
  Python 3.12, según `uv.lock`), así que Render no necesita bibliotecas del sistema, y sus tipos («Typing :: Typed») sirven para
  `mypy --strict`.
- **Su riesgo**: la 13.0.0 corrige los avisos que tocan JPEG, PNG, EXIF y WebP. El único abierto
  ese día está en `ImageMath`, que no se usa. Solo se habilitan los decodificadores JPEG, PNG y WebP
  (R14, punto a).
- **Dónde se usa**: solo en `app/services/photos.py`.

## Seguimiento de complejidad

Sin violaciones.
