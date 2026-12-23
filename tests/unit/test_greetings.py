"""Reconocimiento de saludos (PED-117, FR-001; specs/008-mensajes-sin-pedido, research R3)."""

import pytest

from app.services.greetings import GREETING_PHRASES, is_greeting
from tests.banco_mensajes import MENSAJES

_SIN_TILDES = str.maketrans("áéíóú", "aeiou")


# (a) Cada frase de la lista, en sus formas de escritura


@pytest.mark.parametrize("phrase", GREETING_PHRASES)
def test_cada_frase_de_la_lista_es_un_saludo(phrase: str) -> None:
    assert is_greeting(phrase)


@pytest.mark.parametrize("phrase", GREETING_PHRASES)
def test_cada_frase_es_un_saludo_en_mayusculas(phrase: str) -> None:
    assert is_greeting(phrase.upper())


@pytest.mark.parametrize("phrase", GREETING_PHRASES)
def test_cada_frase_es_un_saludo_sin_tildes(phrase: str) -> None:
    assert is_greeting(phrase.translate(_SIN_TILDES))


@pytest.mark.parametrize("phrase", GREETING_PHRASES)
def test_cada_frase_es_un_saludo_con_mayuscula_inicial_y_sin_tildes(phrase: str) -> None:
    assert is_greeting(phrase.translate(_SIN_TILDES).capitalize())


def test_ninguna_frase_de_la_lista_depende_de_la_enie() -> None:
    """normalize_key conserva la ñ: si una frase la llevara, «ñ» y «n» no serían lo mismo.

    Revisa la lista, no la función: no tiene rojo natural. Sensibilidad verificada por mutación
    el 2026-12-23: con la frase «señor» agregada a `GREETING_PHRASES`, falla con
    `assert not True` (`where True = any(...)`).
    """
    assert not any("ñ" in phrase for phrase in GREETING_PHRASES)


# (b) Signos, emojis y espacios


@pytest.mark.parametrize(
    "text",
    [
        "Buenas tardes!!",
        "¡Hola!",
        "¡¡Hola!!",
        "¿qué tal?",
        "hola 👋",
        "Buenos días 🙂",
        "hola.",
        "  HOLA  ",
    ],
)
def test_un_saludo_con_signos_emojis_o_espacios_sigue_siendo_saludo(text: str) -> None:
    assert is_greeting(text)


# (c) Combinaciones y repeticiones


@pytest.mark.parametrize(
    "text",
    [
        "hola, buenas tardes",
        "hola,buenas",
        "hola buenas",
        "buenas, cómo están?",
        "hola hola",
    ],
)
def test_varias_frases_de_saludo_juntas_son_un_saludo(text: str) -> None:
    assert is_greeting(text)


# (d) Lo que no es solo un saludo (regresión: pasaría contra `return False`)


@pytest.mark.parametrize(
    "text",
    [
        "hola, quiero 2 panes",
        "👋",
        "!!",
        "",
        "hola 2",
        "holaaa",
        "tardes",
        "buenas tardes quiero pan",
        "¿hasta qué hora atienden?",
        "buenas tardes, estan abiertos hoy?",
    ],
)
def test_un_mensaje_con_otra_palabra_o_que_queda_vacio_no_es_saludo(text: str) -> None:
    """Pasaría contra `return False`. Sensibilidad verificada por mutación el 2026-12-23:

    - con `_GREETING.match` en lugar de `fullmatch`, fallan «hola, quiero 2 panes», «hola 2»,
      «holaaa», «buenas tardes quiero pan» y «buenas tardes, estan abiertos hoy?» con
      `AssertionError: assert not True`;
    - con `return not words or ...` (un texto vacío como saludo), fallan «👋», «!!» y «» con
      `AssertionError: assert not True`.
    """
    assert not is_greeting(text)


# (e) SC-002: ningún pedido del banco se toma por saludo (regresión)


@pytest.mark.parametrize(
    "texto",
    [caso.texto for caso in MENSAJES if caso.esperado],
    ids=[caso.id for caso in MENSAJES if caso.esperado],
)
def test_ningun_mensaje_con_pedido_del_banco_es_saludo(texto: str) -> None:
    """Pasaría contra `return False`. Sensibilidad verificada por mutación el 2026-12-23: con
    `_GREETING.match` en lugar de `fullmatch`, fallan R01, R02, R03, R04, R08, R10, A01, A02, A05
    y A07 con `AssertionError: assert not True` (por ejemplo, `where True = is_greeting('buenas
    tardes quisiera encargar dos tortas…')`).
    """
    assert not is_greeting(texto)
