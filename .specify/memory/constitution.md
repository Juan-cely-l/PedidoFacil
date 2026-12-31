<!--
Informe de impacto de sincronización (Sync Impact Report)
- Cambio de versión: 2.1.0 → 2.2.0 (MINOR; enmienda del 2026-12-30, PED-90)
- Origen: cambio de alcance pedido por el autor. PED-90 (HU-16) deja de ser «enviar la cotización
  desde la web con enlaces `wa.me` y `t.me/share`» y pasa a ser el aviso automático al cliente
  cuando el dueño confirma el pedido, por el mismo canal del que llegó
  (specs/010-aviso-al-confirmar, aprobada por el autor el 2026-12-30).
- Motivo: la spec 010 pide que el bot le escriba al cliente al confirmar; el preámbulo y la pila
  tecnológica describían PED-90 como envío manual con enlaces, y la constitución prevalece.
- Por qué MINOR y no PATCH: se amplía materialmente lo que la aplicación hace por los canales (el
  bot ya no solo responde: también avisa al cliente cuando el dueño confirma). No se retira ni se
  redefine ningún principio, así que no es MAJOR.
- Principios modificados: ninguno.
- Secciones modificadas: el preámbulo (alcance de PED-90) y la pila tecnológica (el aviso sale por
  el adaptador del canal; los enlaces `wa.me` y `t.me/share` siguen permitidos, pero ya no son el
  alcance de PED-90).
- Plantillas dependientes: no se modifican. CLAUDE.md no describe PED-90.
- TODO diferidos: ninguno.
- Cambio de versión: 2.0.0 → 2.1.0 (MINOR; enmienda del 2026-12-08, PED-112)
- Origen: enmienda originada en el trabajo, no cambio de alcance. La prueba de concurrencia de la
  numeración de cotizaciones de PED-112 (specs/006-aislamiento-entre-negocios, research R13) solo
  se puede observar en PostgreSQL, y no cabía en la excepción tal como estaba escrita.
- Motivo: la redacción de 2.0.0 nombraba una tecnología (Row-Level Security) en lugar del
  criterio que justifica la excepción: comportamiento que SQLite no tiene. La prueba de
  concurrencia lo dejó al descubierto: el bloqueo de filas concurrente tampoco existe en SQLite,
  que bloquea la base entera para escribir.
- Por qué MINOR y no PATCH: la excepción se ensancha y permite más que antes (pruebas contra
  PostgreSQL de comportamientos que SQLite no implementa, no solo de aislamiento con RLS). Es una
  ampliación material de la guía, no una aclaración sin cambio semántico.
- Principios modificados (sin cambio de título):
  - II. Pruebas deterministas y aisladas: la excepción a SQLite en memoria pasa de «las pruebas
    que verifican el aislamiento entre negocios» a «las pruebas de comportamientos que SQLite no
    implementa: el aislamiento con Row-Level Security y el bloqueo de filas concurrente». Se
    conserva intacta la condición «una instancia local o un servicio de la CI, nunca la base de
    producción».
- Principios añadidos: ninguno
- Secciones añadidas o eliminadas: ninguna
- Plantillas dependientes: no se modifican (leen la constitución en tiempo de ejecución).
  CLAUDE.md no repite esta regla.
- TODO diferidos: ninguno nuevo. El servicio de PostgreSQL en la CI sigue pendiente en PED-113.
- Cambio de versión: 1.3.2 → 2.0.0 (MAJOR: se retiran o relajan exigencias escritas para abrir
  la versión 2 del producto; enmienda del 2026-12-02, PED-109; ADR 0005, 0006 y 0007)
- Por qué MAJOR: el principio IV prohibía expresamente los frameworks de frontend y la API
  oficial de WhatsApp, y ambas prohibiciones se retiran; el principio II relaja una exigencia
  escrita sobre la base de datos de pruebas, que deja de ser siempre SQLite en memoria. Eso
  redefine lo que los principios permiten; no es una ampliación (MINOR) ni una aclaración
  (PATCH). A diferencia de la 1.3.0, lo retirado no queda sin nada que regular: cada exigencia
  retirada o relajada se sustituye por una regla nueva.
- Preámbulo: distingue la entrega por Telegram, que hoy hace el bot (PED-93, HU-20) junto con
  el aviso al dueño (PED-101, HU-22), del envío desde la web con enlaces `wa.me` y `t.me/share`,
  que se marca como alcance aún no construido (PED-90, HU-16), igual que la conversión en pedido
  (PED-91, HU-17); ambos siguen siendo alcance. La entrega del 2026-11-26 pasa a pasado y el
  proyecto continúa sin plazo en su versión 2.
