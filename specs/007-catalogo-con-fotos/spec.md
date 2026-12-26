# Especificación: HU-25 Catálogo con fotos para Telegram y WhatsApp (PED-118)

**Rama**: `feature/PED-118-catalogo-con-fotos`

**Creada**: 2026-12-23

**Estado**: Aprobada por Juan Esteban el 2026-12-23

**Entrada**: Juan Esteban, 2026-12-23: «debemos corregir eso de los comandos porque no es muy
intuitivo, para las personas del común. Pienso en que el catálogo muestre imágenes de los
productos por secciones y que pudieran elegir los productos y esto tenga como algún botón para
seleccionar y se genera la cotización o algo así, que sea compatible con Telegram y WhatsApp».

## Contexto

Hoy el cliente tiene que saber que existe `/catalogo`, leer una lista de texto y redactar su
pedido. Si la IA no reconoce algo, queda por revisar; si la IA está caída, no hay cotización
automática.

Con esta historia el bot ofrece un botón **«Ver catálogo»**. El botón abre una página pensada para
el celular, con los productos por secciones, su foto y su precio. El cliente elige con botones,
pide su cotización y recibe el resumen en el mismo chat. Escribir el pedido con sus palabras sigue
funcionando igual.

**Criterio principal** (Juan Esteban, 2026-12-23): «el proceso de hacer el pedido es lo más
importante, debe ser fácil e intuitivo, ya sea desde Telegram o WhatsApp». Ante cualquier duda de
diseño, gana lo que le quite pasos o esfuerzo al cliente.

La página es una sola para los dos canales. El canal solo entrega el botón y recibe el resumen.

## Escenarios de usuario y pruebas *(obligatorio)*

### Historia 1 - El cliente arma su cotización tocando productos (Prioridad: P1)

El cliente escribe al bot, toca «Ver catálogo», elige productos y cantidades, y pide la
cotización sin escribir ningún comando.

**Por qué esta prioridad**: es lo que se pidió. Funciona aunque los productos todavía no tengan
foto ni sección.

**Prueba independiente**: con productos sin foto ni sección, abrir el enlace que entrega el bot,
elegir dos productos, pedir la cotización y comprobar que queda guardada, que el cliente recibe el
resumen y que el dueño recibe el aviso.

**Escenarios de aceptación**:

1. **Dado** un cliente que abre el chat por primera vez, **cuando** el bot lo saluda, **entonces**
   el mensaje trae el botón «Ver catálogo» y no menciona comandos.
2. **Dado** el catálogo abierto, **cuando** el cliente toca «Agregar» en un producto sin
   presentaciones, **entonces** queda con cantidad 1 y aparecen los botones para subirla, bajarla
   o quitarlo.
3. **Dado** un producto con presentaciones, **cuando** el cliente lo ve, **entonces** todas están a
   la vista, cada una con su precio y su propio botón «Agregar»: ese toque elige la presentación y
   la agrega a la vez. El producto en sí no tiene botón.
4. **Dado** productos elegidos, **cuando** cambia una cantidad, **entonces** ve siempre a la vista
   cuántos productos lleva y el total.
5. **Dado** productos elegidos, **cuando** toca «Ver pedido», **entonces** ve el resumen, donde
   puede indicar la entrega (domicilio o recoger, fecha y dirección), todo opcional, y el botón
   «Pedir cotización».
6. **Dado** el resumen, **cuando** toca «Pedir cotización», **entonces** la cotización se guarda sin
   otra confirmación, y todas sus líneas quedan
   listas, con los precios vigentes del catálogo, sin líneas por revisar y sin usar la IA.
7. **Dado** la cotización guardada, **entonces** la página muestra el resumen, el cliente recibe
   ese mismo resumen en su chat y el dueño recibe el aviso de siempre.
8. **Dado** una cotización que llegó por el catálogo, **cuando** el dueño la abre en la web,
   **entonces** ve que viene del catálogo y no aparece el aviso de que la IA falló.
