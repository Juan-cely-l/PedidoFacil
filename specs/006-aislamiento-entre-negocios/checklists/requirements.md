# Lista de calidad de la especificación: HU-23 Aislamiento entre negocios

**Propósito**: validar que la especificación está completa y es de calidad antes de planificar
**Creada**: 2026-12-08
**Especificación**: [spec.md](../spec.md)

## Calidad del contenido

- [x] Sin detalles de implementación (lenguajes, frameworks, APIs)
- [x] Centrada en el valor para el usuario y el negocio
- [x] Escrita para personas no técnicas
- [x] Todas las secciones obligatorias completas

## Completitud de los requisitos

- [x] No quedan marcadores [NEEDS CLARIFICATION]
- [x] Los requisitos se pueden probar y no son ambiguos
- [x] Los criterios de éxito son medibles
- [x] Los criterios de éxito no dependen de la tecnología
- [x] Todos los escenarios de aceptación están definidos
- [x] Los casos límite están identificados
- [x] El alcance está bien delimitado
- [x] Dependencias y supuestos identificados

## Preparación de la funcionalidad

- [x] Todos los requisitos funcionales tienen criterios de aceptación claros
- [x] Los escenarios cubren los flujos principales
- [x] La funcionalidad cumple los resultados medibles de los criterios de éxito
- [x] No se filtran detalles de implementación en la especificación

## Notas

- Las menciones a PostgreSQL, Row-Level Security, la columna de negocio y el orden de la
  migración (RD-1) vienen del pedido del dueño del producto, del ADR 0005 y del principio VIII;
  quedan acotadas a «Restricciones de diseño» y a los requisitos que citan la constitución, como
  en las especificaciones anteriores.
- DA-1 (de dónde sale el negocio de cada petición) es una decisión abierta **a propósito**, no un
  vacío: el dueño pidió plantearla sin resolverla. Se resuelve en PED-114 y no bloquea el plan de
  PED-112, que usa el puente provisional de FR-015.
