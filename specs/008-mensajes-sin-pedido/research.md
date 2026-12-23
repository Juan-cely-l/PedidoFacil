# Investigación: PED-117 · HU-24 Un saludo al bot no se guarda como cotización

Decisiones de diseño del [plan](plan.md). Cada una dice qué se eligió, por qué y qué se descartó.
No hay dependencias nuevas ni servicios externos: ninguna decisión se apoya en documentación de
terceros.

## R1. Forma del resultado de tres casos (FR-008)

**Decisión**: una unión de tres clases inmutables en `app/services/quotes.py`:

- `QuoteSaved(quote: Quote)`: la cotización guardada.
- `GreetingOnly()`: solo un saludo; no se consultó la IA.
- `NoOrder()`: la IA respondió bien y no encontró productos ni datos de entrega.

El alias `ChannelResult = QuoteSaved | GreetingOnly | NoOrder` es lo que devuelve el servicio del
canal. El adaptador de Telegram decide el texto con `match` y termina en `assert_never`, así que
mypy avisa si mañana aparece un cuarto caso sin texto.

**Por qué**: cada caso lleva exactamente lo que tiene. Solo `QuoteSaved` tiene cotización, y el
tipo impide preguntar por `quote` en un saludo. Los dos casos sin cotización no son errores
(FR-008), así que no deben ir por el camino de las excepciones.

**Alternativas descartadas**:

- **Excepciones `GreetingError` y `NoOrderError`**, como `NothingToQuoteError`. La especificación
  dice que no son errores. Además, un `except` olvidado en WhatsApp dejaría escapar la excepción
  en la tarea de fondo, y el cliente se quedaría sin respuesta.
- **Un enum con `quote: Quote | None`**. Permite estados imposibles, como un saludo con
  cotización o una cotización guardada sin ella, y obliga a comprobar `None` en cada uso.
- **`Quote | None` con un motivo aparte**. Mezcla dos valores que deben ir juntos y no distingue
  el saludo del mensaje sin pedido, que reciben textos distintos.

## R2. Cómo indica quien llama si el mensaje viene de un canal o de la web (FR-005, FR-006)

**Decisión**: dos puntos de entrada que comparten el mismo núcleo:

- `quote_message(...) -> Quote`: la web. Firma y comportamiento sin cambios; siempre guarda,
  aunque el mensaje sea «hola» (FR-006).
- `quote_channel_message(...) -> ChannelResult`: los canales (Telegram hoy, WhatsApp después).
  Aplica la regla de descarte (FR-001 a FR-004).

Quien llama indica el origen al elegir la función. Las dos viven en el servicio y comparten la
validación, la lectura del catálogo, la consulta a la IA y el armado de la cotización (FR-005).
El código de Telegram solo elige el texto.

**Por qué**: la web nunca recibe un saludo ni un mensaje sin pedido, y con una sola función que
devolviera `ChannelResult` tendría que manejar dos casos imposibles. Con dos funciones, mypy
garantiza que la web recibe siempre un `Quote`. `quote_message` no cambia, así que la web, la
fixture `tests/conftest.py` y las pruebas actuales del servicio tampoco cambian.

**Alternativas descartadas**:

- **Un parámetro `origin: MessageOrigin` en `quote_message` que devuelve `ChannelResult`**. La
  web tendría que comprobar casos que no ocurren, y cada prueba existente tendría que pasar el
  origen.
- **El mismo parámetro con `@overload` y `Literal`** para afinar el tipo devuelto. Obtiene los
  mismos tipos que las dos funciones, pero con más código y una firma más difícil de leer.
- **Un booleano `apply_channel_rules` con valor por defecto**. El adaptador de WhatsApp podría
  olvidarlo y guardar saludos sin que nada lo avise. La especificación exige que quien llama lo
  indique.
- **La regla en `app/routers/telegram.py`**. Lo prohíben el FR-005 y el principio IV
  (ADR 0006).

## R3. Reconocimiento de saludos (FR-001)

**Decisión**: una función pura, `is_greeting(text: str) -> bool`, en un módulo nuevo,
`app/services/greetings.py`. Hace tres pasos:

1. `normalize_key(text)` (de `app/models/catalog.py`) quita mayúsculas, tildes y espacios
   sobrantes.
