# Especificación: HU-16 Avisar al cliente cuando el dueño confirma el pedido (PED-90)

**Rama**: `feature/PED-90-aviso-al-confirmar`

**Creada**: 2026-12-30

**Estado**: Aprobada por Juan Esteban el 2026-12-30. D1 la decidió él, y D2, D5 y D6 quedaron aprobadas como estaban propuestas.
Enmendada el 2026-12-30 por decisión del autor durante el plan (research R9): FR-002 exige al
menos una línea lista, y la limpieza de FR-009 y D6 ya no corre al arrancar.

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
   «Confirmada» y el cliente recibe en su chat el resumen: productos, cantidades, precios y
   total, y la modalidad de entrega, el día y la hora solo si quedaron indicados (la entrega es
   opcional, como en la spec 007). Lo que falta no se muestra: no aparece «Sin fecha».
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
  la entrega, y que la cotización tenga al menos una línea lista (enmienda del 2026-12-30: sin
  ella, el cliente recibiría un aviso con total $ 0).
- **FR-003**: El aviso DEBE construirse solo con datos guardados (precios del catálogo ya copiados
  en las líneas). La IA no interviene ni calcula nada (constitución).
- **FR-004**: Toda cotización que llega por un canal, sea desde el catálogo (`origin=catalogo`) o
  por texto libre (`origin=mensaje`), DEBE guardar al crearse el canal, el chat (`chat_ref`) y el
  usuario del cliente (`customer_username`, si lo tiene). El aviso DEBE salir por ese canal y a ese
  chat, a través de la interfaz de canales existente (`ChannelSender`), para que WhatsApp la
  reutilice. Una cotización creada en la web no tiene esos datos (escenario 4).
- **FR-005**: Confirmar DEBE ser idempotente y enviar el aviso **como máximo una vez**. Lo que
  sigue sobre el aviso solo aplica si la cotización tiene a quién avisar (canal y chat guardados);
  si no los tiene (escenario 4), se confirma igual con la misma actualización condicional, no se
  crea ningún aviso y su estado queda `sin_destinatario`:
  - el paso de `borrador` a `confirmada` es una sola actualización condicional
    (`UPDATE … WHERE status = 'borrador'`), y solo la petición que la gana envía el aviso; la otra
    ve la cotización ya confirmada y no envía nada;
  - en esa misma transacción el aviso queda `pendiente`; después de enviarlo pasa a `enviado` o
    `fallido`;
  - no hay reintentos automáticos. Si el proceso cae entre el envío y el registro, el aviso queda
    `pendiente` y la página lo muestra como «No sabemos si le llegó», con el usuario del cliente
    para escribirle a mano. Se prefiere perder un aviso, que el dueño ve, a enviar uno duplicado.
- **FR-006**: El estado del aviso (`sin_destinatario`, `pendiente`, `enviado` o `fallido`, con el
  tipo de error cuando falla) DEBE quedar guardado y registrado, sin el texto del mensaje ni el
  chat del cliente en los registros. `sin_destinatario` no es un fallo: la página dice que no hay
  a quién avisar (escenario 4).
- **FR-007**: Una cotización confirmada NO DEBE poder editarse.
- **FR-008**: El texto del aviso DEBE estar en español, sin comandos, y terminar con cómo
  responder (por ejemplo: «Si algo no está bien, respóndenos por aquí»).
- **FR-009**: El chat del cliente (`chat_ref`) DEBE borrarse de la cotización en cuanto se guarda
  el resultado del envío, o si nunca se confirma, a los 30 días de creada. El canal y el usuario
  (`customer_username`) se conservan hasta los 30 días, para mostrar a quién escribir si el aviso
  falló (D5). La limpieza de los 30 días corre en momentos que ya existen, como la de los enlaces
  vencidos: al crear una cotización y al emitir un enlace del catálogo (D6). No corre al arrancar
  la app (enmienda del 2026-12-30): la spec 001 (SC-008) exige que el arranque no toque la base,
  para que Neon pueda suspenderse. Se
  prueba congelando el reloj con `time-machine`.

