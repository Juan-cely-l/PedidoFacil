# ADR 0008: Las fotos de los productos se guardan en PostgreSQL

## Estado

Aceptado, 2026-12-26 (propuesto el 2026-12-23). Registrado en PED-118. La dirección pública
de una foto quedó `/fotos/{negocio}/{llave}`, y se busca por las dos (research R14 de
`specs/007-catalogo-con-fotos`).

## Contexto

El catálogo con fotos (PED-118) necesita guardar una imagen por producto. El disco de Render no
sirve: el servicio gratuito pierde los archivos en cada despliegue, reinicio o suspensión y no
admite un disco persistente ([Render](https://render.com/docs/free), consultado el 2026-12-23).

Las fotos son datos de cada negocio (principio VIII), y mientras no haya ingresos todo debe caber en
niveles gratuitos (principio IV). Cada foto se guarda ya reducida, con un máximo de 150 KB.

## Opciones consideradas

| Opción | Nivel gratuito | A favor | En contra |
|---|---|---|---|
| **PostgreSQL (Neon), la base actual** | 1 GB por proyecto y 5 GB de transferencia al mes ([Neon](https://neon.com/docs/introduction/plans), consultado el 2026-12-23) | Ninguna cuenta ni credencial nueva; producto y foto se guardan en la misma transacción; el aislamiento entre negocios cubre también las fotos; entra en los mismos respaldos | Comparte espacio y transferencia con los datos; cada foto pasa por la aplicación |
| **Cloudflare R2** | 10 GB, sin cobro por descarga ([Cloudflare](https://developers.cloudflare.com/r2/pricing/), consultado el 2026-12-23) | Mucho más espacio; pensado para archivos | Cuenta y credenciales nuevas; hay que [agregar una suscripción](https://developers.cloudflare.com/r2/get-started/) (consultado el 2026-12-23) que cobra el uso que exceda lo gratuito; el aislamiento y los archivos huérfanos quedan a cargo del código |
| **Cloudinary** | 25 créditos al mes, sin tarjeta; un crédito es 1 GB guardado o 1 GB de descarga ([Cloudinary](https://cloudinary.com/pricing), consultado el 2026-12-23) | Reduce las imágenes por sí solo | Cuenta y credenciales nuevas; las fotos quedan atadas a un proveedor; mismo problema de aislamiento |

## Decisión

**Las fotos se guardan en PostgreSQL, en su propia tabla, separada de la de productos**, para que
listar el catálogo no cargue las imágenes.

Esa tabla lleva `business_id` obligatorio (principio VIII) y una llave foránea compuesta (producto y
negocio), como las variantes, para que la base rechace la foto de un producto de otro negocio.
Recibe la misma política de Row-Level Security que las demás tablas (PED-114). Mostrar una foto
también exige conocer su negocio: una de otro negocio responde como inexistente.

El navegador del cliente las conserva y no las vuelve a pedir; al cambiar una foto cambia su
dirección, así nadie ve la anterior.

## Consecuencias

**Cuánto aguanta.** En el peor caso (150 KB por foto), 1.000 fotos ocupan unos 150 MB, y 5 GB de
transferencia alcanzan para unas 33.000 descargas de fotos al mes. La transferencia se agota antes
que el espacio.

**Cuándo revisarla.** Al pasar de 300 MB en fotos o de 3 GB de transferencia mensual, se pasa a
Cloudflare R2. Como las fotos se leen por un único punto del código, el cambio es copiar los
archivos y reemplazar ese punto; el catálogo no se toca.

**Lo que cuesta.** Una dependencia nueva para reducir las imágenes, que se justifica en `plan.md`,
y respaldos más pesados.
