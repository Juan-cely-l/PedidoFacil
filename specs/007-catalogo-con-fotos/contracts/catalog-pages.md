# Contrato: páginas públicas del catálogo y envío por canal (partes A y B)

`app/routers/catalog_page.py` muestra y recibe. No calcula precios, no numera y no lee
repositorios (prueba de arquitectura, [research](../research.md) R3). Todas las rutas quedan bajo
el prefijo público `/pedir/` (R8).

## Rutas

| Método y ruta | Responde |
|---|---|
| `GET /pedir/{token}?s=…` | El catálogo: productos y presentaciones con su precio y un botón «Agregar» cada uno; la barra fija con la cantidad, el total, «Ver pedido» (deshabilitado si no hay nada elegido) y el formulario `#seleccion` |
| `GET /pedir/{token}?s=…&op=…` | Aplica la operación (`mas`, `menos` o `quitar` y el ítem) a la selección. Con `HX-Request`: 200 con la tarjeta del producto (`#p-{id}`) y la barra (`hx-swap-oob`), y la dirección canónica en `HX-Push-Url`. Sin esa cabecera: 303 a la dirección canónica, sin `op`, con el ancla `#p-{id}` |
| `GET /pedir/{token}/pedido?s=…` | El resumen: líneas, total, entrega opcional, «Pedir cotización», «Seguir eligiendo» y los campos ocultos `seen_total` y `order_key`. Sin selección, `303` al catálogo |
| `POST /pedir/{token}/pedido` | Llama a `place_catalog_order`. Si se guardó o ya existía, `303` a `/pedir/{token}/listo/{order_key}`. En cualquier otro caso, el resumen otra vez con su mensaje (`409` si el precio cambió, `422` si hay ítems no disponibles o la selección está vacía, `429` si se llegó al límite) |
| `GET /pedir/{token}/listo/{order_key}` | Pública. 200 con el resumen de la cotización guardada, con el mismo texto que llegó al chat, si el `order_key` es de una cotización de este enlace; 404 con la página de enlace no válido si es ajeno o inventado. Al vencer el enlace, el mismo 404 |

**Selección** (research R4): `s=<producto>[:<variante>]x<cantidad>`, repetible, en el orden de
elección. La dirección canónica solo lleva `s`. Una operación inválida, de un ítem que no es del
negocio o que pasaría de 30 ítems distintos no cambia la selección; la cantidad no pasa de 999.
Los `s` que no son del negocio, o que no se entienden, no se muestran ni cuentan (FR-021).

**Identificadores que usan las pruebas**: la tarjeta de cada producto es `#p-{producto}`, la barra
es `#barra`, su botón principal lleva `data-principal`, y el formulario es `#seleccion`.

**Enlace vencido, inexistente o con un formato inválido**: siempre `404` con la misma página, «Este
enlace ya no sirve. Vuelve al chat y escríbenos para recibir uno nuevo.» No revela si el enlace
existió.

**Canal sin sender**: si `link.channel` no está en `app.state.channel_senders`, todas las rutas responden `503`: «Este canal todavía no está disponible. Vuelve al chat y escríbenos.» Nada se guarda.

**Mensajes** (FR-025, RD-4): cada uno lleva `role="alert"`, un ícono y un texto que dice qué hacer.
Nunca se distinguen solo por el color.

## Después de guardar

1. Commit.
2. `channel_senders[link.channel].send_text(chat_ref, catalog_summary_text(quote))`. Si el envío
   falla, se registra solo el tipo de error y la página muestra el resumen igual.
3. Aviso al dueño por su chat de Telegram, con `owner_notice(..., channel_label=…)`, como hoy.

## Canales (`app/services/channels.py`)

```text
class ChannelSender(Protocol):
    async def send_text(self, chat_ref: str, text: str) -> None
    async def send_with_catalog_button(self, chat_ref: str, text: str, url: str,
                                       *, private: bool) -> None

class TelegramSender:          # envuelve a TelegramBot
    # web_app si private y url empieza por https://; si no, botón url (R2)
```

