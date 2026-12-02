# ADR 0007: Aplicación móvil nativa para el dueño, y la API que la hace posible

## Estado

Propuesto, 2026-12-02. Registrado en PED-109.

Deja sin efecto la parte del principio de arquitectura de la constitución que dice «sin frameworks
de frontend».

## Contexto

El dueño de una tienda no está frente a un computador: está produciendo, atendiendo o repartiendo,
y lo que tiene a la mano siempre es el teléfono. Hoy la única forma de revisar y corregir una
cotización es abrir el navegador y entrar con Google, lo que en la práctica significa que no lo
hace.

Se prevé además que más adelante el teléfono aporte cosas que un navegador no da bien: cámara para
registrar productos, lectura de códigos, trabajo sin conexión.

La web actual es Jinja2 renderizado en el servidor, con HTMX y sesión por cookie. **Ningún cliente
externo puede consumirla**: no hay JSON, no hay autenticación por token, y la sesión por cookie no
sirve para una aplicación nativa.

## Opciones consideradas

| Opción | A favor | En contra |
|---|---|---|
| **PWA sobre la web actual** | Casi gratis; reutiliza todo; instalable; notificaciones push | El acceso a cámara y el trabajo sin conexión son limitados y desiguales entre iOS y Android; no es lo que se pidió |
| **Dos aplicaciones nativas, Swift y Kotlin** | Lo mejor de cada plataforma | Dos bases de código para una sola persona; inviable de mantener |
| **React Native con Expo** | Una base de código para iOS y Android; TypeScript, que es transferible; cámara, push y actualizaciones por aire resueltas; compilación sin necesidad de un Mac | Capa de abstracción sobre las plataformas; dependencia del ecosistema de Expo |
| **Flutter** | Una base de código; rendimiento muy bueno; herramientas maduras | Dart es un lenguaje nuevo que aprender, menos transferible a otros proyectos del autor |

## Decisión

**Aplicación nativa con React Native y Expo, una base de código para iOS y Android.** Y, como
condición previa, **una API JSON con autenticación por token**, versionada, que la aplicación
consume.

La web con Jinja2 y HTMX **se mantiene**. No se reescribe como cliente de la API: sigue siendo la
forma de trabajar desde un computador y el camino de alta de un negocio. Lo que cambia es que deja
de ser la única.

La autenticación de la aplicación usa el mismo proveedor de identidad que la web, de modo que no
aparece un segundo sistema de credenciales ni se almacenan contraseñas.

## Consecuencias

**Lo que mejora.** El dueño confirma un pedido desde donde está, que es el problema real. Y el
sistema gana una frontera explícita entre dominio y presentación, que hasta ahora estaba implícita
en que los servicios no importan la capa web.

**Lo que cuesta.** Una capa de API con su versionado, su autenticación por token y sus pruebas. Un
segundo repositorio o un segundo directorio con su propio ciclo de construcción, sus propias
dependencias y su publicación en dos tiendas de aplicaciones, con los tiempos de revisión que eso
implica. Las notificaciones push añaden un servicio más que configurar por plataforma.

**El orden importa.** La API va antes que la aplicación, y el modelo multi-inquilino
([ADR 0005](0005-modelo-multi-inquilino.md)) va antes que la API: una API construida sobre un
modelo de un solo negocio habría que rehacerla entera.

**Lo que queda fuera por ahora.** Cámara, lectura de códigos y trabajo sin conexión. Se nombran
como motivo de elegir nativo, pero no entran en la primera versión de la aplicación: primero
confirmar pedidos y recibir avisos.
