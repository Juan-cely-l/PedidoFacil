"""Reconocimiento de saludos sin consultar la IA (PED-117, HU-24; specs/008-mensajes-sin-pedido).

Función pura: no toca la base, la red ni la IA. Un saludo se reconoce **antes** de consultarla,
porque con la IA caída nadie sabe si el mensaje era un pedido (spec, Contexto).
"""

import re

from app.models.catalog import clean_text, normalize_key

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

# De la frase más larga a la más corta: «buenas tardes» antes que «buenas» (research R3).
_PHRASES = "|".join(
    re.escape(normalize_key(phrase)) for phrase in sorted(GREETING_PHRASES, key=len, reverse=True)
)
_GREETING = re.compile(rf"(?:{_PHRASES})(?: (?:{_PHRASES}))*")
# Todo lo que no es letra ni dígito, incluido el guion bajo que `\w` cuenta como letra.
_NOT_A_WORD = re.compile(r"[\W_]+")


def is_greeting(text: str) -> bool:
    """`True` si el mensaje, sin mayúsculas, tildes, signos ni emojis, es solo frases de saludo.

    Un mensaje que queda vacío, como «👋» solo, no es un saludo (FR-001).
    """
    # Signos y emojis pasan a espacios; clean_text vuelve a colapsarlos y quita los extremos.
    words = clean_text(_NOT_A_WORD.sub(" ", normalize_key(text)))
    # Un texto vacío no coincide: la expresión exige al menos una frase.
    return _GREETING.fullmatch(words) is not None