2. Todo carácter que no sea letra ni dígito se cambia por un espacio: signos («¿», «!», «,», «.»)
   y emojis. El guion bajo también, porque `\w` lo cuenta como letra. Después se vuelven a
   colapsar los espacios: «¡¡Hola!!» deja espacios en los extremos y «hola,buenas» deja uno
   entre las dos palabras.
3. El resultado debe coincidir **entero** con la expresión `F( F)*`, donde `F` es una de las
   frases de la lista ya normalizadas: hola, holi, buenas, buenos dias, buenas tardes, buenas
   noches, buen dia, que tal, como estas, como estan. Un texto que queda vacío, como «👋» solo,
   no es un saludo.

Casos que se revisaron:

- **«buenas» y «buenas tardes»**: con `fullmatch`, el motor de expresiones regulares prueba
  todas las alternativas, así que «buenas tardes» coincide como una frase de dos palabras.
  «tardes» sola no está en la lista, de modo que «tardes» no es un saludo y «buenas tardes
  quiero pan» tampoco. De todos modos, la alternancia se ordena de la frase más larga a la más
  corta.
- **Combinaciones y repeticiones**: «hola, buenas tardes» y «hola hola» son saludos, porque el
  mensaje queda formado únicamente por frases de la lista.
- **Dígitos**: «hola 2» no es un saludo; el 2 es una palabra más.
- **Letras repetidas**: «holaaa» no es un saludo porque no está en la lista. Si conviene
  aceptarlo, se agrega a la lista en otra historia.
- **La ñ**: `normalize_key` la conserva. Se comprobó frase por frase que ninguna de las diez la
  lleva (hola, holi, buenas, buenos días, buenas tardes, buenas noches, buen día, qué tal, cómo
  estás, cómo están), así que no influye.

**Por qué reutilizar `normalize_key`**: ya resuelve las mayúsculas, las tildes y los espacios,
con pruebas propias (`tests/unit/test_catalog_rules.py`). Una segunda normalización podría
diferir en casos raros, como las tildes escritas descompuestas. `app/services` ya importa de
`app/models`, así que no se crea ninguna dependencia nueva entre capas.

**Alternativas descartadas**:

- **Normalización propia en el módulo de saludos**: duplica `normalize_key`.
- **Cortar en palabras y emparejar de izquierda a derecha a mano**: más código que la expresión
  regular, para el mismo resultado.
- **Lista en la configuración o en la base**: la especificación fija la lista, y esta historia no
  tiene ningún uso que pida cambiarla sin desplegar (principio IV).
- **Pedirle a la IA que reconozca el saludo**: el saludo debe reconocerse sin consultarla, porque
  con la IA caída nadie sabe si el mensaje era un pedido (Contexto de la especificación,
  FR-002).

## R4. Orden de las comprobaciones y momento del número (FR-002, FR-003, FR-004)

**Decisión**: `quote_channel_message` sigue este orden:

1. Mensaje vacío o demasiado largo → `EmptyMessageError` o `MessageTooLongError`, como hoy. Un
   «saludo» de más de 2000 caracteres recibe el texto de mensaje largo.
2. Catálogo sin nada cotizable → `NothingToQuoteError`, también con un saludo (especificación,
   catálogo vacío).
3. `is_greeting(text)` → `GreetingOnly()`. No se consulta la IA, no se guarda nada y no se pide
   número.
4. Consulta a la IA (`_consult_ai`, sin cambios). Si no hay extractor o la IA falla, el resultado
   no es `OK` y el mensaje se guarda (FR-004, escenario 6).
5. Si el resultado es `OK`, la extracción no trae líneas y tampoco datos de entrega (R5) →
   `NoOrder()`, sin pedir número.
6. Solo ahora: `next_quote_number`, armado de la cotización, `save_quote` y `QuoteSaved(quote)`.

`quote_message` (la web) se reorganiza alrededor del mismo núcleo, pero hace los pasos 1, 2, 4
y 6, sin el 3 ni el 5.

**Por qué**: el número se pide en el paso 6 y nunca antes, así que un mensaje descartado no
incrementa el contador (FR-003). El catálogo vacío va antes que el saludo porque así lo pide la
especificación, y además un saludo con el catálogo vacío no puede ofrecer «Escríbeme lo que
quieres pedir». El saludo va antes que la IA (FR-002).

