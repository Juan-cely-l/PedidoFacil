# Especificación: HU-23 Aislamiento entre negocios (PED-112, PED-113, PED-114)

**Rama**: `feature/PED-112-business-id` (primera subtarea; cada subtarea lleva su propia rama)

**Creada**: 2026-12-08

**Estado**: Borrador

**Entrada**: descripción del usuario: "Varios negocios usan la misma instancia de PedidoFácil sin
verse entre sí. Toda tabla con datos de negocio lleva business_id obligatorio, y el aislamiento se
impone en la base de datos con Row-Level Security de PostgreSQL, no solo en el código de la
aplicación. Decisión: ADR 0005. Principio VIII de la constitución 2.0.0. Lo que entrega la rama
PED-112, y nada más: modelo Business; business_id en productos, variantes y cotizaciones; una
migración que funcione sobre una base que ya tiene datos (crear la tabla de negocios, insertar el
negocio actual, agregar business_id como nullable, rellenarlo, y recién entonces ponerlo NOT NULL
con su llave foránea); repositorios y servicios filtrando por negocio. Pruebas en SQLite. Fuera de
alcance de esta rama: las políticas de RLS y las pruebas de fuga (PED-114), el servicio de
PostgreSQL en la CI (PED-113) y el login multi-negocio con el retiro de OWNER_EMAILS (historia
aparte). Decisión abierta que la especificación debe dejar planteada y no resolver: de dónde sale
el business_id de cada petición (web, bot, futura app móvil). Se resuelve en PED-114."

## Contexto

Hoy PedidoFácil supone un solo negocio en todas partes: el catálogo y las cotizaciones no tienen
dueño. La versión 2 busca que varios negocios usen la misma instancia, cada uno con su catálogo y
sus cotizaciones (ADR 0005). El riesgo que manda no es el rendimiento sino **la fuga de datos
entre negocios**: que una consulta escrita meses después olvide el filtro y un tendero vea los
precios, los clientes y los pedidos de otro. Por eso el aislamiento lo impone la base de datos y
no solo el código (principio VIII).

Esta especificación cubre la historia completa. El plan y las tareas se acotan a cada subtarea:

| Subtarea | Entrega | Historias de esta especificación |
|---|---|---|
| **PED-112** (esta rama) | Entidad Negocio; pertenencia de productos, variantes y cotizaciones; migración de los datos existentes; servicios y repositorios que filtran por negocio. Pruebas en SQLite | Historias 1 y 2 |
| **PED-113** | Un PostgreSQL en la CI para las pruebas de aislamiento | Historia 4 |
| **PED-114** | Políticas de Row-Level Security, fijación del negocio activo en cada sesión, pruebas de fuga por ruta y resolución de la decisión abierta DA-1 | Historia 3 |

## Escenarios de usuario y pruebas *(obligatorio)*

### Historia 1 - Lo que ya existe pasa a ser del negocio actual, sin perder nada (Prioridad: P1) · PED-112

El dueño actual sigue usando PedidoFácil después del cambio sin notar nada: su catálogo, sus
variantes y sus cotizaciones siguen ahí, ahora a nombre de su negocio, que es el negocio número 1.
La base de producción ya tiene datos, así que el cambio de estructura no puede suponer una base
vacía.

**Por qué esta prioridad**: sin ella no hay nada sobre qué aislar, y es la operación más
arriesgada del proyecto hasta la fecha (ADR 0005): un error aquí pierde o mezcla datos reales.

**Prueba independiente**: con una base que tiene productos, variantes y cotizaciones (con líneas)
creados con la estructura anterior, aplicar la migración y comprobar que existe el negocio 1, que
cada fila le pertenece y que el número de filas y su contenido no cambiaron.

**Escenarios de aceptación**:

1. **Dado** una base con productos, variantes y cotizaciones creados antes del cambio, **cuando**
   se aplica la migración, **entonces** existe exactamente un negocio, el número 1, y todas esas
   filas le pertenecen.
2. **Dado** la misma base, **cuando** se aplica la migración, **entonces** la cantidad de filas de
   cada tabla y sus valores (nombres, precios, líneas, fechas) son idénticos a los de antes.
3. **Dado** la base ya migrada, **cuando** se intenta guardar un producto, una variante o una
   cotización sin negocio, **entonces** la base lo rechaza.
4. **Dado** la base ya migrada, **cuando** se intenta guardar una fila con un negocio que no
   existe, **entonces** la base lo rechaza.
5. **Dado** una base vacía (instalación nueva o pruebas), **cuando** se aplican todas las
   migraciones desde cero, **entonces** terminan sin error.
