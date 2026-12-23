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
TEST_POSTGRES_URL=postgresql+psycopg://… uv run pytest
```

Con esa variable corren dos pruebas que sin ella se omiten: la de concurrencia del máximo de 5
cotizaciones por enlace y la de `upgrade` y `downgrade` en PostgreSQL.

## Verificación manual

Estos puntos no se automatizan sin un navegador. Playwright queda fuera por decisión del autor del
2026-12-23 ([research](research.md) R9):

| Qué | Cómo | Esperado |
|---|---|---|
| 360 px | Abrir el enlace con las herramientas del navegador en 360 × 740 | Sin desplazamiento horizontal; la barra con «Ver pedido» siempre visible abajo; botones de al menos 44 px |
| Lector de pantalla | VoiceOver o TalkBack sobre el catálogo y el resumen | Cada botón dice qué agrega («Agregar Torta de chocolate — Mediana»); la cantidad y el total se anuncian al cambiar |
| Mini App en un celular real | Desde un chat privado con el bot en producción, en un celular, tocar «Ver catálogo» | Se abre dentro de Telegram, sin pasar al navegador; agregar y cambiar cantidades no recarga la página |
| Recorrido completo | Ver catálogo → Agregar → Agregar → Ver pedido → Pedir cotización | 5 toques; el resumen llega al chat; el dueño recibe el aviso y ve «Llegó por el catálogo» |
| SC-001 y SC-007 | 5 personas que nunca usaron el bot piden dos productos sin ayuda | Al menos 4 terminan en menos de 2 minutos; nadie pregunta qué tocar |
| Borrado del chat | En la base de un ambiente de prueba, esperar a que venza un enlace y luego abrir cualquier otro | La fila del enlace vencido ya no existe |