- Principios modificados (sin cambio de título):
  - I. TDD obligatorio: la justificación cambia «parte de la evaluación académica», razón
    vencida como la del IV, por la vigente: el proceso sostiene un proyecto que mantiene una
    sola persona y permite retomarlo después de semanas sin perder el hilo.
  - II. Pruebas deterministas y aisladas: SQLite en memoria sigue siendo la regla general; las
    pruebas de aislamiento entre negocios DEBEN correr contra PostgreSQL, porque Row-Level
    Security no existe en SQLite (ADR 0005).
  - IV. Stack fijo y simplicidad (YAGNI), por dos motivos distintos:
    - Frontend y WhatsApp: «sin frameworks de frontend» pasa a «sin frameworks de frontend en
      la web»; el cliente móvil nativo usa React Native con Expo, consume una API JSON y no
      duplica lógica de negocio (ADR 0007). Se retira «la API oficial de WhatsApp queda fuera
      del alcance»; Telegram y WhatsApp son canales y la lógica vive en los servicios, nunca en
      el adaptador del canal (ADR 0006). Los enlaces `wa.me` y `t.me/share` se conservan.
    - Costo: restricción nueva; mientras el producto no tenga ingresos no depende de servicios
      de pago recurrente, y el desarrollo y la demostración caben en niveles gratuitos. La
      justificación cambia «entregable en el plazo», que ya no existe, por la razón vigente:
      superficie pequeña y cambios revisables por una sola persona.
  - V. La IA asiste, el humano decide: el estado «Por confirmar» de los pedidos del bot se
    marca como alcance aún no construido (PED-91, HU-17). La regla de que la IA nunca fija
    precios ni calcula totales no cambia.
  - VI. Seguridad y privacidad: el token del bot vive en variables de entorno mientras haya un
    solo negocio y, con varios, se guarda cifrado y nunca en texto claro (ADR 0006); la regla
    general de secretos remite a esa regla para las credenciales de canal de cada negocio. La
    lista `OWNER_EMAILS` se acota a «mientras haya un solo negocio» y se cita que el ADR 0005
    la deja sin efecto.
- Principios añadidos:
  - VIII. Aislamiento entre negocios: `business_id` en toda tabla con datos de negocio y
    aislamiento impuesto con Row-Level Security de PostgreSQL (ADR 0005). Se numera al final
    para no renumerar los principios que citan los ADR y las especificaciones.
- Secciones añadidas: ninguna (VIII es un principio dentro de «Principios fundamentales»)
- Secciones eliminadas: ninguna
- Plantillas dependientes: no se modifican en este comando (leen la constitución en tiempo de
  ejecución). CLAUDE.md ya se actualizó en el commit anterior de PED-109.
- TODO diferidos:
  1. Las tablas actuales no llevan `business_id`; cumplen el principio VIII con la migración
     del ADR 0005.
  2. La CI necesitará un servicio de PostgreSQL para las pruebas de aislamiento. Tarea aparte:
     `.github/` no se toca en esta enmienda.
  3. La restricción de costo deja dos cosas fuera por ahora: publicar en la App Store de iOS
     exige la cuota anual del Apple Developer Program (https://developer.apple.com/programs/,
     consultado el 2026-12-02), y las plantillas de utilidad de WhatsApp dentro de la ventana de
     24 horas se cobran desde el 1 de octubre de 2026
     (https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing,
     consultado el 2026-12-02).
     Ninguna bloquea el plan: el móvil se publica primero en Android y WhatsApp se desarrolla
     contra el número de prueba.
- Cambio de versión: 1.3.1 → 1.3.2 (PATCH; enmienda del 2026-11-24): el cliente HTTP es
  `httpx2`, no `httpx` (principios II y IV). Corrige un dato desactualizado desde PED-15:
  `httpx2` es la dependencia declarada en pyproject.toml, y `httpx` solo llega de forma
  transitiva (por fastapi[standard] y google-genai). No es una decisión nueva.
- Cambio de versión: 1.3.0 → 1.3.1 (PATCH; enmienda del 2026-11-24): corrección de la fecha de
  entrega final al jueves 2026-11-26 a las 5:00 p. m. Ningún principio cambia.
- Cambio de versión: 1.2.0 → 1.3.0 (MINOR; enmienda del 2026-11-20)
- Motivo: recorte de alcance. HU-18 (inventario y compras) y HU-19 (alertas de stock bajo)
  salieron del backlog del proyecto en la planificación del Sprint 2, el 2026-11-18 (ADR 0004).