9. **Dado** productos elegidos, **cuando** el cliente vuelve del resumen al catálogo o recarga la
   página, **entonces** conserva su selección.
10. **Dado** que no se eligió nada, **entonces** «Ver pedido» no está disponible.

---

### Historia 2 - El dueño les pone foto a sus productos (Prioridad: P2)

Desde la web, el dueño sube, cambia o quita la foto de un producto.

**Por qué esta prioridad**: la foto es lo que hace el catálogo fácil de entender, pero la
historia 1 ya sirve sin ella.

**Prueba independiente**: subir una foto a un producto existente y comprobar que el cliente la ve;
quitarla y comprobar que aparece la imagen genérica.

**Escenarios de aceptación**:

1. **Dado** un producto que ya existe, **cuando** el dueño le sube una foto desde su celular,
   **entonces** la ve en el detalle del producto y el cliente la ve en el catálogo.
2. **Dado** un producto con foto, **cuando** sube otra, **entonces** la nueva reemplaza a la
   anterior también para quien ya había visto la vieja.
3. **Dado** un archivo que no es una imagen admitida o pesa demasiado, **cuando** intenta subirlo,
   **entonces** ve un mensaje claro y la foto anterior se conserva.
4. **Dado** un producto sin foto, **cuando** el cliente lo ve, **entonces** aparece una imagen
   genérica y se puede pedir igual.
5. **Dado** una foto tomada con el celular, **cuando** se guarda, **entonces** no conserva los
   datos ocultos del archivo, como el lugar donde se tomó.
6. **Dado** un nuevo despliegue de la aplicación, **entonces** las fotos siguen ahí.

---

### Historia 3 - El dueño organiza el catálogo en secciones (Prioridad: P2)

El dueño crea secciones con sus palabras («Tortas», «Panes»), las ordena y pone cada producto en
una.

**Por qué esta prioridad**: con pocos productos el catálogo se entiende sin secciones; con muchos,
no.

**Prueba independiente**: crear dos secciones, asignar productos y comprobar que el cliente las ve
en el orden elegido.

**Escenarios de aceptación**:

1. **Dado** varias secciones, **cuando** el cliente abre el catálogo, **entonces** ve los productos
   agrupados en el orden que eligió el dueño y puede saltar a una sección con un toque.
2. **Dado** productos sin sección, **entonces** aparecen al final, en «Otros».
3. **Dado** que ningún producto tiene sección, **entonces** se ve una sola lista, sin el título
   «Otros».
4. **Dado** una sección sin productos disponibles, **entonces** el cliente no la ve.
5. **Dado** una sección con productos, **cuando** el dueño la elimina, **entonces** los productos se
   conservan y quedan sin sección.
6. **Dado** una sección «Tortas», **cuando** el dueño intenta crear otra igual (sin contar
   mayúsculas ni tildes), **entonces** se rechaza con un mensaje claro.

---

### Historia 4 - Lo mismo desde WhatsApp (Prioridad: P3, depende del canal de WhatsApp)

El cliente de WhatsApp recibe el mismo botón, ve la misma página y recibe el resumen en WhatsApp.

**Por qué esta prioridad**: el canal de WhatsApp todavía no existe (ADR 0006) y es otra historia.
Aquí se garantiza que, cuando exista, el catálogo no haya que rehacerlo.

**Prueba independiente**: con un canal de prueba distinto de Telegram, completar la historia 1 sin
cambiar la página ni la lógica de la cotización.

**Escenarios de aceptación**:

1. **Dado** un enlace emitido para otro canal, **cuando** el cliente pide su cotización,
   **entonces** el resumen se envía por ese canal y no por Telegram.
2. **Dado** el canal de WhatsApp construido, **cuando** un cliente escribe, **entonces** recibe el
   botón «Ver catálogo» y completa la historia 1.

---

### Casos límite

