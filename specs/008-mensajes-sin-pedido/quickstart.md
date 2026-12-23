# Guía de verificación: PED-117 · HU-24

Cómo comprobar que la historia funciona. Los detalles de los tipos están en
[contracts/quote-service.md](contracts/quote-service.md).

## Requisitos

- `uv sync`. No hacen falta servicios externos: las pruebas usan `FunctionModel` o `TestModel`
  y `httpx2.MockTransport` (principio II).

## Pruebas automáticas

```bash
uv run pytest tests/unit/test_greetings.py           # FR-001: lista, signos, emojis, combinaciones
uv run pytest tests/unit/test_quote_service.py       # FR-002 a FR-004, FR-008, numeración
uv run pytest tests/unit/test_telegram_replies.py    # FR-007: aviso del escenario 5
uv run pytest tests/integration/test_telegram_webhook.py   # los seis escenarios por el webhook
uv run pytest tests/integration/test_quote_pages.py  # FR-006: «hola» pegado en la web se guarda
uv run pytest                                         # todo, con cobertura ≥ 80 %
uv run ruff check . && uv run ruff format --check . && uv run mypy
```

## Verificación manual (opcional, después del despliegue)

Con el bot conectado y al menos un producto en el catálogo:

| Envío al bot | Esperado |
|---|---|
| `hola` | La bienvenida. La lista de `/cotizaciones` no cambia y el dueño no recibe aviso. |
| `Buenas tardes!! 👋` | Igual que `hola`. |
| `¿hasta qué hora atienden?` | La guía para pedir. La lista no cambia y el dueño no recibe aviso. |
| `hola, quiero 2 panes` (con pan en el catálogo) | La cotización, con el siguiente número. El dueño recibe aviso. |
| `para el sábado a las 3` | La guía para pedir. Se guarda sin líneas y el dueño recibe aviso «sin productos, solo datos de entrega». |

En la web, pegar `hola` en «Nueva cotización» debe crear un borrador.
