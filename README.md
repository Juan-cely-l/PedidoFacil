# PedidoFácil

Cotizaciones para emprendimientos que reciben pedidos por chat. El cliente le escribe a un bot de Telegram y elige en un catálogo con fotos, o manda su pedido escrito, y recibe la cotización con los precios del negocio. El dueño recibe un aviso, la revisa en la web y le escribe al cliente para confirmarla.

Nació como proyecto final de Ingeniería de Software y sigue en desarrollo. Se gestiona en Jira, en el proyecto `PED`.

## Qué hace hoy

**Para el cliente, en Telegram:**
- El bot responde con el botón «Ver catálogo», que abre una página web con los productos, sus fotos y sus secciones. No hay que instalar nada ni crear una cuenta.
- En la página elige productos, presentaciones y cantidades, y toca «Pedir cotización». El resumen le llega también al chat. Cada enlace vence a las 23 horas y admite hasta 5 cotizaciones.
- También puede escribir el pedido con sus palabras: la IA reconoce los productos y las cantidades. Lo que no reconoce queda «Por revisar», sin precio.
- Un saludo o un mensaje sin pedido recibe respuesta, pero no se guarda como cotización.

**Para el dueño, en la web:**
- Entra con su cuenta de Google.
- Administra el catálogo: productos, variantes con su precio, secciones y una foto por producto.
- Si configuró su chat (`OWNER_TELEGRAM_CHAT_ID`), recibe por Telegram el aviso de cada cotización, con el enlace para revisarla y el @usuario del cliente, si tiene.
- Revisa y corrige las líneas y los datos de entrega, o crea una cotización pegando el mensaje de un cliente.

**La IA nunca fija precios ni calcula totales.** Identifica productos, variantes y cantidades; el código toma los precios del catálogo y hace las cuentas. Si la IA falla, el mensaje queda guardado para completarlo a mano, y el catálogo sigue funcionando porque no la usa.

### Qué falta

Nada de esto existe todavía:

- Confirmar una cotización desde la web, con aviso automático al cliente (PED-90), y convertirla en pedido (PED-91). Hoy toda cotización queda como borrador y el dueño le escribe al cliente por su cuenta.
- El rediseño de la web del dueño (PED-119).
- Varios negocios en la misma instancia ([ADR 0005](docs/adr/0005-modelo-multi-inquilino.md)). Los datos ya se guardan por negocio, pero la app opera con uno solo y falta el aislamiento con Row-Level Security (PED-113 y PED-114).
- WhatsApp como segundo canal ([ADR 0006](docs/adr/0006-canales-de-mensajeria.md)).
- La aplicación móvil del dueño ([ADR 0007](docs/adr/0007-aplicacion-movil-nativa-y-api.md)).

## Tecnología

| Parte | Con qué |
|---|---|
| Aplicación | Python 3.12 y FastAPI |
| Datos | SQLModel y Alembic; SQLite en local, PostgreSQL (Neon) en producción |
| Páginas | Jinja2, HTMX y Pico.css |
| IA | Pydantic AI con Gemini |
| Fotos | Pillow las reduce y se guardan en la base ([ADR 0008](docs/adr/0008-almacenamiento-de-fotos.md)) |
| Mensajería | Bot API de Telegram, por webhook |
| Login | Google OAuth 2.0 con Authlib |
| Despliegue | Render, desde GitHub Actions |

El código está en capas: `app/routers/` recibe las peticiones, `app/services/` tiene las reglas y `app/repositories/` consulta la base. Los modelos están en `app/models/`, las plantillas en `app/templates/` y las migraciones en `migrations/`.

## Requisitos

