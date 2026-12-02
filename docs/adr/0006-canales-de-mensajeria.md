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
plantillas aprobadas por Meta de antemano. Esto choca de frente con el flujo del producto: el
cliente cotiza por la noche, el dueño confirma por la mañana, y para entonces la ventana está
cerrada. El aviso de confirmación **tiene que ser una plantilla**, diseñada y enviada a aprobación
antes de escribir el código que la usa.

**El costo.** Desde el 1 de octubre de 2026 se cobran por mensaje tanto las respuestas libres
dentro de la ventana como las plantillas de utilidad enviadas dentro de ella, que eran gratuitas
desde el 1 de julio de 2025
([documentación de precios de Meta](https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing/non-template-messages)).
Cada mensaje cuesta. En Telegram no cuesta nada.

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

Sobre el proveedor: se arranca con el entorno de pruebas de Twilio, que permite probar hoy sin
trámites. La elección definitiva entre Twilio y la API de Cloud de Meta —que es directa y sin
margen de intermediario— se registrará en su propio ADR cuando haya datos de uso reales.

## Consecuencias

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