6. **Dado** la base migrada con un solo negocio, **cuando** se revierte la migración, **entonces**
   la base vuelve a la estructura anterior sin perder productos, variantes ni cotizaciones.
7. **Dado** la base migrada con dos negocios, **cuando** se intenta revertir la migración,
   **entonces** falla con un mensaje que dice que hay 2 negocios y que revertir mezclaría sus
   datos, y la base queda exactamente como estaba.
8. **Dado** cotizaciones existentes antes del cambio, **cuando** se aplica la migración,
   **entonces** cada una conserva como número el mismo que el dueño ya conocía, de modo que los
   enlaces y avisos ya enviados siguen apuntando a la misma cotización.

---

### Historia 2 - Cada negocio opera solo sobre lo suyo (Prioridad: P1) · PED-112

Cuando hay dos negocios en la misma instancia, cada uno ve, crea y modifica únicamente su propio
catálogo y sus propias cotizaciones. Un cliente que escribe al bot de un negocio recibe precios de
ese negocio y de ningún otro. En esta subtarea la garantía la da el código de la aplicación; la
historia 3 la lleva a la base de datos.

**Por qué esta prioridad**: es el comportamiento visible del aislamiento y el que las pruebas de
fuga de PED-114 van a exigir; además, sin el negocio como dato explícito en cada operación no hay
forma de fijar el negocio activo más adelante.

**Prueba independiente**: con dos negocios A y B, cada uno con su catálogo y sus cotizaciones,
ejecutar cada operación de catálogo y de cotización en nombre de A y comprobar que nunca devuelve,
usa ni modifica datos de B.

**Escenarios de aceptación**:

1. **Dado** los negocios A y B con productos, **cuando** A lista su catálogo (activos o con
   inactivos), **entonces** ve solo sus productos y variantes.
2. **Dado** un producto de B, **cuando** A lo pide por su identificador o le agrega una
   variante, **entonces** el resultado es el mismo que si el producto no existiera: «no
   encontrado», sin revelar que existe en otro negocio.
3. **Dado** que B ya tiene un producto activo «Torta de chocolate», **cuando** A crea un producto
   con ese mismo nombre, **entonces** se crea sin error; los nombres solo se repiten dentro de un
   mismo negocio.
4. **Dado** un mensaje de cliente cotizado en nombre de A, **cuando** se arma la cotización,
   **entonces** los ítems cotizables, la etiqueta y los precios salen solo del catálogo de A,
   aunque B tenga un producto con el mismo nombre y otro precio.
5. **Dado** cotizaciones de A y de B, **cuando** A lista sus cotizaciones, **entonces** ve solo
   las suyas, en el mismo orden de siempre (la más reciente primero).
6. **Dado** una cotización de B, **cuando** A la abre, le agrega, cambia o quita una línea, o
   corrige su entrega, **entonces** el resultado es «no encontrada», igual que si no existiera.
7. **Dado** una cotización de A, **cuando** A le agrega o cambia una línea indicando un ítem del
   catálogo de B, **entonces** se rechaza como ítem no cotizable.
8. **Dado** un solo negocio (la situación de hoy), **cuando** se usan la web y el bot, **entonces**
   todo se comporta exactamente como antes del cambio.
9. **Dado** que B ya tiene 40 cotizaciones y A ninguna, **cuando** A cotiza su primer mensaje,
   **entonces** la cotización de A es la número 1, y la siguiente de B es la número 41.
10. **Dado** una variante de B, **cuando** se intenta guardar una variante de A colgando de un
    producto de B, o una línea de una cotización de A que apunta a un producto de B, **entonces**
    la base de datos lo rechaza aunque el código no lo haya verificado.

---

### Historia 3 - La base niega los datos ajenos aunque el código se equivoque (Prioridad: P1) · PED-114

Aunque una consulta futura olvide filtrar por negocio, la base de datos no entrega ni deja
modificar filas de otro negocio. Una conexión que no fijó su negocio activo no ve nada.

**Por qué esta prioridad**: es el corazón de la decisión del ADR 0005 y del principio VIII. Sin
esta historia el aislamiento solo está escrito, no impuesto. Se entrega en otra subtarea porque
exige PostgreSQL en las pruebas (historia 4) y la resolución de DA-1.

**Prueba independiente**: contra PostgreSQL, con dos negocios, ejecutar una consulta deliberadamente
sin filtro desde el negocio A y comprobar que solo devuelve filas de A; repetir sin negocio activo y
comprobar que no devuelve nada.

**Escenarios de aceptación**:

1. **Dado** el negocio A activo en la sesión, **cuando** se consulta cualquier tabla con datos de
   negocio sin filtrar, **entonces** solo aparecen filas de A.
