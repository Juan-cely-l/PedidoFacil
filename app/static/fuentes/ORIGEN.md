# Origen de la fuente Figtree

- **Archivo**: `figtree-latin-wght-normal.woff2`, 19 472 bytes. Es la fuente variable, con pesos
  de 300 a 900, en el subconjunto latin.
- **SHA-256**: `85d7f36bea5381fb9d47b8bf214dcac04a358c7f8676cb186cf0ecbc4ca3968f`
- **Paquete**: `@fontsource-variable/figtree` 6.0.0, del registro de npm. Se sacó de
  https://registry.npmjs.org/@fontsource-variable/figtree/-/figtree-6.0.0.tgz (consultado el
  2026-12-27), comprobado con el `dist.integrity` que publica el registro para esa versión
  (https://registry.npmjs.org/@fontsource-variable/figtree/6.0.0, consultado el 2026-12-27):
  `sha512-fJjZUuNjKa3b/zyJzZC6+47M28sVtfJbaQjHziDSazPwhd+YpV9M967ygkPwVSvm6KHoZWBLG1aOruprrYh2Iw==`.
  El archivo es `files/figtree-latin-wght-normal.woff2` del paquete. jsDelivr no se usó.
- **Licencia**: SIL Open Font License 1.1, «Copyright 2022 The Figtree Project Authors». Su texto
  es `OFL.txt`, que es el `LICENSE` del mismo paquete, sin los espacios al final de línea que
  quita el hook de pre-commit (el texto no cambia).
- **Lo que cubre**: según el `unicode-range` del subconjunto latin en `wght.css` del paquete,
  incluye `U+20-7E`, `U+A0-AC` y `U+AE-FF`. Eso cubre todo lo que usa la página en español: «$»,
  «¡», «¿», las vocales con tilde, la «ñ», las comillas «» y la raya «—» (`U+2014`, en
  `U+2013-2014`). Los emojis de los avisos (⚠️) salen de la fuente del sistema.

Para cambiar de versión, se repite lo mismo con la versión nueva y se actualizan este archivo, el
SHA-256 de la prueba (`tests/integration/test_catalog_look.py`) y el nombre del archivo si cambia.
