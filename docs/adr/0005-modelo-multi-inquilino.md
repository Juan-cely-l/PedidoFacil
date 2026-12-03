# ADR 0005: Modelo multi-inquilino con base compartida y Row-Level Security

## Estado

Propuesto, 2026-12-02. Registrado en PED-109.

Abre la versión 2 del producto. Afecta al principio de arquitectura de la constitución y a todo
el modelo de datos: ninguna historia posterior debería escribirse sin esta decisión tomada.

Deja sin efecto la autorización por lista de correos (`OWNER_EMAILS`) que estableció el
[ADR 0003](0003-autenticacion-con-proveedor-externo.md): con varios negocios, quién entra y a qué
negocio pertenece deja de caber en una variable de entorno. El resto del ADR 0003 se mantiene:
Google OAuth 2.0 con `authlib` y ninguna contraseña custodiada por la aplicación.

## Contexto

Tras la entrega del 26/11/2026 el proyecto continúa sin plazo, con el objetivo de que **varios
negocios usen la misma instancia**, cada uno con su catálogo, sus cotizaciones y su canal de
mensajería.

Hoy el sistema supone un solo negocio en todas partes: la autorización es una lista de correos en
una variable de entorno (`OWNER_EMAILS`), el catálogo no tiene dueño, las cotizaciones tampoco, y
el bot de Telegram es uno solo, con un token y un chat de dueño en la configuración.

El riesgo que manda en esta decisión no es el rendimiento ni el costo: es **la fuga de datos entre
negocios**. Y no por un ataque, sino por la vía aburrida: una consulta nueva, escrita meses
después, a la que se le olvida el filtro por negocio. En este producto eso significa que un tendero
vea los precios, los clientes y los pedidos de otro.

Por eso la pregunta de diseño no es «¿cómo separo los datos?» sino **«¿cómo hago imposible
olvidarse de separarlos?»**.

## Opciones consideradas

| Opción | A favor | En contra |
|---|---|---|
| **Columna discriminadora y filtrado en el código** | Lo más simple; sin cambios de infraestructura; funciona igual en SQLite para las pruebas | Un `where` olvidado es una fuga. La seguridad depende de la disciplina de quien escribe cada consulta, para siempre |
| **Columna discriminadora + Row-Level Security de PostgreSQL** | La base rechaza la fuga aunque el código se equivoque; una política por tabla protege todas las consultas presentes y futuras; una migración, un esquema | Las pruebas en SQLite no ejercen las políticas: hay que probar el aislamiento contra PostgreSQL; obliga a fijar el negocio activo en cada sesión de base de datos |
| **Un esquema por negocio** | Aislamiento fuerte y fácil de explicar; copias de seguridad por negocio | Cada migración se multiplica por el número de negocios; el alta de un negocio pasa a ser una operación de DDL; complica el agrupamiento de conexiones |
| **Una base por negocio** | El aislamiento más fuerte posible | Inviable en el plan gratuito de Neon; operación desproporcionada para un producto que todavía no tiene usuarios |

## Decisión

**Base de datos compartida, columna `business_id` en toda tabla con datos de negocio, y políticas
de Row-Level Security en PostgreSQL que las hagan cumplir.**

El negocio activo se fija al inicio de cada petición, en la sesión de base de datos, y las
políticas filtran a partir de ahí. Una consulta sin filtro explícito no devuelve datos ajenos: no
porque el código acierte, sino porque la base no se los entrega.

Es la misma forma de pensar que ya gobierna las rutas del proyecto. El sistema tiene
*deny-by-default* en el enrutamiento desde PED-15: una ruta nueva nace protegida y abrirla al
público exige declararlo. Esta decisión extiende ese principio de las rutas a las filas.

**La migración de los datos existentes** crea el negocio número 1 y le asigna todo lo que hay hoy.
Es la parte delicada y se prueba contra PostgreSQL antes de aplicarse en producción, como se hizo
con la migración de PED-88.

## Consecuencias

**Lo que mejora.** El aislamiento deja de depender de la memoria de quien programa. Cualquier ruta
futura hereda la protección sin acordarse de nada. El alta de un negocio es una fila, no una
operación de infraestructura.

**Lo que cuesta.** Las pruebas de aislamiento tienen que correr contra PostgreSQL, no contra
SQLite, porque SQLite no tiene RLS: aparece un segundo entorno de pruebas. Toda sesión de base de
datos debe fijar el negocio activo antes de consultar, y una sesión que no lo haga no debe ver
nada, lo que hay que probar explícitamente. La migración con datos existentes es la operación más
arriesgada del proyecto hasta la fecha.

**Lo que hay que construir junto con esto, y no después.** Una batería de pruebas de fuga: desde
el negocio A, intentar leer y modificar los datos del negocio B por cada ruta existente, y exigir
que falle siempre. Sin esas pruebas, la decisión no está implementada, solo escrita.

**Lo que queda fuera.** La elección de roles dentro de un negocio (dueño, empleado) y la
facturación por negocio. Ambas suponen esta decisión y se tomarán aparte.