- Por qué MINOR y no MAJOR: ningún principio se elimina ni se redefine; los siete conservan su
  título, su propósito y su justificación. Lo que cambia es el alcance del producto: los puntos
  retirados describían funcionalidad que salió del backlog y ya no tienen nada que regular. Por
  analogía con las reglas de versionado, es un cambio material de la guía (MINOR), no una
  redefinición (MAJOR) ni una corrección de redacción (PATCH).
- Vacío en la gobernanza: las reglas de versionado no contemplan el caso de retirar una exigencia
  de un principio que se conserva. MAJOR cubre eliminar o redefinir un principio; MINOR, agregar
  o ampliar; PATCH, aclarar sin cambio semántico. Retirar una exigencia por recorte de alcance
  no encaja en ninguna; aquí se clasifica como MINOR por la razón anterior. Queda pendiente
  precisarlo en la sección de gobernanza en una enmienda futura.
- Preámbulo: sin «disponibilidad del inventario», sin descuento de existencias al convertir en
  pedido y sin alertas de stock bajo; se declara que la aplicación no lleva inventario.
- Principios modificados (sin cambio de título):
  - IV. Stack fijo y simplicidad (YAGNI): se retira «El descuento de inventario DEBE hacerse
    dentro de una transacción».
  - V. La IA asiste, el humano decide: se retira la exigencia de marcar los productos sin
    unidades; el bot responde solo si reconoció todos los productos (sin condición de
    disponibilidad); los pedidos del bot quedan «Por confirmar» sin mención al descuento de
    inventario.
  - VI. Seguridad y privacidad: el ejemplo de información interna ya no es el inventario.
- Secciones añadidas: ninguna
- Secciones eliminadas: ninguna
- Plantillas dependientes: no se modifican en este comando (leen la constitución en tiempo de
  ejecución). CLAUDE.md se actualiza en el mismo commit.
- TODO diferidos: precisar en la gobernanza cómo se versiona retirar una exigencia de un
  principio que se conserva.
-->

# Constitución de PedidoFácil

PedidoFácil es una aplicación web que atiende los pedidos de un emprendimiento desde el primer
mensaje del cliente. Una IA identifica los productos que pide el cliente; la aplicación arma la
cotización con los precios del catálogo y, cuando el cliente acepta, la convierte en pedido
(alcance aún no construido: PED-91, HU-17). Un bot de Telegram atiende únicamente a los
clientes: hoy les entrega la cotización por Telegram (PED-93, HU-20) y avisa al dueño de cada
una (PED-101, HU-22). Avisar automáticamente al cliente, por el mismo canal, cuando el dueño
confirma la cotización es alcance aún no construido (PED-90, HU-16). La aplicación no lleva
inventario ni registra compras. No existe página pública de seguimiento. Es un proyecto
individual gestionado con Scrum en Jira (proyecto PED). Se entregó como trabajo académico
(Ingeniería de Software) el jueves 2026-11-26 y continúa sin plazo en su versión 2.

## Principios fundamentales

### I. TDD obligatorio (NO NEGOCIABLE)

- NO DEBE existir código de producción sin una prueba que haya fallado primero.
- El ciclo es estrictamente rojo → verde → refactor.
- En `tasks.md`, cada tarea de implementación DEBE ir precedida de su tarea de prueba.
- Antes de implementar se DEBE ejecutar `uv run pytest` y confirmar que la prueba nueva falla
  por la razón esperada (no por un error de importación, sintaxis o configuración).
- La evidencia DEBE quedar en el historial del PR: un commit `test(...)` en rojo, luego
  `feat(...)` o `fix(...)` en verde y, si aplica, `refactor(...)`.

**Justificación**: la prueba que falla primero demuestra que verifica el comportamiento nuevo y
deja evidencia auditable del proceso. Ese proceso sostiene un proyecto que mantiene una sola
persona, y es lo que permite retomarlo después de semanas sin perder el hilo.

### II. Pruebas deterministas y aisladas

- Ninguna prueba ni la CI DEBE hacer llamadas de red reales.
- La IA se prueba con `TestModel` o `FunctionModel` de Pydantic AI, y
  `ALLOW_MODEL_REQUESTS=False` DEBE estar activado globalmente en las pruebas.
- La Bot API de Telegram DEBE simularse con `httpx2.MockTransport`.
- Las pruebas NUNCA DEBEN llamar a Google: el cliente OAuth se sustituye con
  `app.dependency_overrides` o `httpx2.MockTransport`.