- [uv](https://docs.astral.sh/uv/getting-started/installation/) (gestiona Python 3.12 y las dependencias)
- Git

## Ejecutar en local

```bash
git clone https://github.com/Juan-cely-l/PedidoFacil.git && cd PedidoFacil
uv sync                      # crea .venv con las versiones exactas de uv.lock
cp .env.example .env         # obligatorio: trae ENVIRONMENT=local
uv run pre-commit install    # instala los hooks de calidad y de mensaje de commit
uv run alembic upgrade head  # crea o actualiza las tablas de la base local
uv run python -m scripts.seed_catalog  # opcional: catálogo de demostración
uv run fastapi dev app/main.py
```

Abre http://127.0.0.1:8000/productos. La primera vez te lleva al login, que necesita las variables de Google (ver [Login con Google en local](#login-con-google-en-local)). La raíz `/` no tiene página y responde 404. La documentación de la API está en http://127.0.0.1:8000/docs.

### Ambientes

`ENVIRONMENT` admite tres valores y, **si falta, se asume `production`**, el más estricto: sin el `.env` local la app se niega a arrancar y el error indica qué variables faltan.

| Ambiente | Para qué | Base de datos | IA | Lee `.env` | `/docs` | Log por defecto |
|---|---|---|---|---|---|---|
| `test` | Pruebas y CI | SQLite en memoria | `fake` | No | Sí | INFO |
| `local` | Desarrollo | SQLite en `./pedidofacil.db` | `fake` | Sí | Sí | DEBUG |
| `production` | Render | PostgreSQL (Neon), obligatorio | `gemini` | Sí | No | INFO |

En `production` la app no arranca si falta alguna de estas variables:
- `DATABASE_URL` de PostgreSQL;
- `SECRET_KEY`, de mínimo 32 caracteres;
- `GEMINI_API_KEY`, cuando `AI_PROVIDER=gemini`;
- las variables del login con Google: `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `OWNER_EMAILS` y `PUBLIC_BASE_URL` con `https`.

Las variables del bot de Telegram son opcionales: sin ellas, el bot queda apagado y la app arranca igual. Todas las variables están explicadas en `.env.example`.

### Login con Google en local

La gestión (productos, secciones y cotizaciones) exige la sesión del dueño. Sin ella, toda ruta redirige a `/login`, salvo las de la lista de abajo. El dueño entra con su cuenta de Google, y la app no guarda contraseñas.

Quedan abiertas solo estas rutas:
- `/docs`, `/redoc` y `/openapi.json`, que no existen en producción;
- `/health`, `/health/live` y las del propio login;
- `/pedir/…`, la página del catálogo para el cliente, que protege el token del enlace;
- `/fotos/…` y la fuente de esa página;
- `/telegram/webhook`, que protege su secreto.

Para probar el login real en tu equipo:

1. **Cliente OAuth:** crea uno en Google Cloud siguiendo [docs/despliegue.md](docs/despliegue.md#3-login-con-google-google-cloud). Necesitas la pantalla de consentimiento en modo Testing, tu correo como usuario de prueba y la URI `http://127.0.0.1:8000/auth/google/callback` registrada.
2. **Variables en `.env`:**

   ```bash
   GOOGLE_CLIENT_ID=<id del cliente>.apps.googleusercontent.com
   GOOGLE_CLIENT_SECRET=<secreto del cliente>
   OWNER_EMAILS=tu-correo@gmail.com           # varios, separados por comas
   PUBLIC_BASE_URL=http://127.0.0.1:8000      # opcional: es el valor por defecto en local
   SECRET_KEY=<uv run python -c "import secrets; print(secrets.token_urlsafe(48))">
   ```

   Con `SECRET_KEY` fija, la sesión sobrevive a los reinicios de `fastapi dev`. Si falta, se genera una al azar en cada arranque y hay que volver a entrar.
3. **El mismo host:** abre la app en el host de `PUBLIC_BASE_URL`, es decir, http://127.0.0.1:8000 y no `localhost:8000`. La cookie de sesión es de un host, y Google vuelve al host de `PUBLIC_BASE_URL`. Si son distintos, el login termina en «No se completó el inicio de sesión con Google». Para usar `localhost`, pon `PUBLIC_BASE_URL=http://localhost:8000` y registra también esa URI.

Sin las variables de Google, la app arranca igual en local, pero «Entrar con Google» muestra un aviso de error.

**Las pruebas no necesitan credenciales.** Usan un proveedor de identidad simulado y un Google falso en memoria, y nunca llaman a Google ni leen el `.env`.

### Cotización con IA en local

En local, `AI_PROVIDER=fake` es el valor por defecto: la app no llama a Gemini y cada cotización
queda como borrador manual, con el aviso «La IA está desactivada en este ambiente». Así se puede
recorrer toda la historia sin clave. Para probar con Gemini, y para el recorrido completo, ver
[specs/004-cotizacion-con-ia/quickstart.md](specs/004-cotizacion-con-ia/quickstart.md).

Las pruebas nunca llaman a Gemini.

### Bot de Telegram y catálogo del cliente

Los enlaces del catálogo (`/pedir/…`) los emite el bot, así que para recorrerlo de punta a punta
hace falta un bot propio, distinto del de producción, y una URL pública con `https` a la que
Telegram pueda llamar. Cómo crear el bot y registrar su webhook está en
[docs/despliegue.md](docs/despliegue.md#4-bot-de-telegram). Las pruebas usan un Telegram simulado y
nunca lo llaman.

### Health checks

| Ruta | Consulta la base | Respuesta | Lo usa |
|---|---|---|---|
| `GET /health/live` | No | `200` con `status`, `version` y `commit` | Render (Health Check Path) |
| `GET /health` | Sí (`SELECT 1`) | `200`, o `503` si la base no responde, con `status`, `database`, `version` y `commit` | El job de despliegue de la CI |

## Comandos de calidad

| Qué | Comando |
|---|---|
| Pruebas con cobertura | `uv run pytest` |
| Lint | `uv run ruff check .` |
| Formato | `uv run ruff format .` |
| Tipos | `uv run mypy` |
| Todos los hooks sobre todo el repo | `uv run pre-commit run --all-files` |
| Agregar una dependencia | `uv add <paquete>` (o `uv add --dev <paquete>`) |

La CI (`.github/workflows/ci.yml`) ejecuta lint, formato, tipos y pruebas en cada push a `main` y en cada pull request. La cobertura mínima es del 80 %. El análisis de SonarQube Cloud es informativo y no bloquea.

Las pruebas que necesitan PostgreSQL se omiten, también en la CI, si no está `TEST_POSTGRES_URL`. Para correrlas con una base local y desechable en Docker, ver [specs/006-aislamiento-entre-negocios/quickstart.md](specs/006-aislamiento-entre-negocios/quickstart.md#11-prueba-de-concurrencia-contra-postgresql-local-research-r13).

## Flujo de trabajo

1. Cada cambio nace de un issue de Jira (`PED-XX`).
2. Las historias se especifican antes de programarlas, con Spec Kit, en `specs/NNN-…/`, y se construyen con TDD.
3. Rama: `feature/PED-XX-descripcion-corta` (o `fix/…`, `docs/…`). Los commits directos a `main` están bloqueados por un hook y por las reglas de GitHub.
4. Commits con el formato `tipo(PED-XX): descripción`, por ejemplo `feat(PED-118): secciones del catálogo`. El hook `commit-msg` lo valida.
5. Pull request con la plantilla (checklist de la Definición de Terminado). Solo se integra con la CI en verde, usando *squash merge*.

Las etiquetas `v0.1`, `v0.2` y `v1.0` corresponden a las entregas del curso.

### Documentación

- [Proceso de trabajo](docs/proceso.md): roles, Definición de Listo y de Terminado, y ceremonias.
- [Decisiones de arquitectura](docs/adr/): los ADR, del 0001 al 0008.
- [Especificaciones](specs/): una carpeta por historia.
- [Constitución](.specify/memory/constitution.md): las reglas técnicas del proyecto.

## Despliegue y recuperación

Cada cambio integrado en `main` se despliega solo a Render cuando pasa la CI, y el job comprueba en `/health` que producción corre ese commit. Al arrancar se aplican las migraciones pendientes.

La guía completa, con las variables de entorno, el rollback y los problemas conocidos, está en [docs/despliegue.md](docs/despliegue.md).

## Componentes reutilizados y uso de IA

- Dependencias de terceros: están en `pyproject.toml` y cada una conserva su licencia. La página del cliente usa la fuente Figtree, con licencia OFL ([origen](app/static/fuentes/ORIGEN.md)).
- Uso de IA en el desarrollo: el proyecto se construye con ayuda de un asistente de IA (Claude), y el autor revisa cada cambio antes de integrarlo. Los commits hechos con esa ayuda llevan la línea `Co-Authored-By`.

## Licencia

[MIT](LICENSE).
