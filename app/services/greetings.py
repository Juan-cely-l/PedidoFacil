"""Reconocimiento de saludos sin consultar la IA (PED-117, HU-24; specs/008-mensajes-sin-pedido).

Función pura: no toca la base, la red ni la IA. Un saludo se reconoce **antes** de consultarla,
porque con la IA caída nadie sabe si el mensaje era un pedido (spec, Contexto).
"""

# Las frases del FR-001, escritas como en la especificación. Se normalizan al compararlas.
GREETING_PHRASES: tuple[str, ...] = (
    "hola",
    "holi",
    "buenas",
    "buenos días",
    "buenas tardes",
    "buenas noches",
    "buen día",
    "qué tal",
    "cómo estás",
    "cómo están",
)


def is_greeting(text: str) -> bool:
    """`True` si el mensaje, sin mayúsculas, tildes, signos ni emojis, es solo frases de saludo.

    Un mensaje que queda vacío, como «👋» solo, no es un saludo (FR-001).
    """
    raise NotImplementedError