**Núcleo compartido**: `_prepare` hace los pasos 1 y 2 y devuelve el texto limpio y el catálogo,
y `_save_quote` hace el paso 6 a partir de la extracción. `quote_message` encadena
`_prepare → IA → _save_quote`. `quote_channel_message` agrega los pasos 3 y 5. Hoy
`quote_message` pide el número dentro del constructor de `Quote`; ese orden no cambia, solo se
traslada a `_save_quote`.

**Alternativas descartadas**:

- **Pedir el número antes y «devolverlo» si se descarta**: la numeración es un `UPDATE` atómico
  sin vuelta atrás. Habría que hacer rollback, y eso enreda la transacción del webhook.
- **Guardar y borrar después**: consume número y deja una fila efímera; es lo que la historia
  quiere evitar.

## R5. Qué cuenta como «datos de entrega» y el aviso del escenario 5 (FR-007)

**Decisión**: en el servicio, `_found_delivery(extraction)` responde sí cuando la IA encontró al
menos uno de estos datos, tal como lo dice el FR-007:

- `delivery_date` no es `None`;
- `delivery_time` no está vacío después de recortarlo;
- `delivery_mode` no es `None`;
- `delivery_address` no está vacía después de recortarla.

Se decide con la extracción, no con los valores ya interpretados. Así, «para el viernes 31» en
un mes sin 31 cuenta como dato de entrega aunque la fecha quede por revisar.

En `app/services/telegram_replies.py`, `owner_notice` cambia la rama de las cotizaciones sin
líneas con la IA en `OK`:

- Si la cotización guardada tiene algún dato de entrega, el aviso lleva el motivo «sin
  productos, solo datos de entrega» (escenario 5). Cuentan la fecha, la hora, la modalidad, la
  dirección y las marcas de revisión de fecha y hora, porque una fecha que no se pudo
  interpretar se guarda como `None` con su marca.
- Si no tiene ninguno, devuelve `None`, como hoy. Desde el canal ya no llega ese caso, porque el
  servicio lo descarta como `NoOrder`. Se conserva como defensa, y la prueba existente
  `test_un_mensaje_sin_pedido_no_avisa_al_duenio` sigue siendo válida sin cambios.

El criterio de la cotización guardada vive en una función pura, `has_delivery_data(quote)`, en
`app/services/quotes.py`, junto a `pending_count`.

**Por qué hay dos funciones**: el servicio decide antes de armar la cotización, porque el número
se pide después (R4), y `Quote` exige `number` al construirse (plugin de Pydantic para mypy). El
aviso solo ve la cotización guardada. Las dos funciones miran los mismos cuatro datos; una prueba
comprueba que, para cada dato que la IA puede encontrar, la cotización guardada también cumple
`has_delivery_data`.

**Alternativas descartadas**:

- **Que `owner_notice` siempre devuelva `str`, con el motivo de entrega para toda cotización sin
  líneas**: el aviso podría decir algo falso si alguien guarda por el canal una cotización vacía
  por otro camino, y habría que cambiar la prueba del escenario 9 sin necesidad.
- **Armar la cotización con un número provisional y asignarlo después**: un `number=0` temporal
  podría guardarse por error y chocar con la restricción única `(business_id, number)`.
- **Pasar a `owner_notice` un indicador desde el servicio**: el aviso dejaría de poder calcularse
  a partir de la cotización guardada, que es lo que el dueño ve en la web.

## R6. Logs (principio VI)

**Decisión**: un `logger.info` por cada mensaje descartado, con el motivo y nada más:
`Mensaje descartado: motivo=saludo` o `motivo=sin_pedido`, en `pedidofacil.quotes`. Nunca el
texto, el chat ni el usuario.

**Por qué**: sin ese registro no se puede saber en producción por qué un mensaje no dejó
cotización. Además, la línea de los saludos muestra que no se consultó la IA. Sigue la regla de
R11 de la especificación 004: solo conteos y resultados.

**Alternativa descartada**: no registrar nada. Es más simple, pero deja sin explicación los
mensajes que no aparecen en la lista.

## R7. Lo que no cambia

- **Sin migraciones ni dependencias nuevas**: no cambia ninguna tabla, y `re` y `unicodedata`
  son de la biblioteca estándar.
- **La web** (`app/routers/quotes.py`) no cambia.
- **Textos del bot**: la bienvenida es `start_text()` y la guía es `NO_ORDER_TEXT`; los dos ya
  existen. El botón «Ver catálogo» llega con PED-118.
