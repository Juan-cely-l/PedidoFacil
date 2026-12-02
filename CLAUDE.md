# PedidoFácil: instrucciones para Claude Code

La constitución (`.specify/memory/constitution.md`) prevalece sobre este archivo.

## Contexto
- App que convierte el mensaje de un cliente en una cotización con los precios del catálogo. Un bot de Telegram atiende al cliente, arma la cotización y le avisa al dueño, que la revisa en la web y la confirma con el cliente. Sin inventario ni compras (ADR 0004).
- Proyecto individual gestionado en Jira (proyecto `PED`). Nació como trabajo de curso (entregado el 26 de noviembre de 2026) y continúa sin plazo en su versión 2, cuyo objetivo es que varios negocios usen la misma instancia (ADR 0005 a 0007).
- El autor viene de Spring Boot: al explicar código, relaciónalo con su equivalente en Spring cuando ayude (Depends ↔ inyección de dependencias, Pydantic ↔ DTO + Bean Validation, Alembic ↔ Flyway, TestClient ↔ MockMvc).

## Comandos
- Dependencias: `uv sync` · agregar: `uv add <paquete>` o `uv add --dev <paquete>` (nunca pip)
- Pruebas: `uv run pytest`
- Calidad: `uv run ruff check . && uv run ruff format . && uv run mypy`
- Migraciones: `uv run alembic revision --autogenerate -m "..."` · `uv run alembic upgrade head`
- App local: `uv run fastapi dev app/main.py`

## Stack y arquitectura
- FastAPI en capas: `app/routers/` → `app/services/` → `app/repositories/`; modelos en `app/models/`; plantillas en `app/templates/`.
- SQLModel + Alembic (nunca `create_all` fuera de las pruebas). SQLite en local y pruebas; PostgreSQL (Neon) en producción vía `DATABASE_URL`.
- Interfaz: Jinja2 + HTMX + Pico.css. Sin frameworks de frontend en la web.
- IA: Pydantic AI con Gemini. En pruebas: `TestModel`/`FunctionModel` y `ALLOW_MODEL_REQUESTS=False`.
- Telegram: Bot API con httpx2 y webhook en `app/routers/telegram.py`; en pruebas, `httpx2.MockTransport`.
- Montos: enteros en pesos (nunca float).
- Login: Google OAuth 2.0 con authlib sobre SessionMiddleware; sin contraseñas. Solo entran los correos de OWNER_EMAILS. En pruebas se sustituye el cliente OAuth y nunca se llama a Google.
- Pruebas: `tests/unit` (servicios, sin HTTP) y `tests/integration` (endpoints con `TestClient`); fechas congeladas con `time-machine`.

## Hacia dónde va (versión 2)
Decidido en los ADR, pero **nada de esto está construido todavía**; no lo des por existente:
- Multi-inquilino: toda tabla con datos de negocio lleva `business_id` y los datos se aíslan por negocio con Row-Level Security de PostgreSQL (ADR 0005).
- WhatsApp como segundo canal junto a Telegram, con un número por negocio (ADR 0006).
- Aplicación móvil nativa con React Native y Expo sobre una API JSON con autenticación por token, sin reescribir la web (ADR 0007).

## Commits (automáticos, siguiendo TDD)
- Toma la clave de Jira del nombre de la rama (`feature/PED-12-...` → `PED-12`); nunca trabajes ni hagas commits en `main`.
- Haz commit en cada fase del ciclo TDD, con el formato `tipo(PED-XX): descripción` en español:
  1. Rojo: después de que yo apruebe la prueba que falla → `test(PED-XX): ...`
  2. Verde: cuando `uv run pytest` pase completo → `feat(PED-XX): ...` o `fix(PED-XX): ...`
  3. Refactor (si hubo): con todo en verde → `refactor(PED-XX): ...`
- En la fase roja, las líneas de prueba que referencian código aún inexistente llevan # type: ignore[<código>]; el commit verde los retira.
- Antes de los commits verde y refactor, ejecuta `uv run pytest`, `uv run ruff check .` y `uv run mypy`; si algo falla, corrige primero.
- Si un hook de pre-commit modifica archivos o falla, corrige, vuelve a hacer `git add` y repite el commit. Nunca uses `--no-verify`.
- Mantén la línea `Co-Authored-By` que agregas por defecto (declara el uso de IA).
- No hagas push ni abras PR sin que te lo pida.


## Reglas de trabajo
- TDD estricto: escribe la prueba, ejecútala y muéstrame que falla por la razón esperada; luego escribe el código mínimo para que pase; luego refactoriza con todo en verde.
- Detente después de la fase roja de cada tarea para que revise la prueba antes de implementar.
- Nunca llames a la API real de Gemini ni a ningún servicio externo en las pruebas.
- Agrega dependencias solo cuando la historia actual las necesite.
- No modifiques `.github/`, `.pre-commit-config.yaml`, la configuración de herramientas en `pyproject.toml` ni la constitución sin pedírmelo.
- Interfaz, docstrings, mensajes y nombres de pruebas en español; identificadores de código en inglés.
- La IA nunca calcula precios ni totales; si una prueba o un plan lo propone, detente y avísame.
- Toda afirmación sobre precios, límites o políticas de un servicio externo lleva su URL y la fecha de consulta («consultado el AAAA-MM-DD»); si no hay fuente, no se escribe la afirmación.