`app.state.channel_senders: dict[str, ChannelSender]`. **En producción solo tiene `"telegram"`.**
`RecordingSender` vive en `tests/doubles.py` y las pruebas lo inyectan como `"whatsapp"` (SC-005).

`TelegramBot.send_message(chat_id, text, reply_markup: dict | None = None)`: con `reply_markup` es
un parámetro nuevo y opcional; sin él, todo sigue igual.

## Parte B: secciones

### Rutas del dueño (`app/routers/sections.py` y `app/routers/catalog.py`)

Todas exigen la sesión del dueño (RD-2) y el negocio sale de `BusinessIdDep`. Formularios con
Post/Redirect/Get: lo que sale bien responde `303`; lo que no, la misma página con lo escrito y el
mensaje junto al campo, con `role="alert"`, ícono y texto (RD-4). Una sección o un producto de otro
negocio responde `404`, igual que uno inexistente (FR-021). Las rutas con id usan el convertidor
`{section_id:int}`: «orden» nunca se lee como una sección, y `/secciones/abc` responde `404`.

| Método y ruta | Responde |
|---|---|
| `GET /secciones` | Las secciones en su orden; en cada una «Subir», «Bajar», «Renombrar» (con `aria-label` que nombra la sección) y el enlace «Eliminar»; arriba, el formulario para crear |
| `POST /secciones` (`name`) | Crea al final del orden: `303` a `/secciones`. Nombre vacío, de más de 50 caracteres o cuya clave pasa de 50: `422`. Nombre repetido (sin contar mayúsculas ni tildes) o la sección 21: `409`, con su mensaje |
| `POST /secciones/{section_id:int}` (`name`) | Renombra, con las mismas reglas y respuestas |
| `POST /secciones/orden` (`section_id`, `direction`) | `subir` o `bajar` intercambia con la vecina: `303` a `/secciones`. Un `section_id` no numérico o ajeno: `404`; otra dirección: `422` |
| `GET /secciones/{section_id:int}/eliminar` | La confirmación: «N productos quedarán sin sección», «1 producto quedará sin sección» o «Esta sección no tiene productos.», y el botón «Eliminar sección» |
| `POST /secciones/{section_id:int}/eliminar` | Deja sin sección a sus productos y la borra, en una transacción: `303` a `/secciones` |
| `POST /productos/{product_id}/seccion` (`section_id`) | Desde el detalle del producto (selector con «Sin sección» y «Guardar»). Vacío quita la sección. `303` al detalle; un producto o una sección ajena: `404`; un `section_id` no numérico: `422` |

`/productos` enlaza a `/secciones`.

### El catálogo agrupado (`GET /pedir/{token}`)

`catalog_view` arma los grupos (`CatalogView.groups`) a partir de `list_quotable_items`: las
secciones del negocio del enlace en su orden, solo las que tienen algún producto disponible, y
«Otros» al final con lo que no tiene sección. Un producto activo sin presentaciones activas se
cotiza como producto, así que su sección aparece (R10 de la spec 002). Sin ningún producto
disponible con sección, `groups` queda vacío y la página es una sola lista, sin títulos.

- Cada grupo es `<section class="seccion" id="s-{id}">` (`s-otros` para «Otros») con su `<h2>` y
  sus tarjetas `#p-{id}`. `.seccion` lleva `scroll-margin-top`.
- Con dos grupos o más, `<nav class="saltos" aria-label="Secciones del catálogo">` con un enlace
  `#s-…` por grupo, de al menos 44 px de alto. Los saltos son enlaces, no botones, y la fila no
  queda fija: se desplaza con la página.
- **Sección activa (RD-3)**: por cada grupo, la regla
  `main:has(#s-X:target, #s-X :target) a[href="#s-X"]` pinta su salto en guayaba (`#c4183c`;
  `#cf2c4e` en modo oscuro). Marca la sección a la que se saltó y también la que contiene la tarjeta
  `#p-{id}` a la que vuelve la redirección sin HTMX. Sin JavaScript; con HTMX, el primer toque
  pierde la marca porque `hx-push-url` quita el ancla (aceptado en R13).
- La respuesta de HTMX a un toque no cambia: la tarjeta y la barra, sin títulos ni saltos.