## Decisiones del autor

**D1. Dónde guardar el chat del cliente. DECIDIDO por el autor el 2026-12-30: se guarda en la
cotización y se borra al confirmar, o a los 30 días si nunca se confirma.** Hoy el chat (`chat_ref`) solo vive en el enlace del
catálogo, que se borra a las 23 horas (FR-004 de la spec 007), y la cotización no lo guarda. Para
avisar más tarde hay que guardarlo en la cotización. Propuesta: guardar `channel` y `chat_ref` en la
cotización y borrarlos al confirmar, o a los 30 días si nunca se confirma. Así el dato vive solo lo
necesario. Alternativa: no guardarlo y avisar solo si el enlace sigue vigente, aunque eso falla en
cuanto el dueño tarda un día.

Cómo se aplica (FR-009 y D5): «al confirmar» quiere decir en cuanto se guarda el resultado del
envío, que ocurre justo después de confirmar, porque el chat hace falta para enviar. Como el autor
aceptó D5, el usuario del cliente se conserva hasta los 30 días; el chat no.

**D2. Pedidos que llegan por texto libre. APROBADA por el autor el 2026-12-30.** Las cotizaciones con `origin=mensaje` también saben de
qué chat llegaron cuando se crean. Propuesta, ya escrita en FR-004: guardarles el chat igual que en
D1, para que el aviso funcione con los dos orígenes.

**D3. ¿Cancelar o rechazar? Fuera de alcance (aprobado el 2026-12-30).** Fuera de alcance por ahora. Propuesta: una historia aparte si hace
falta («No podemos hacer tu pedido»).

**D4. WhatsApp. Fuera de alcance (aprobado el 2026-12-30).** Fuera de alcance: el canal no existe. Cuando exista, un aviso después de 24 horas
necesitará una plantilla «utility» aprobada y pagada (ver la fuente arriba). Esto va al ADR 0006 y
a la historia del canal.

**D5. Hasta cuándo se conserva el usuario del cliente. APROBADA la propuesta el 2026-12-30.** Para que la página muestre el `@usuario`
cuando el aviso falla (escenario 3) o queda `pendiente`, ese dato no puede borrarse al confirmar.
Propuesta: borrar el chat (`chat_ref`) en cuanto se conoce el resultado del envío, y conservar solo
el usuario durante los mismos 30 días. Alternativa: borrarlo todo al confirmar y no mostrar el
usuario.

**D6. Si no hay actividad, la limpieza espera. APROBADA la propuesta el 2026-12-30.** La app no tiene tareas programadas (Render, plan
gratuito). Con la limpieza de FR-009, si nadie usa la app, los datos de más de 30 días se borran en
la siguiente actividad, no justo el día 30. Propuesta: aceptarlo, porque mientras nadie usa la app
tampoco nadie lee esos datos. Alternativa: un job programado de GitHub Actions que llame a un
endpoint de limpieza protegido.

Enmienda del 2026-12-30 (decisión del autor durante el plan): «la siguiente actividad» es crear
una cotización o emitir un enlace, no arrancar la app. Un arranque no es uso real: Render reinicia
el servicio cuando quiere, y la spec 001 (SC-008) y la prueba
`test_sin_la_variable_el_arranque_no_toca_la_base_ni_registra_nada` exigen que el arranque no
toque la base.

## Criterios de éxito

- **SC-001**: Desde la cotización lista, el dueño confirma con 1 toque y el cliente recibe el aviso en
  menos de 5 segundos (Telegram respondiendo).
- **SC-002**: Ningún cliente recibe dos avisos por la misma confirmación.
- **SC-003**: En las pruebas no hay llamadas reales a Telegram (`httpx2.MockTransport`).

## Fuera de alcance

Estados de pedido posteriores (en preparación, entregado), cancelar, WhatsApp, pagos e inventario
(ADR 0004).