2. **Dado** el negocio A activo, **cuando** se intenta insertar o modificar una fila a nombre de B,
   **entonces** la base lo rechaza.
3. **Dado** una sesión sin negocio activo, **cuando** se consulta cualquier tabla con datos de
   negocio, **entonces** no devuelve ninguna fila.
4. **Dado** cada ruta existente (web y bot), **cuando** desde el negocio A se intenta leer o
   modificar un dato de B, **entonces** falla siempre (batería de pruebas de fuga del ADR 0005).
5. **Dado** una petición web, una del bot y (cuando exista) una de la app móvil, **cuando** llega,
   **entonces** el negocio activo se fija según lo que se decida en DA-1, antes de cualquier
   consulta.

---

### Historia 4 - Las pruebas de aislamiento corren contra PostgreSQL en la integración continua (Prioridad: P2) · PED-113

Las pruebas que verifican el aislamiento se ejecutan en la integración continua contra un
PostgreSQL desechable, nunca contra la base de producción, porque SQLite no tiene Row-Level
Security (principio II).

**Por qué esta prioridad**: es infraestructura que habilita la historia 3; por sí sola no cambia
el comportamiento del producto.

**Prueba independiente**: una prueba marcada como de aislamiento corre en la integración continua,
se conecta a un PostgreSQL efímero y falla la integración si el aislamiento falla.

**Escenarios de aceptación**:

1. **Dado** un cambio enviado a revisión, **cuando** corre la integración continua, **entonces**
   las pruebas de aislamiento se ejecutan contra PostgreSQL y el resto sigue en SQLite en memoria.
2. **Dado** que una prueba de aislamiento falla, **cuando** termina la integración continua,
   **entonces** el cambio no puede integrarse.
3. **Dado** una máquina local sin PostgreSQL, **cuando** se ejecuta la suite, **entonces** las
   pruebas de SQLite corren igual y las de aislamiento se omiten indicando por qué.

---

### Casos límite

- **Mismo nombre en dos negocios**: permitido; la regla de «nombre único entre activos» y la de
  «variante única por producto» se aplican dentro de cada negocio.
- **Variante de otro negocio**: una variante siempre pertenece al mismo negocio que su producto;
  no puede quedar una variante de A colgando de un producto de B.
- **Línea de cotización que apunta a otro negocio**: una línea nunca puede referirse a un producto
  o variante de un negocio distinto al de su cotización.
- **Identificador ajeno**: pedir por identificador un producto o una cotización de otro negocio
  responde igual que un identificador inexistente; ni el mensaje ni el código de respuesta revelan
  que existe.
- **Numeración de cotizaciones**: cada negocio numera sus cotizaciones desde 1 sin saltos
  ajenos (FR-005); la primera cotización de un negocio nuevo es la número 1 aunque otro negocio
  lleve cientos. Dos asignaciones de número simultáneas en el mismo negocio no pueden dar el
  mismo número (la propiedad se prueba sobre la asignación del número, no sobre la creación
  completa de la cotización), y si guardar la cotización falla después de asignar el número, el
  contador del negocio no avanza.
- **Reversión con varios negocios**: se niega con un mensaje explícito (FR-010).
- **Base vacía**: la migración funciona igual sobre una base sin productos ni cotizaciones.
- **Fallo a mitad de la migración**: no debe quedar la base a medias; o se aplica entera o no se
  aplica.
- **Siembra del catálogo de demostración**: el catálogo de demostración se siembra en un negocio
  determinado y la comprobación «ya existe» se hace dentro de ese negocio.
- **Avisos al dueño por Telegram**: mientras haya un solo negocio, el aviso sigue yendo al chat
  del dueño configurado; los avisos por negocio llegan con la historia de canales (ADR 0006).

## Requisitos *(obligatorio)*

### Requisitos funcionales

**Negocio y pertenencia (PED-112)**

- **FR-001**: El sistema DEBE registrar negocios como entidad propia, con al menos un
  identificador y un nombre.
- **FR-002**: Toda tabla con datos de negocio DEBE indicar a qué negocio pertenece cada fila, de
  forma obligatoria y referida a un negocio existente: productos, variantes, cotizaciones y líneas
  de cotización (principio VIII).
- **FR-003**: Una variante DEBE pertenecer al mismo negocio que su producto, y una línea de
  cotización al mismo negocio que su cotización y que el producto y la variante a los que se
  refiere. Esta pertenencia cruzada la DEBE imponer la **base de datos** con llaves foráneas
  compuestas (identificador + negocio), no el código de la aplicación. Motivo: el ADR 0005
  eligió que el aislamiento lo imponga la base; verificarlo en el código aplicaría la filosofía
  contraria dentro de la misma historia.
