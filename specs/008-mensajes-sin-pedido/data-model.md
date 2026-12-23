# Modelo de datos: PED-117 · HU-24

**Sin cambios en la base**: ninguna tabla ni columna nueva y ninguna migración. Lo nuevo son
tipos en memoria del servicio ([research](research.md) R1 y R3).

## Resultado del servicio del canal (`app/services/quotes.py`)

| Tipo | Campos | Cuándo |
|---|---|---|
| `QuoteSaved` | `quote: Quote` (guardada, con número) | El mensaje se guardó: escenarios 3 a 6 |
| `GreetingOnly` | (ninguno) | Solo un saludo, con al menos un producto en el catálogo: escenario 1 |
| `NoOrder` | (ninguno) | La IA respondió bien, sin líneas ni datos de entrega: escenario 2 |

`ChannelResult = QuoteSaved | GreetingOnly | NoOrder`. Son clases inmutables
(`@dataclass(frozen=True)`) y no se persisten.

Invariantes:

- `GreetingOnly` y `NoOrder` no consumen número: el contador del negocio no cambia (FR-003).
- `GreetingOnly` implica que no se consultó la IA (FR-002).
- `QuoteSaved.quote` siempre tiene `id` y `number`.

## Lista de saludos (`app/services/greetings.py`)

Constante con las frases del FR-001, sin normalizar en el código fuente para que se lean como en
la especificación: hola, holi, buenas, buenos días, buenas tardes, buenas noches, buen día, qué
tal, cómo estás, cómo están. Se normalizan con `normalize_key` al construir la expresión.

## Datos de entrega

| Dónde | Función | Mira |
|---|---|---|
| Extracción de la IA, antes de guardar | `_found_delivery(extraction)` | `delivery_date`, `delivery_time` (recortada), `delivery_mode`, `delivery_address` (recortada) |
| Cotización guardada, para el aviso | `has_delivery_data(quote)` | `delivery_date`, `delivery_time`, `delivery_mode`, `delivery_address` y las marcas `delivery_date_needs_review` y `delivery_time_needs_review` |

La segunda incluye las marcas porque una fecha u hora que no se pudo interpretar se guarda como
`None` con su marca de revisión (`resolve_delivery_date` y `resolve_delivery_time`).