- La base de datos de pruebas DEBE ser SQLite en memoria, salvo las pruebas de comportamientos
  que SQLite no implementa —el aislamiento con Row-Level Security y el bloqueo de filas
  concurrente—: esas DEBEN correr contra PostgreSQL (una instancia local o un servicio de la CI,
  nunca la base de producción).
- Cuando un comportamiento dependa del día actual, la fecha DEBE congelarse con
  `time-machine`.
- Las pruebas unitarias (servicios y lógica, sin HTTP) van en `tests/unit`; las de integración
  (endpoints con `TestClient`) van en `tests/integration`.

**Justificación**: pruebas que dependen de la red, del reloj o de un servicio externo son lentas,
cuestan dinero (cuota de Gemini) y fallan de forma intermitente.

### III. Calidad como puerta de integración

- Cobertura DEBE ser ≥ 80 %, incluyendo ramas.
- `mypy --strict`, `ruff check` y `ruff format --check` DEBEN pasar sin errores.
- El check de CI «Calidad y pruebas» DEBE pasar antes de integrar cualquier cambio a `main`.

**Justificación**: una puerta automática y objetiva sustituye la revisión por pares que un
proyecto individual no tiene.

### IV. Stack fijo y simplicidad (YAGNI)

- Python 3.12 gestionado con uv.
- FastAPI con arquitectura en capas: routers → services → repositories; modelos en
  `app/models`. Los routers NO DEBEN acceder a repositorios directamente.
- SQLModel + Alembic para persistencia; `create_all` NO DEBE usarse fuera de las pruebas.
- SQLite en local y PostgreSQL (Neon) en producción, seleccionados vía `DATABASE_URL`.
- Interfaz con Jinja2 + HTMX + Pico.css; sin frameworks de frontend en la web.
- El cliente móvil nativo usa React Native con Expo y consume una API JSON del backend; NO DEBE
  duplicar lógica de negocio, que vive en los servicios (ADR 0007).
- Extracción con Pydantic AI y Gemini.
- Integración con la Bot API de Telegram mediante llamadas directas con `httpx2` y un webhook en
  FastAPI; NO DEBEN usarse librerías de bots.
- El aviso al cliente cuando el dueño confirma (PED-90) sale por el adaptador del canal del que
  llegó el pedido. Los enlaces `wa.me` y `t.me/share` siguen permitidos para enviar a mano desde la
  web, pero no son el alcance de PED-90.
- Telegram y WhatsApp son canales de mensajería; WhatsApp se integra mediante su API, con un
  número por negocio. La lógica DEBE vivir en los servicios y NUNCA en el adaptador del canal
  (ADR 0006).
- Mientras el producto no tenga ingresos, NO DEBE depender de servicios de pago recurrente: el
  desarrollo y la demostración DEBEN ser posibles en los niveles gratuitos de Neon, Render,
  GitHub Actions y Gemini, con el número de prueba de WhatsApp y con Expo en Android.
- Los montos DEBEN guardarse como enteros en pesos colombianos (COP), nunca como `float`.
- Autenticación del dueño con Google OAuth 2.0 (OpenID Connect) mediante `authlib`, sobre el
  `SessionMiddleware` de Starlette. La aplicación NO DEBE guardar contraseñas.
- Despliegue en Render con su runtime nativo de Python y uv.
- Toda dependencia nueva DEBE justificarse en `plan.md` y agregarse con `uv add` solo cuando
  una historia la necesite.
- NO DEBEN crearse capas ni abstracciones sin un uso actual; el alcance DEBE ser proporcional a
  una sola persona.

**Justificación**: un stack fijo elimina decisiones repetidas y la simplicidad mantiene la
superficie pequeña y los cambios revisables por una sola persona.

### V. La IA asiste, el humano decide

- La IA identifica productos, variantes y cantidades, pero NUNCA DEBE fijar precios: los totales
  los calcula el código a partir del catálogo.
- Los productos no reconocidos DEBEN quedar marcados; NUNCA DEBEN inventarse datos.
- El bot solo DEBE responder por su cuenta si reconoció todos los productos; en cualquier otro
  caso avisa al cliente y notifica al dueño.
- Los pedidos creados por el bot DEBEN quedar en estado «Por confirmar» hasta que el dueño los
  confirme (alcance aún no construido: PED-91, HU-17).
- DEBE existir siempre un respaldo manual cuando la IA falla, tarda más de 15 s o devuelve datos
  inválidos.

**Justificación**: un precio o un producto inventado por la IA genera cobros y entregas
erróneas; calcular los totales en código y dejar la confirmación al dueño mantiene la
responsabilidad en el humano mientras la IA ahorra tiempo.

