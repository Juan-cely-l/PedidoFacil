# Especificación: HU-26 Revisar cotizaciones en una web clara, también desde el celular (PED-119)

**Rama**: `feature/PED-119-diseno-web-del-dueno` · **Creada**: 2026-12-23 · **Estado**: aprobada por
Juan Esteban el 2026-12-23

**Entrada**: Juan Esteban, 2026-12-23: «quiero un diseño estético, fácil e intuitivo para la
aplicación móvil y el cliente web, que tengan una misma línea estética a lo que ya hicimos con los
pedidos». Sobre los prototipos: «me gustan los prototipos».

## Contexto

El dueño trabaja desde el teléfono (ADR 0007), pero hoy cada cotización se revisa en una tabla con
formularios escondidos, y lo que falta por resolver queda mezclado con lo que ya está bien.

Esta historia lleva a la web la línea del [Prototipo del
negocio](https://claude.ai/artifact/W8xjfmgmbucejXe1MP9kb9). Cambia cómo se ve y en qué orden
aparece lo que **ya existe**. La app móvil tomará la misma línea cuando exista la API (ADR 0007).

**Criterio principal**: el dueño debe saber qué falta sin leer toda la página. Ante una duda de
diseño, gana lo que le quite pasos.

## Escenarios de usuario y pruebas

### Historia 1 - Resolver lo que falta en una cotización (Prioridad: P1)

**Prueba independiente**: abrir una cotización con una línea sin presentación, elegirla con un toque
y comprobar que la línea queda lista, con el precio del catálogo, y que el total cambia.

1. **Dado** líneas por revisar, **cuando** el dueño abre el detalle, **entonces** las ve primero, en
   un bloque aparte de las líneas listas.
2. **Dado** una línea a la que le falta la presentación y tiene cantidad, **entonces** ve una pregunta («¿Cuál
   torta de chocolate?») y un botón por cada presentación con su precio; un toque la resuelve.
3. **Dado** un producto que no se reconoció, una cantidad no válida, o una línea sin cantidad,
   **entonces** ve qué escribió el cliente y el formulario de producto y cantidad **ya abierto**.
4. **Dado** una línea por revisar, **entonces** también puede quitarla.
5. **Dado** una línea lista, **cuando** toca «+» o «−», **entonces** cambia la cantidad en uno y
   conserva el precio con el que se cotizó. En 1 no hay «−» y en 999 no hay «+»; «Quitar» está
   siempre.
6. **Dado** una línea lista, **entonces** «Corregir» sigue permitiendo cambiar el producto o escribir
   la cantidad.
7. **Dado** una cantidad que el sistema supuso, **entonces** el aviso «Cantidad supuesta:
   confírmala» sigue visible y hay una forma de confirmarla sin cambiarla.
8. **Dado** el detalle abierto, **entonces** el total está siempre a la vista abajo y, si falta
   algo, dice cuántas líneas faltan y lleva a la primera.

### Historia 2 - Saber de un vistazo qué cotización atender (Prioridad: P1)

**Prueba independiente**: con una cotización completa y otra con dos líneas por revisar, abrir la
lista y distinguirlas sin entrar.

1. **Dado** varias cotizaciones, **entonces** cada una es una tarjeta que se toca completa, con
   número, fecha, productos, total y estado.
2. **Dado** líneas por revisar, **entonces** la tarjeta lo dice con ícono y texto («2 por revisar»).
3. **Dado** que no hay cotizaciones, **entonces** se explica qué aparecerá ahí y se ofrece «Nueva
   cotización».
4. **Dado** cualquier estado, **entonces** el orden sigue siendo de la más reciente a la más antigua.

### Historia 3 - La misma línea en toda la web (Prioridad: P2)

**Prueba independiente**: recorrer entrar, cotizaciones, nueva cotización y productos a 360, 768 y
1280 px, en modo claro y oscuro.

1. **Dado** cualquier página del dueño, **entonces** usa los mismos colores, letra, botones y
   espacios.
2. **Dado** la navegación, **entonces** la sección actual está marcada, también para un lector de
   pantalla.
3. **Dado** quien todavía no ha entrado, **entonces** la página de entrada se ve con el mismo
   diseño.

### Casos límite

- **Un producto con muchas presentaciones**: los botones pasan a varias filas, sin desplazar la
  página hacia los lados.
- **La presentación dejó de venderse mientras miraba**: el toque muestra el mensaje actual, «Ese
  producto ya no está disponible en el catálogo», y la línea sigue por revisar.
- **Un producto por revisar ya no tiene presentaciones a la venta**: se trata como el escenario 1.3.
- **La IA falló**: el aviso actual se conserva arriba, antes de lo que falta por revisar.
- **Cotización sin productos**: se conserva «Esta cotización aún no tiene productos» y se ofrece
  agregar uno.
- **Nombres o mensajes largos**: se parten en varias líneas; nunca se salen de la pantalla.

## Requisitos

**Qué no cambia**

- **FR-001**: NO DEBEN cambiar las direcciones, los campos que envían los formularios, los datos
  guardados, los precios ni la forma de calcular el total. No hay migraciones ni rutas nuevas para el
  dueño. Si el plan necesita servir archivos de estilo, esa es la única excepción (RD-3).
- **FR-002**: Los precios de los botones de presentación DEBEN salir del catálogo vigente. La página
  envía qué se eligió y nunca un precio.
- **FR-003**: Los mensajes de error y los avisos de la IA DEBEN conservar su sentido y lo que el
  dueño ya había escrito.

**Facilidad**

- **FR-004**: Resolver una línea sin presentación DEBE tomar un toque desde el detalle.
- **FR-005**: La lista y el detalle DEBEN poder usarse a 360 px sin desplazamiento horizontal de la
  página, y los controles DEBEN medir al menos 44 px de alto.
- **FR-006**: Todo DEBE poder hacerse con teclado, con el foco visible y con lector de pantalla. Los
  botones «+», «−» y «Quitar» nombran el producto al que afectan.
- **FR-007**: Todo DEBE funcionar sin JavaScript propio, salvo el bloqueo de doble envío que ya
  tiene «Cotizar».

**Línea visual**

- **FR-008**: Guayaba (`#c4183c`; `#cf2c4e` en modo oscuro) se usa solo en lo que se toca y en la
  sección activa.
- **FR-009**: Lo que falta va sobre amarillo, con ícono y texto. Un error nunca se distingue solo por
  el color.
- **FR-010**: El texto DEBE tener un contraste mínimo de 4,5 en claro y en oscuro
  ([WCAG 2.1](https://www.w3.org/TR/WCAG21/#contrast-minimum), consultado el 2026-12-23).

## Restricciones de diseño

- **RD-1**: Jinja2, HTMX y Pico.css; los colores se cambian con las variables de Pico (principio IV).
- **RD-2**: No se modifican las plantillas de `app/templates/catalog/` mientras PED-118 esté en
  curso; esas páginas reciben los colores y la letra desde la plantilla base. La página pública de
  PED-118 debería tomar los colores de la misma fuente, para no definirlos dos veces.
- **RD-3**: El plan decide dónde viven los estilos. Si van en archivos, deben cargar también en la
  página de entrada, sin sesión, y una prueba comprueba que solo esos archivos quedan abiertos.
- **RD-4**: La letra del prototipo es Figtree. El plan decide si se sirve desde la aplicación o se
  usa la del sistema; no se carga desde un tercero, para no enviarle datos de quien visita la página.

## Criterios de éxito

- **SC-001**: Juan Esteban resuelve una cotización con una presentación faltante desde su celular en
  menos de 15 segundos después de abrirla.
- **SC-002**: A 360, 768 y 1280 px, en claro y oscuro, ninguna página del dueño se desplaza hacia los
  lados. Se comprueba en la web construida, con capturas en el PR de la implementación; haber
  probado el prototipo no lo reemplaza.
- **SC-003**: Las pruebas de precios, totales, permisos y separación entre negocios pasan sin cambiar
  lo que comprueban.

## Fuera de alcance

El prototipo muestra funciones que no son solo apariencia. Cada una va en su historia:

| Función del prototipo | Dónde va |
|---|---|
| Confirmar el pedido al cliente y separar «Por confirmar» de «Confirmadas» | PED-90 y PED-91 |
| Ver el nombre del cliente (hoy el @usuario llega en el aviso y no se guarda) | Sin historia todavía |
| Editar productos y marcarlos como no disponibles | PED-97 |
| Fotos y secciones, y la cuadrícula de productos | PED-118 |
| Deshacer al quitar un producto | Sin historia todavía |
| Lista y detalle lado a lado en el computador | Después, si hace falta |
| La app móvil | Después de PED-111 y de la API (ADR 0007) |

## Pruebas que cambian

Varias pruebas de `tests/integration/test_quote_pages.py` leen la estructura del HTML (`<tr>`,
`<li>`, `<tfoot>`, `<h2>Entrega</h2>`). Al cambiar la tabla habrá que ajustar **cómo buscan**, no
**qué comprueban**. Esos ajustes van en el commit rojo y se listan en el PR.

## Dependencias

- Independiente de PED-117, PED-113 y PED-114. Comparte la plantilla base con PED-118: la segunda en
  fusionarse se actualiza con `main` antes de su PR.
