# Guía de verificación: PED-118 · HU-25 (parte A)

Los detalles están en [contracts/](contracts/) y [data-model.md](data-model.md).

## Pruebas automáticas

```bash
uv run pytest                                   # todo, con cobertura ≥ 80 %
uv run ruff check . && uv run ruff format --check . && uv run mypy
```

Solo con un PostgreSQL 18 **local y desechable**, nunca Neon ni producción, como en el quickstart
1.1 de PED-112:

```bash
podman run --rm -d --name pedidofacil-pg-test -e POSTGRES_PASSWORD=prueba \
  -p 127.0.0.1:55432:5432 docker.io/library/postgres:18
TEST_POSTGRES_URL='postgresql://postgres:prueba@127.0.0.1:55432/postgres' uv run pytest \
  tests/integration/test_catalog_journey_postgres.py tests/integration/test_catalog_links_postgres.py \
  tests/integration/test_migrations_postgres.py tests/integration/test_quote_numbering_postgres.py
podman stop pedidofacil-pg-test
```

Con esa variable corren las pruebas que sin ella se omiten: el recorrido por las rutas con los
valores más largos de cada columna nueva (SQLite no aplica el largo de `VARCHAR`), el vencimiento
con `timestamptz`, la concurrencia del máximo de 5 cotizaciones por enlace y del `order_key`, y el
`upgrade` y `downgrade` de la migración.

## Verificación manual

Estos puntos no se automatizan sin un navegador. Playwright queda fuera por decisión del autor del
2026-12-23 ([research](research.md) R9):

| Qué | Cómo | Esperado |
|---|---|---|
| 360 px | Abrir el enlace con las herramientas del navegador en 360 × 740, en el catálogo, el resumen (con «Domicilio» elegido) y la confirmación | Sin desplazamiento horizontal; la barra con el botón principal siempre visible abajo; los botones de al menos 44 px; el guayaba solo en lo que se toca, también en modo oscuro |
| Lector de pantalla | VoiceOver (iOS) o TalkBack (Android) sobre el catálogo, el resumen y un error (por ejemplo, un enlace vencido) | Cada botón dice qué hace («Agregar Torta de chocolate — Tamaño: Mediana», «Quitar uno de Café»); la cantidad y el total se anuncian al cambiar; el error se lee completo, con lo que hay que hacer |
| Mini App en un celular real | Desde un chat privado con el bot de producción, en un celular con la app de Telegram, saludar y tocar «Ver catálogo»; repetir desde un grupo | En el chat privado se abre dentro de Telegram, sin pasar al navegador, y agregar y cambiar cantidades no recarga la página; en el grupo se abre en el navegador |
| Pedido de punta a punta en producción | Con el despliegue verificado, desde un chat propio: Ver catálogo → Agregar → Agregar → Ver pedido → elegir «Domicilio» con dirección y día → Pedir cotización | 5 toques sin contar la entrega; la confirmación y el chat muestran el mismo resumen y el mismo total; el dueño recibe el aviso por Telegram y ve «Llegó por el catálogo» en el detalle, sin aviso de la IA; recargar la confirmación no repite nada. La cotización de prueba queda en la lista del dueño, porque todavía no hay forma de descartarla: anotar su número |
| SC-001 y SC-007 | 5 personas que nunca usaron el bot piden dos productos sin ayuda | Al menos 4 terminan en menos de 2 minutos; nadie pregunta qué tocar |
| Borrado del chat | En la base de un ambiente de prueba, esperar a que venza un enlace y luego abrir cualquier otro | La fila del enlace vencido ya no existe |