- **Cambió un precio mientras elegía**: si el total que vio no coincide con el vigente, no se
  guarda nada todavía; la página muestra el total nuevo y pide confirmar otra vez.
- **Un producto dejó de estar disponible**: se le dice cuál, se quita de la selección y el resto se
  conserva.
- **Doble toque en «Pedir cotización» o recarga de la página**: queda una sola cotización.
- **Enlace vencido o inventado**: la página explica que debe volver al chat y escribir para recibir
  uno nuevo. No revela si el enlace existió.
- **El cliente reenvía su enlace**: quien lo abra ve solo el catálogo, nunca datos del cliente ni
  sus cotizaciones. Si pide, el resumen llega al chat del cliente original. **Riesgo aceptado**:
  esa persona podría crear pedidos falsos a nombre del cliente. Lo limitan el máximo de 5
  cotizaciones por enlace (FR-012), el vencimiento a las 23 horas (FR-004), que el cliente ve cada
  resumen en su chat y que nada se prepara sin la confirmación del dueño. No se pide confirmar en el
  chat porque sumaría un paso a todos los pedidos.
- **Falla el envío al chat**: la cotización queda guardada, el cliente ve el resumen en la página y
  el dueño recibe su aviso igual.
- **Catálogo vacío**: el bot dice que todavía no hay productos y no envía el botón (excepción de
  FR-001).