- **FR-004**: La unicidad del nombre de producto activo DEBE evaluarse dentro de cada negocio.
- **FR-005**: El número de cotización que ve un negocio DEBE ser propio de ese negocio
  (consecutivo por negocio: 1, 2, 3…), y el identificador global se conserva como llave interna.
  Motivo: con numeración global, un negocio infiere el volumen de los demás por los saltos en su
  propia secuencia; es una fuga de información entre inquilinos, justo lo que esta historia
  existe para impedir. Se hace ahora porque hoy hay un solo negocio y no hay nada que renumerar
  (las cotizaciones existentes conservan como número su identificador actual).

**Migración de los datos existentes (PED-112)**

- **FR-006**: La migración DEBE funcionar sobre una base que ya tiene datos, creando el negocio 1
  y asignándole todas las filas existentes.
- **FR-007**: La migración NO DEBE alterar, perder ni duplicar ninguna fila existente.
- **FR-008**: La migración DEBE aplicarse completa o no aplicarse (sin estados intermedios
  persistentes ante un fallo).
- **FR-009**: Antes de aplicarse en producción, la migración DEBE verificarse contra una copia de
  los datos de producción en PostgreSQL (ADR 0005), nunca contra la base de producción.
- **FR-010**: La reversión de la migración DEBE contar los negocios registrados y, si hay más de
  uno, DEBE fallar sin tocar nada, con un mensaje explícito que diga cuántos hay y por qué no se
  puede revertir. Con un solo negocio, DEBE revertir sin pérdida de productos, variantes ni
  cotizaciones. Motivo: la reversibilidad solo es cierta mientras haya un negocio, y sin esta
  comprobación dejaría de serlo sin avisar (mezclaría los datos de todos en uno).

**Operaciones por negocio (PED-112)**

- **FR-011**: Toda operación de catálogo que existe hoy (crear, listar y obtener productos;
  agregar variantes; listar ítems cotizables) DEBE recibir explícitamente el negocio
  sobre el que actúa y limitarse a él.
- **FR-012**: Toda operación de cotización (cotizar un mensaje, listar, obtener, agregar, cambiar
  y quitar líneas, corregir la entrega) DEBE recibir explícitamente el negocio y limitarse a él.
  Las cotizaciones se buscan y se muestran por su número dentro del negocio (FR-005).
- **FR-013**: Una operación sobre un dato de otro negocio DEBE responder exactamente igual que
  sobre un dato inexistente.
- **FR-014**: Una cotización DEBE quedar registrada a nombre del negocio en cuyo nombre se cotizó,
  y sus precios DEBEN salir solo del catálogo de ese negocio (principio V sin cambios: la IA no
  calcula precios ni totales).
- **FR-015**: Mientras exista un solo negocio, la web, el bot y la siembra del catálogo de
  demostración DEBEN operar sobre el negocio 1 a través de **un único punto con nombre** (una
  función), nunca de un valor literal repetido en cada entrada. PED-114 DEBE tener exactamente
  una cosa que reemplazar. Este puente es provisional y no fija la respuesta a DA-1. El
  comportamiento visible para el dueño y para el cliente NO DEBE cambiar.

**Aislamiento impuesto por la base (PED-114) e infraestructura de pruebas (PED-113)**

- **FR-016**: La base de datos DEBE impedir leer, insertar, modificar o borrar filas de un negocio
  distinto al activo en la sesión, en toda tabla con datos de negocio (principio VIII).
- **FR-017**: Una sesión de base de datos sin negocio activo NO DEBE ver ninguna fila de datos de
  negocio.
- **FR-018**: Cada ruta existente DEBE tener una prueba de fuga que intente leer y modificar datos
  de otro negocio y exija que falle.
- **FR-019**: Las pruebas de aislamiento DEBEN correr contra PostgreSQL (local o de la integración
  continua, nunca producción); el resto de la suite sigue en SQLite en memoria (principio II).

### Restricciones de diseño *(pedidas explícitamente por el dueño del producto)*

- **RD-1**: La migración de PED-112 sigue este orden, porque hacerlo de un tirón falla contra los
  datos de Neon: (1) crear la tabla de negocios; (2) insertar el negocio actual; (3) agregar la
  columna de negocio como opcional; (4) rellenarla con el negocio actual; (5) recién entonces
  volverla obligatoria y agregar su llave foránea.
