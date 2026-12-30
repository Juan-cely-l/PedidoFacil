# Especificación: HU-16 Avisar al cliente cuando el dueño confirma el pedido (PED-90)

**Rama**: `feature/PED-90-aviso-al-confirmar`

**Creada**: 2026-12-30

**Estado**: Borrador, pendiente de revisión de Juan Esteban. D1 decidida por él el 2026-12-30.

## Por qué

Hoy el cliente pide por el bot y el dueño recibe el aviso y revisa la cotización en la web. Para
cerrar el trato, el dueño tiene que escribirle al cliente a mano. El autor pidió el 2026-12-25
que el aviso al cliente sea **automático** al confirmar. Esto cierra el recorrido del pedido, que es
la prioridad del proyecto: el cliente pide, el dueño confirma y el cliente se entera sin que nadie
copie nada.

El texto actual de PED-90 (botones con enlaces `wa.me` y `t.me/share` para enviar a mano) queda
reemplazado por esta historia.

## Hechos de los canales (con fuente)

- Telegram: «Bots can't start conversations with users. A user must either add them to a group or
  send them a message first.» Además, «by default, bots are able to message their users at no
  cost». Fuentes: https://core.telegram.org/bots y https://core.telegram.org/bots/faq (consultado
  el 2026-12-30). En este proyecto el cliente siempre le escribió antes al bot, así que el bot puede
  avisarle después, sin costo y sin límite de tiempo.
- WhatsApp (todavía no construido, ADR 0006): solo se pueden enviar mensajes libres dentro de la
  «customer service window» de 24 horas desde el último mensaje del cliente. Después hay que usar
  una plantilla aprobada, que se cobra por mensaje. Desde el 2026-10-01, cada número tiene 1.000
  mensajes de servicio gratis al mes. Fuente:
  https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing (consultado el
  2026-12-30).

## Historia 1: el dueño confirma y el cliente recibe el aviso (P1)

Como dueño, quiero confirmar una cotización con un botón y que el cliente reciba el resumen en
su chat, para no escribirle a mano.

**Escenarios de aceptación**

1. **Dado** una cotización que llegó por el bot, sin líneas «Por revisar» y sin datos de entrega
   «Por confirmar», **cuando** el dueño toca «Confirmar pedido», **entonces** la cotización pasa a
   «Confirmada» y el cliente recibe en su chat el resumen: productos, cantidades, precios,
   total, modalidad de entrega, día y hora.
2. **Dado** una cotización con líneas «Por revisar» o datos «Por confirmar», **cuando** el dueño la
   abre, **entonces** «Confirmar pedido» no está disponible y la página dice qué falta.
3. **Dado** que el envío falla (el cliente bloqueó el bot o Telegram no responde), **cuando** el
   dueño confirma, **entonces** la cotización queda «Confirmada», la página avisa que el cliente
   no recibió el mensaje y muestra su usuario (`@…`), si lo tiene, para escribirle a mano.
4. **Dado** una cotización creada por el dueño en la web (sin chat del cliente), **cuando** la
   confirma, **entonces** pasa a «Confirmada» y la página dice que no hay a quién avisar.
5. **Dado** una cotización «Confirmada», **cuando** el dueño la abre, **entonces** ya no puede
   editar líneas ni entrega, y ve cuándo se confirmó y si el aviso llegó.
6. **Dado** que el dueño toca «Confirmar pedido» dos veces (doble toque o recarga), **entonces** el
   cliente recibe un solo aviso.

## Requisitos funcionales

- **FR-001**: La cotización DEBE tener el estado `confirmada`, además de `borrador`, con la fecha y
  hora de confirmación.
- **FR-002**: Confirmar DEBE exigir que no queden líneas «Por revisar» ni marcas «Por confirmar» en
  la entrega.
- **FR-003**: El aviso DEBE construirse solo con datos guardados (precios del catálogo ya copiados
  en las líneas). La IA no interviene ni calcula nada (constitución).
- **FR-004**: El aviso DEBE salir por el mismo canal y al mismo chat del que llegó el pedido, a
  través de la interfaz de canales existente (`ChannelSender`), para que WhatsApp la reutilice.
- **FR-005**: Confirmar DEBE ser idempotente: un segundo intento sobre una cotización confirmada no
  envía otro aviso.
- **FR-006**: El resultado del envío (enviado o fallido, con el tipo de error) DEBE quedar guardado
  y registrado, sin el texto del mensaje ni el chat del cliente en los registros.
- **FR-007**: Una cotización confirmada NO DEBE poder editarse.
- **FR-008**: El texto del aviso DEBE estar en español, sin comandos, y terminar con cómo
  responder (por ejemplo: «Si algo no está bien, respóndenos por aquí»).

## Decisiones que necesita el autor

**D1. Dónde guardar el chat del cliente. DECIDIDO por el autor el 2026-12-30: se guarda en la
cotización y se borra al confirmar, o a los 30 días si nunca se confirma.** Hoy el chat (`chat_ref`) solo vive en el enlace del
catálogo, que se borra a las 23 horas (FR-004 de la spec 007), y la cotización no lo guarda. Para
avisar más tarde hay que guardarlo en la cotización. Propuesta: guardar `channel` y `chat_ref` en la
cotización y borrarlos al confirmar, o a los 30 días si nunca se confirma. Así el dato vive solo lo
necesario. Alternativa: no guardarlo y avisar solo si el enlace sigue vigente, aunque eso falla en
cuanto el dueño tarda un día.

**D2. Pedidos que llegan por texto libre.** Las cotizaciones con `origin=mensaje` también saben de
qué chat llegaron cuando se crean. Propuesta: guardarles el chat igual que en D1.

**D3. ¿Cancelar o rechazar?** Fuera de alcance por ahora. Propuesta: una historia aparte si hace
falta («No podemos hacer tu pedido»).

**D4. WhatsApp.** Fuera de alcance: el canal no existe. Cuando exista, un aviso después de 24 horas
necesitará una plantilla «utility» aprobada y pagada (ver la fuente arriba). Esto va al ADR 0006 y
a la historia del canal.

## Criterios de éxito

- **SC-001**: Desde la cotización lista, el dueño confirma con 1 toque y el cliente recibe el aviso en
  menos de 5 segundos (Telegram respondiendo).
- **SC-002**: Ningún cliente recibe dos avisos por la misma confirmación.
- **SC-003**: En las pruebas no hay llamadas reales a Telegram (`httpx2.MockTransport`).

## Fuera de alcance

Estados de pedido posteriores (en preparación, entregado), cancelar, WhatsApp, pagos e inventario
(ADR 0004).
