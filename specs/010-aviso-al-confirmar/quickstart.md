# Guía de validación: PED-90 · HU-16 Aviso al cliente al confirmar

Cómo comprobar que la historia funciona. Los contratos están en
[contracts/quote-confirmation.md](contracts/quote-confirmation.md) y los campos, en
[data-model.md](data-model.md).

## 1. Pruebas automáticas (cada parte)

```bash
uv run pytest
uv run ruff check . && uv run ruff format --check . && uv run mypy
```

Esperado: todo en verde, cobertura ≥ 80 % con ramas, y ninguna llamada real a Telegram ni a
Gemini (`httpx2.MockTransport`, `ALLOW_MODEL_REQUESTS=False`).

### 1.1 Pruebas de PostgreSQL (opcionales en local; la CI las omite hasta PED-113)

Con un PostgreSQL local y desechable, nunca Neon ni producción:

```bash
TEST_POSTGRES_URL=postgresql://…@localhost/… uv run pytest \
  tests/integration/test_migrations_postgres.py \
  tests/integration/test_quote_confirmation_postgres.py
```

Esperado: la migración sube y baja en PostgreSQL (parte A), y las carreras confirmar contra
confirmar y editar contra confirmar terminan con un solo envío y sin ediciones sobre una
confirmada (parte B).

## 2. Recorrido manual en local (parte B)

Con la app local (`uv run fastapi dev app/main.py`), sin bot de Telegram configurado:

1. Crea una cotización en la web con una línea «Por revisar». El detalle no muestra «Confirmar
   pedido» y dice «Revisar las líneas marcadas «Por revisar»».
2. Resuelve la línea. Aparece «Confirmar pedido». Tócalo: la página dice «Confirmada el …» y «Esta
   cotización no llegó por un chat: no hay a quién avisar». Ya no hay formularios de edición.
3. Recarga el formulario de confirmar (reenvío del POST): vuelve al mismo detalle, sin error.
4. En la lista, esa cotización dice «Confirmada» y las demás «Borrador».
5. Prueba la página a 360 px de ancho (constitución): el botón y los textos del aviso caben sin
   desplazamiento horizontal.

## 3. Recorrido con el bot (después de desplegar la parte B)

Con el bot de producción o de pruebas, nunca desde la suite:

1. Pide por el bot con un mensaje que la IA reconozca entera. En la web, confirma. El chat recibe
   «¡Tu pedido está confirmado!» con las líneas, el total y la entrega indicada, en menos de 5 s
   (SC-001). La página dice «Le enviamos el resumen al cliente por Telegram».
2. Pide otra vez por el bot, bloquea el bot desde la cuenta del cliente y después confirma: la
   página dice «El resumen no le llegó al cliente» con el @usuario y «El cliente bloqueó el bot».
3. Toca «Confirmar pedido» dos veces seguidas: llega un solo aviso (SC-002).

## 4. Registros

Durante el recorrido 3, los logs de Render muestran `Cotización confirmada:` y `Aviso al
cliente:` con el número, el negocio, el estado y el código. No aparecen el texto del aviso, el
chat ni el @usuario.

## 5. Limpieza de los 30 días (parte C)

Solo con las pruebas de `time-machine`: 30 días menos un segundo conserva el contacto; 30 días
exactos lo borra, al crear una cotización o emitir un enlace. Arrancar la app no toca la base
(`test_sin_la_variable_el_arranque_no_toca_la_base_ni_registra_nada` sigue en verde).