- **RD-2**: Las pruebas de PED-112 corren en SQLite, como siempre, salvo la prueba de
  concurrencia de la numeración, que corre contra PostgreSQL local porque SQLite no implementa el
  bloqueo de filas concurrente (principio II, constitución 2.1.0). PED-112 NO agrega políticas de
  Row-Level Security, ni PostgreSQL en la integración continua, ni cambios al login.
- **RD-3**: PED-112 no agrega dependencias.

### Decisiones abiertas

- **DA-1: ¿De dónde sale el negocio de cada petición?** *(planteada aquí; se resuelve en PED-114,
  no en esta especificación)*. Hoy hay tres entradas que lo sabrían de forma distinta:
  - **Web**: por el dueño autenticado. Hoy el acceso es una lista de correos (`OWNER_EMAILS`) sin
    relación con negocios; el login multi-negocio y el retiro de esa lista son una historia aparte.
  - **Bot de Telegram**: por el token del webhook (o el bot) que recibió el mensaje. Hoy hay un
    solo bot configurado; un bot o número por negocio llega con ADR 0006.
  - **App móvil (futura)**: por su token de autenticación (ADR 0007).

  Preguntas que PED-114 debe contestar: dónde vive la relación entre cada credencial y su negocio;
  en qué punto de la petición se fija el negocio activo en la sesión de base de datos; qué pasa si
  una credencial no corresponde a ningún negocio; y cómo se prueba cada entrada. FR-015 es solo el
  puente mientras haya un negocio y no presupone ninguna respuesta.

### Entidades clave

- **Negocio**: quien usa PedidoFácil para cotizar. Tiene identificador y nombre. Es dueño de su
  catálogo y de sus cotizaciones. El negocio 1 es el negocio actual. Credenciales de canal,
  usuarios y roles por negocio quedan para otras historias.
- **Producto** y **Variante**: como hoy, ahora con negocio dueño; la variante hereda el negocio de
  su producto.
- **Cotización** y **Línea de cotización**: como hoy, ahora con negocio dueño; la línea comparte
  el negocio de su cotización y solo se refiere a ítems de ese negocio. La cotización tiene,
  además de su identificador interno, un número consecutivo dentro de su negocio, que es el que
  ve el dueño (en la web y en el aviso por Telegram).

## Criterios de éxito *(obligatorio)*

### Resultados medibles

- **SC-001**: Tras migrar una copia de los datos de producción, el 100 % de las filas de
  productos, variantes, cotizaciones y líneas pertenece al negocio 1 y los conteos por tabla son
  idénticos a los de antes.
- **SC-002**: Con dos negocios de prueba, el 0 % de las operaciones de catálogo y de cotización
  ejecutadas en nombre de A devuelve, usa o modifica datos de B.
- **SC-003**: Con un solo negocio, la suite de pruebas existente pasa sin cambiar ningún
  comportamiento esperado: ni el dueño ni el cliente del bot notan diferencia.
- **SC-004**: El 100 % de los intentos de guardar una fila sin negocio, con un negocio
  inexistente, o que referencia una fila de otro negocio, es rechazado por la base.
- **SC-007**: Con dos negocios, la secuencia de números de cotización de cada uno no tiene
  huecos causados por el otro, y revertir la migración con dos negocios falla el 100 % de las
  veces sin modificar la base.
- **SC-005** *(PED-114)*: El 100 % de las pruebas de fuga, una por ruta existente, falla al
  intentar leer o modificar datos de otro negocio, y una sesión sin negocio activo ve 0 filas.
- **SC-006** *(PED-113)*: Las pruebas de aislamiento se ejecutan en cada integración continua y
  un fallo en ellas impide integrar el cambio.

## Supuestos

- «Cotizaciones» incluye sus líneas: el principio VIII exige el negocio en toda tabla con datos de
  negocio, y las líneas guardan precios y lo que escribió el cliente.
- El nombre del negocio 1 es «Negocio principal», fijado en la migración y provisional; editarlo desde la
  interfaz no es parte de esta historia.
- No hay tablas con datos de negocio distintas de productos, variantes, cotizaciones y líneas.
- Ya no es un supuesto que la numeración de cotizaciones siga siendo global: la numeración por
  negocio pasó a requisito (FR-005), igual que los límites de la reversión (FR-010).
- La migración en producción se aplica en un despliegue, sin escrituras concurrentes de una
  versión anterior de la aplicación durante el cambio.
- El alta de negocios nuevos, el login multi-negocio, el retiro de `OWNER_EMAILS`, las
  credenciales de canal por negocio, los roles dentro de un negocio y la facturación por negocio
  quedan fuera de HU-23 (ADR 0005 a 0007).
- Mientras exista un solo negocio, la configuración actual (lista de correos, bot y chat del dueño)
  sigue vigente según la constitución 2.0.0.