### VI. Seguridad y privacidad

- Los secretos del sistema DEBEN vivir solo en variables de entorno; `.env.example` documenta las
  claves sin valores. Las credenciales de canal de cada negocio siguen la regla del token del
  bot.
- El webhook de Telegram DEBE validar la cabecera `X-Telegram-Bot-Api-Secret-Token` y rechazar
  las peticiones que no la incluyan o no coincidan.
- Mientras haya un solo negocio, el token del bot DEBE vivir solo en variables de entorno. Con
  varios negocios, el token de cada negocio DEBE guardarse cifrado y NUNCA en texto claro
  (ADR 0006).
- Los mensajes enviados a clientes NO DEBEN incluir datos de otros clientes ni información
  interna del negocio.
- Los logs NO DEBEN contener datos personales ni claves.
- Mientras haya un solo negocio, el acceso DEBE restringirse con una lista blanca de correos
  autorizados (`OWNER_EMAILS`): autenticarse con Google no basta para entrar. El ADR 0005 deja
  sin efecto esta lista al pasar a varios negocios.
- La cookie de sesión DEBE ser `httponly` y `samesite=lax`, y `secure` en producción.
- Los tokens de OAuth y los `id_token` NO DEBEN aparecer en logs ni en mensajes de error.

**Justificación**: el webhook es un endpoint público que cualquiera podría invocar y los datos de
clientes son personales; sin el secreto, un tercero podría crear pedidos falsos, y un mensaje mal
armado podría filtrar datos ajenos o del negocio. Cualquier persona tiene cuenta de Google, así
que solo la lista blanca separa al dueño del resto; y una cookie robada o un token en un log
darían acceso a todo el negocio.

### VII. Trazabilidad

- Cada especificación DEBE corresponder a una historia de Jira y llevar su clave (PED-XX) en el
  título.
- Ramas: `feature/PED-XX-descripcion`.
- Commits: `tipo(PED-XX): descripción`.
- La integración a `main` se hace solo por pull request con squash merge.

**Justificación**: enlaza cada cambio con su historia del backlog Scrum, de la especificación al
commit.

### VIII. Aislamiento entre negocios

- Toda tabla con datos de negocio DEBE llevar `business_id`.
- El aislamiento entre negocios DEBE imponerse en la base de datos con Row-Level Security de
  PostgreSQL, no solo en el código de la aplicación (ADR 0005).

**Justificación**: con varios negocios en la misma base, un filtro olvidado en una consulta nueva
basta para que un negocio vea los precios, los clientes y los pedidos de otro. Si es la base la
que no entrega las filas ajenas, el aislamiento no depende de que cada consulta acierte.

## Restricciones adicionales

- La interfaz DEBE estar en español y ser usable en pantallas de 360 px de ancho.
- Los identificadores de código (variables, funciones, clases, módulos) DEBEN estar en inglés.
- Docstrings, mensajes al usuario y nombres de pruebas DEBEN estar en español.

## Flujo de desarrollo y puertas de calidad

1. Historia en Jira (PED-XX) → `/speckit-specify` → `/speckit-clarify` si hay ambigüedades.
2. `/speckit-plan`: la verificación de constitución del plan DEBE pasar; toda violación se
   justifica en la sección de complejidad de `plan.md`.
3. `/speckit-tasks`: cada tarea de implementación precedida de su tarea de prueba (Principio I).
4. `/speckit-analyze` DEBE ejecutarse antes de `/speckit-implement`.
5. Implementación en rama `feature/PED-XX-descripcion` siguiendo rojo → verde → refactor.
6. Pull request a `main`; el check «Calidad y pruebas» DEBE pasar; integración con squash merge.

## Gobernanza

- Esta constitución prevalece sobre cualquier otra práctica o instrucción del proyecto.
- Solo se modifica mediante pull request que actualice la versión según versionado semántico:
  - **MAJOR**: se elimina o redefine un principio.
  - **MINOR**: se agrega un principio o sección, o se amplía materialmente una guía.
  - **PATCH**: aclaraciones, redacción o correcciones sin cambio semántico.
- Todo plan y todo PR DEBEN verificar el cumplimiento de estos principios; cualquier violación
  DEBE justificarse en la sección de complejidad (Complexity Tracking) de `plan.md`.
- La guía operativa para el agente de desarrollo está en `CLAUDE.md`.

**Versión**: 2.2.0 | **Ratificada**: 2026-11-11 | **Última enmienda**: 2026-12-30
