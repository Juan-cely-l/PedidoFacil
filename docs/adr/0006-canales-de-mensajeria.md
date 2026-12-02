# ADR 0006: WhatsApp se suma a Telegram; un canal por negocio

## Estado

Propuesto, 2026-12-02. Registrado en PED-109.

Deja sin efecto la última línea del principio de arquitectura de la constitución, que dice que
«la API oficial de WhatsApp queda fuera del alcance». Esa prohibición venía del
[ADR 0002](0002-alcance-ampliado-mensajeria-e-inventario.md) y era correcta mientras el proyecto
tuvo plazo de curso; deja de serlo ahora.

## Contexto

El objetivo de la versión 2 es que el cliente pueda pedir por el canal que ya usa, y en Colombia
ese canal es WhatsApp, no Telegram. La petición inicial fue reemplazar el bot de Telegram por uno
de WhatsApp.

Hay tres hechos que condicionan la decisión, y ninguno es de implementación.

**La ventana de servicio de 24 horas.** WhatsApp solo permite escribirle libremente a un cliente
durante las 24 horas siguientes a su último mensaje. Fuera de esa ventana, únicamente con
plantillas aprobadas por Meta de antemano. Esto choca con el flujo del producto: el cliente
cotiza por la noche, el dueño confirma por la mañana, y para entonces la ventana puede estar
cerrada. En ese caso el aviso de confirmación **tiene que ser una plantilla**, diseñada y enviada
a aprobación antes de escribir el código que la usa.

**El costo.** Desde el 1 de octubre de 2026 los mensajes de servicio (las respuestas libres dentro
de la ventana) se cobran por mensaje, pero cada número de negocio tiene 1.000 mensajes de servicio
entregados gratis por mes, y los no usados no pasan al mes siguiente. Desde esa misma fecha
también se cobran las plantillas de utilidad enviadas dentro de la ventana, que eran gratuitas
desde el 1 de julio de 2025. Fuera de la ventana el aviso exige una plantilla y se cobra, con la
única excepción de la ventana de entrada gratuita que abre un anuncio de Click to WhatsApp, que
este producto no usa ([documentación de precios de Meta](https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing), consultado el
2026-12-02). En Telegram no cuesta nada.

**La fricción de alta, que es lo decisivo para un producto multi-negocio.** En Telegram un dueño
crea su bot en BotFather en dos minutos. En WhatsApp necesita cuenta de WhatsApp Business, número
verificado y verificación de empresa en Meta: días de trámite, por cada negocio. Para una tienda
de barrio eso no es un detalle, es una barrera de entrada.

El sistema, además, ya está preparado para esto sin saberlo: desde HU-08 el servicio de cotización
no depende de la capa web, y por eso HU-20 pudo añadir el bot sin tocarlo. Un canal nuevo es un
adaptador, no una reescritura.

## Opciones consideradas

| Opción | A favor | En contra |
|---|---|---|
| **Reemplazar Telegram por WhatsApp** | Un solo canal que mantener; es donde están los clientes reales | Se tira un canal que funciona, es gratuito y se da de alta en dos minutos; deja sin salida a los negocios que no pasen la verificación de Meta |
| **Añadir WhatsApp junto a Telegram** | Telegram queda como canal de arranque sin fricción y como respaldo cuando la ventana de 24 h bloquea; aprovecha que el motor de cotización es agnóstico del canal | Dos adaptadores que mantener; dos formatos de mensaje; más superficie de pruebas |
| **Un número de WhatsApp compartido para todos los negocios** | Un solo trámite de verificación, que lo hace el proveedor del software | El cliente tiene que decir a qué tienda le escribe; la conversación deja de ser del negocio; previsiblemente contra la política comercial de Meta |
| **WhatsApp mediante Twilio** | Entorno de pruebas sin trámites; un intermediario que resuelve parte de la integración | Cobra 0,005 USD por mensaje, entrante o saliente, además de lo que cobra Meta, que traslada al cliente ([precios de Twilio](https://www.twilio.com/en-us/whatsapp/pricing), consultado el 2026-12-02). Es un recargo aditivo que, con un número por negocio, se multiplica por cada negocio; la restricción de costo del principio IV de la constitución lo descarta |
| **API Cloud de Meta, directa** | Sin margen de intermediario; número de prueba gratuito para desarrollar | Integración y webhook propios, sin las comodidades de un intermediario; el número de prueba solo admite 5 destinatarios ([primeros pasos de la API Cloud](https://developers.facebook.com/docs/whatsapp/cloud-api/get-started/), consultado el 2026-12-02) |
| **Un número por negocio** | La conversación es del negocio, como debe ser; el alta y la reputación del número son suyas | Cada negocio tiene que pasar la verificación; el enrutamiento del webhook se complica |

## Decisión

**WhatsApp se añade como segundo canal, no sustituye a Telegram. Cada negocio aporta su propio bot
de Telegram y su propio número de WhatsApp.**

Las credenciales de cada canal se guardan por negocio y **cifradas en reposo**: son credenciales
de terceros, no del operador del sistema, y una filtración de la base no puede entregar el control
de los canales de todos los negocios.

**Las plantillas de WhatsApp se diseñan y se envían a aprobación antes de implementar el flujo que
depende de ellas**, no después. Como mínimo hace falta la de confirmación de pedido. El sistema
debe saber, en cada envío, si la ventana de 24 horas está abierta, y elegir mensaje libre o
plantilla en consecuencia.

**El proveedor es la API Cloud de Meta, directamente, y no Twilio.** Twilio cobra 0,005 USD por
mensaje, entrante o saliente, además de lo que cobra Meta, que traslada al cliente: es un recargo
aditivo que, con un número por negocio, se multiplica por cada negocio, y la restricción de costo
del principio IV de la constitución lo descarta. El desarrollo arranca con el número de prueba
de Meta, gratuito y limitado a 5 destinatarios
([primeros pasos de la API Cloud](https://developers.facebook.com/docs/whatsapp/cloud-api/get-started/), consultado el 2026-12-02).

## Consecuencias

**La consecuencia de diseño más importante: confirmar dentro de la ventana.** Si el dueño confirma
dentro de las 24 horas siguientes al último mensaje del cliente, el aviso es un mensaje de
servicio y cae en el nivel gratuito de 1.000 mensajes por mes. Si confirma más tarde, hace falta
una plantilla, y eso se cobra siempre. El flujo DEBE preferir responder dentro de la ventana; el
caso caro es la confirmación tardía.

**Lo que mejora.** El producto llega a donde están los clientes. Telegram queda como camino de
arranque inmediato para un negocio que quiere probar hoy, y como alternativa cuando WhatsApp
bloquea por ventana cerrada.

**Lo que cuesta.** Dos adaptadores de canal con sus pruebas. Un estado nuevo que seguir por
conversación: cuándo escribió por última vez el cliente. Dependencia de un proceso de aprobación
externo que no se controla ni se puede acelerar. Y un costo por mensaje que antes era cero, que
obliga a vigilar el gasto por negocio.

**Lo que hay que empezar ya, aunque no se programe todavía.** La verificación de empresa en Meta
tarda semanas y corre en paralelo al desarrollo. Empezarla el día que se necesite es perder esas
semanas.

**Lo que queda fuera.** Los mensajes de difusión y el catálogo nativo de WhatsApp. El producto
responde a conversaciones, no las inicia salvo para confirmar un pedido que el cliente pidió.