- **Aplicación dormida**: en el plan gratuito, Render apaga el servicio tras 15 minutos sin tráfico
  y tarda cerca de un minuto en volver ([Render](https://render.com/docs/free), consultado el
  2026-12-23). Quien abra el enlace mucho después verá esa espera. Se acepta por ahora.

## Requisitos *(obligatorio)*

### Requisitos funcionales

**Entrada desde el chat**

- **FR-001**: La bienvenida, la guía y la respuesta a un pedido que no se reconoció DEBEN traer el
  botón «Ver catálogo». Ningún texto al cliente DEBE exigirle conocer un comando. `/catalogo` sigue
  respondiendo, ahora con el botón, para quien ya lo usa. Única excepción: si el catálogo está
  vacío, ningún mensaje lleva el botón.
- **FR-002**: El cliente DEBE poder pedir sin iniciar sesión, registrarse ni escribir sus datos de
  contacto.
- **FR-003**: Cada enlace DEBE identificar el negocio, el canal y el chat del que salió, sin
  exponerlos en la dirección, y NO DEBE poder adivinarse.
- **FR-004**: Un enlace DEBE vencer a las 23 horas. Motivo: WhatsApp solo admite mensajes libres
  durante las 24 horas siguientes al último mensaje del cliente
  ([Meta](https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing),
  consultado el 2026-12-23); así el resumen siempre cabe en esa ventana.
- **FR-005**: El dato que permite responder al chat DEBE borrarse cuando venza el enlace y NO DEBE
  aparecer en los registros (principio VI).

**Facilidad del pedido** (criterio principal)

- **FR-022**: Pedir dos productos distintos DEBE tomar como máximo 5 toques desde el chat, sin
  escribir nada: «Ver catálogo», dos veces «Agregar», «Ver pedido» y «Pedir cotización». Vale
  igual para productos con presentaciones (historia 1, escenario 3). No cuenta el toque adicional
  de aceptar un total que cambió. Una prueba automática cuenta los toques.
- **FR-023**: El recorrido DEBE tener solo dos pantallas: catálogo y resumen. Cada una tiene un
  único botón principal, siempre visible abajo, que dice con palabras lo que hace.
- **FR-024**: Ningún dato del cliente es obligatorio para pedir. La dirección y el día solo se
  preguntan si elige cómo recibirlo.
- **FR-025**: Cada mensaje de error DEBE decir qué hacer a continuación, sin términos técnicos.

**Catálogo y selección**

- **FR-006**: El catálogo DEBE mostrar solo lo que hoy se puede cotizar, con el precio de la misma
  fuente que usan la web y el bot.
- **FR-007**: La página DEBE poder usarse completa a 360 px de ancho, con botones cómodos para el
  dedo, y con lector de pantalla: cada foto lleva el nombre del producto como texto alternativo.
- **FR-008**: La cantidad por ítem DEBE estar entre 1 y 999, y una cotización admite hasta 30 ítems
  distintos, los límites actuales.

**Cotización**

- **FR-009**: Los precios y el total guardados DEBEN calcularse en el servidor con el catálogo
  vigente. El total que vio el cliente solo sirve para detectar un cambio, nunca para cobrar.
- **FR-010**: Pedir desde el catálogo NO DEBE consultar la IA (principio V), y por eso DEBE
  funcionar cuando la IA está caída.
- **FR-011**: Un mismo «Pedir cotización» DEBE producir como máximo una cotización.
- **FR-012**: Un enlace DEBE admitir como máximo 5 cotizaciones, para que un enlace filtrado no
  llene la lista del dueño.
- **FR-013**: La cotización DEBE registrar si llegó por mensaje o por catálogo, y el dueño DEBE
  verlo.
- **FR-014**: El pedido por texto libre DEBE seguir funcionando igual.

**Fotos y secciones**

- **FR-015**: El dueño DEBE poder subir, cambiar y quitar la foto de un producto ya creado, y
  asignarle sección, sin depender de la edición de productos (PED-97).
- **FR-016**: Cada producto tiene como máximo una foto; las presentaciones usan la de su producto.
- **FR-017**: Se admiten archivos JPEG, PNG y WebP de hasta 10 MB. El sistema DEBE reducirlos a un
  máximo de 150 KB y quitarles los datos ocultos.
- **FR-018**: Las fotos DEBEN conservarse entre despliegues. Dónde se guardan lo decide el
  [ADR 0008](../../docs/adr/0008-almacenamiento-de-fotos.md).
- **FR-019**: Las secciones son de cada negocio: nombre obligatorio de hasta 50 caracteres, único
  dentro del negocio, y un orden que elige el dueño. Un producto tiene como máximo una sección. Un
  negocio tiene como máximo 20 secciones; al llegar al límite, crear otra se rechaza con un mensaje
  que dice qué hacer (cambio aprobado por Juan Esteban el 2026-12-25: más saltos no caben con
  comodidad en la fila de 360 px, y sin límite un formulario admite crear miles).

**Canales y negocios**

- **FR-020**: La página y la lógica de la cotización NO DEBEN depender del canal; cada canal solo
  envía el botón y el resumen (ADR 0006).
- **FR-021**: Fotos, secciones y enlaces DEBEN pertenecer a un negocio (principio VIII). Un enlace
  de un negocio nunca muestra ni cotiza productos de otro.

### Restricciones de diseño

- **RD-1**: La página usa lo que ya usa la web (Jinja2, HTMX y Pico.css), sin frameworks de
  frontend (principio IV).
- **RD-2**: Las únicas operaciones públicas nuevas son ver el catálogo, pedir la cotización y **ver**
  una foto. Subir, cambiar o quitar fotos y administrar secciones exige la sesión del dueño. Como la
  protección actual decide por ruta y no por método, la gestión de fotos va en rutas distintas de la
  que las muestra, y una prueba comprueba que sin sesión se rechaza.
- **RD-3**: El color de acción es guayaba, `#c4183c` (`#cf2c4e` en modo oscuro), elegido por Juan
  Esteban el 2026-12-23. Se usa solo en lo que se toca y en la sección activa; el resto queda
  neutro para que resalten las fotos. El texto blanco encima tiene un contraste de 5,9 (5,1 en modo
  oscuro); el mínimo es 4,5 ([WCAG 2.1](https://www.w3.org/TR/WCAG21/#contrast-minimum), consultado
  el 2026-12-23).
- **RD-4**: Como el color de acción es rojo, un error nunca se distingue solo por el color: lleva un
  ícono y un texto que dice qué pasó (FR-025).

### Decisión de diseño: una página web para los dos canales

| Opción | Telegram | WhatsApp | Por qué sí o por qué no |
|---|---|---|---|
| **Una página propia, abierta con un botón** (elegida) | Se abre dentro de Telegram como [Mini App](https://core.telegram.org/bots/webapps) (consultado el 2026-12-23) | Se abre con un [botón de enlace](https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/interactive-cta-url-messages/) (consultado el 2026-12-23) | Un solo catálogo, una sola fuente de precios |
| Mini App que dependa de funciones de Telegram | Sí | No | Habría que hacer otra para WhatsApp |
| Catálogo nativo de WhatsApp | No | Sí, con carrito | Exige [subir el inventario a Meta](https://developers.facebook.com/documentation/business-messaging/whatsapp/catalogs/catalog-messages) (consultado el 2026-12-23): dos catálogos y dos precios que mantener. El ADR 0006 ya lo dejó fuera |
| Fotos y botones dentro del chat | Sí | Con otros mensajes | Un mensaje por producto llena el chat, y cada canal necesita su propia versión |

El texto del botón de enlace de WhatsApp admite 20 caracteres,
según la misma página de Meta; «Ver catálogo» cabe.

Para que la página sea la misma, el chat se reconoce por el enlace (FR-003) y no por los datos que
Telegram le pasa a una Mini App, porque WhatsApp no los da.

### Entidades clave

- **Sección**: grupo de productos con nombre y orden, de un negocio.
- **Foto de producto**: imagen ya reducida de un producto; como máximo una.
- **Enlace de catálogo**: permiso temporal para pedir en nombre de un chat. Conoce el negocio, el
  canal, el chat, cuándo vence y cuántas cotizaciones lleva.
- **Cotización**: la de hoy, más su origen (mensaje o catálogo).

## Criterios de éxito *(obligatorio)*

- **SC-001**: Al menos 4 de 5 personas que nunca usaron el bot completan una cotización de dos
  productos sin ayuda y en menos de 2 minutos.
- **SC-002**: El 100 % de las cotizaciones hechas desde el catálogo queda sin líneas por revisar.
- **SC-003**: Con la IA desactivada, la historia 1 se completa de principio a fin.
- **SC-004**: En el 100 % de las pruebas, el total que recibe el cliente es igual al que ve el
  dueño.
- **SC-007**: Ninguna de las 5 personas de SC-001 pregunta qué debe tocar, ni en el chat de Telegram
  ni en el de WhatsApp cuando exista.
- **SC-005**: La historia 1 se completa con un canal de prueba distinto de Telegram sin cambiar la
  página ni la lógica de la cotización.
- **SC-006**: Con la aplicación despierta y 30 productos con foto, la primera pantalla del catálogo
  se ve en menos de 3 segundos en una conexión 4G.

## Fuera de alcance

- El canal de WhatsApp en sí: webhook, credenciales y número por negocio (ADR 0006).
- Aceptar la cotización y convertirla en pedido (PED-91), y los pagos.
- Buscador, descuentos, existencias y varias fotos por producto.
- Editar nombre, precio o descripción de un producto (PED-97).

## Dependencias y supuestos

- **PED-117** (saludos) es independiente y conviene hacerla antes: es pequeña y su bienvenida es
  donde irá el botón.
- **PED-114** (aislamiento en la base): el enlace del catálogo es una entrada más que sabe de qué
  negocio es la petición. DA-1 de la especificación 006 debe contarla. Si PED-114 va primero, las
  tablas nuevas nacen con sus políticas; si va después, debe incluirlas.
- Hasta que exista WhatsApp, la historia 4 se verifica con un canal de prueba.
- Los precios ya son públicos para quien escriba al bot; la página no cambia eso.
