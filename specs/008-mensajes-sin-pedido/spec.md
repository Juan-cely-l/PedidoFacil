# Especificación: HU-24 Un saludo al bot no se guarda como cotización (PED-117)

**Rama**: `feature/PED-117-mensajes-sin-pedido` · **Creada**: 2026-12-23 · **Estado**: aprobada
por Juan Esteban el 2026-12-23

**Entrada**: Juan Esteban, 2026-12-23: «hay un detalle que noté: cuando le escribí hola, también
tomó eso como cotización».

## Contexto

El bot guarda como cotización todo texto que no sea un comando. Si la IA responde y no encuentra un
pedido, el cliente recibe una guía, pero el borrador vacío queda en la lista del dueño y gasta un
número. Si la IA falla, además le llega un aviso al dueño.

No basta con mirar lo que respondió la IA: la cotización n.º 29 se guardó con la IA caída, y en ese
caso nadie sabe si el mensaje era un pedido. Por eso los saludos se reconocen **antes** de
consultarla.

## Historia única (Prioridad: P1)

Como dueño, quiero que un «hola» no aparezca como cotización, para que mi lista solo tenga pedidos
de verdad.

**Prueba independiente**: enviar «hola» al bot con la IA activa y con la IA caída, y comprobar que
el cliente recibe la bienvenida y la lista de cotizaciones no cambia.

**Escenarios de aceptación**:

| # | Mensaje del cliente | IA | ¿Se guarda? | El cliente recibe | Aviso al dueño |
|---|---|---|---|---|---|
| 1 | Solo un saludo: «hola», «Buenas tardes!!», «hola 👋» | No se consulta | No | La bienvenida | No |
| 2 | Sin productos ni datos de entrega: «¿hasta qué hora atienden?» | Responde bien | No | La guía para pedir | No |
| 3 | Con pedido: «hola, quiero 2 panes» | Responde bien | Sí | Su cotización | Sí |
| 4 | Pide algo que no está en el catálogo | Responde bien | Sí, por revisar | Lo que no se encontró y el catálogo | Sí |
| 5 | Solo datos de entrega: «para el sábado a las 3» | Responde bien | Sí | La guía para pedir | Sí |
| 6 | Cualquiera que no sea solo un saludo, con al menos un producto en el catálogo | Falla o tarda | Sí | «Recibimos tu mensaje; el dueño lo revisará.» | Sí |

Con el catálogo vacío, todo mensaje, también un saludo, recibe «Todavía no hay productos
disponibles.» sin guardar nada ni avisar, como hoy.

## Requisitos

- **FR-001**: Un mensaje es «solo un saludo» cuando, sin mayúsculas, tildes, signos ni emojis,
  queda formado únicamente por frases de una lista corta: hola, holi, buenas, buenos días, buenas
  tardes, buenas noches, buen día, qué tal, cómo estás, cómo están. Con cualquier otra palabra se
  trata como un mensaje normal, igual que un mensaje que queda vacío, como «👋» solo.
- **FR-002**: Un saludo NO DEBE consultar la IA, guardar nada ni avisar al dueño.
- **FR-003**: Un mensaje que no se guarda NO DEBE consumir número de cotización.
- **FR-004**: Con al menos un producto en el catálogo, un mensaje se descarta solo en dos casos: es
  solo un saludo (FR-001), y entonces no se consulta la IA; o no lo es, y la IA respondió bien y no
  encontró productos ni datos de entrega. En cualquier otro caso, incluida una falla de la IA, se
  guarda.
- **FR-005**: La regla vive en el servicio y no en el código de Telegram, para que WhatsApp la
  herede (ADR 0006). Quien llama al servicio DEBE indicar si el mensaje llegó por un canal o lo pegó
  el dueño en la web, y la regla se aplica solo a los de un canal.
- **FR-006**: En la web nada cambia: si el dueño pega un mensaje a mano, siempre se guarda, aunque
  sea «hola». Una prueba lo comprueba.
- **FR-007**: Un mensaje trae «datos de entrega» si la IA encontró fecha, hora, modalidad o
  dirección, aunque el valor no se haya podido interpretar y quede por revisar. Si no trae
  productos (escenario 5), la cotización se guarda sin líneas y DEBE avisarse al dueño con el motivo
  «sin productos, solo datos de entrega»; hoy no se le avisa.
- **FR-008**: El servicio DEBE devolver un resultado explícito con uno de tres casos: cotización
  guardada, solo saludo o mensaje sin pedido. Los dos últimos no son errores y no llevan cotización.
  El canal elige el texto según el caso, sin volver a analizar el mensaje. La forma concreta en el
  código se decide en `plan.md`.

## Criterios de éxito

- **SC-001**: El 100 % de los saludos de la lista, con la IA activa o caída, deja la lista de
  cotizaciones igual.
- **SC-002**: Ningún mensaje con pedido del banco de mensajes de prueba deja de guardarse.

## Fuera de alcance

- Borrar las cotizaciones vacías que ya existen.
- Contestar preguntas generales, como el horario.
- El error de Gemini de la cotización n.º 29, que se revisa aparte.

## Relación con otras especificaciones

Cambia el escenario 9 de la [005](../005-bot-telegram/spec.md): el cliente sigue recibiendo la guía
sin aviso al dueño, pero ya no queda un borrador. La bienvenida recibe el botón «Ver catálogo»
cuando exista PED-118.
