"""Catálogo de productos: reglas de dominio, tablas y datos de entrada."""

import re
import unicodedata
from enum import StrEnum

from pydantic import BaseModel, field_validator
from pydantic_core import PydanticCustomError
from sqlalchemy import CheckConstraint, ForeignKeyConstraint, Index, UniqueConstraint, text
from sqlmodel import Field, Relationship, SQLModel

MAX_PRICE = 100_000_000
NAME_MAX_LENGTH = 100
DESCRIPTION_MAX_LENGTH = 200
VARIANT_VALUE_MAX_LENGTH = 50

NAME_REQUIRED_MESSAGE = "El nombre es obligatorio"
NAME_TOO_LONG_MESSAGE = "El nombre admite máximo 100 caracteres"
DESCRIPTION_TOO_LONG_MESSAGE = "La descripción admite máximo 200 caracteres"
VARIANT_KIND_INVALID_MESSAGE = "Elige un tipo de variante válido"
VARIANT_VALUE_REQUIRED_MESSAGE = "El valor de la variante es obligatorio"
VARIANT_VALUE_TOO_LONG_MESSAGE = "El valor admite máximo 50 caracteres"

PRICE_INVALID_MESSAGE = "El precio debe ser un número entero mayor que cero"
PRICE_GROUPING_MESSAGE = (
    "Usa el punto solo para separar miles, por ejemplo 45.000; los pesos no llevan centavos"
)
PRICE_TOO_HIGH_MESSAGE = "El precio supera 100.000.000; revisa si hay un error de digitación"

_PLAIN_DIGITS = re.compile(r"[0-9]+")
# Miles agrupados de a tres con punto o espacio; \s incluye los espacios no separables.
_THOUSANDS_GROUPED = re.compile(r"[0-9]{1,3}(?:[.\s][0-9]{3})+")
_DIGITS_AND_SEPARATORS = re.compile(r"[0-9.\s]+")
_NON_DIGITS = re.compile(r"[^0-9]")

_COMBINING_TILDE = "̃"


def parse_price(raw: str) -> int:
    """Convierte el precio escrito en el formulario a pesos enteros.

    Admite «45000», «45.000» y «45 000». Un punto que no agrupa tres dígitos («45.00») se
    rechaza en lugar de interpretarse en silencio, y la coma nunca se acepta: los pesos no
    llevan centavos.
    """
    text = raw.strip()
    if not (_PLAIN_DIGITS.fullmatch(text) or _THOUSANDS_GROUPED.fullmatch(text)):
        if _DIGITS_AND_SEPARATORS.fullmatch(text) and any(char.isdigit() for char in text):
            raise PydanticCustomError("price_grouping", PRICE_GROUPING_MESSAGE)
        raise PydanticCustomError("price_invalid", PRICE_INVALID_MESSAGE)

    value = int(_NON_DIGITS.sub("", text))
    if value < 1:
        raise PydanticCustomError("price_invalid", PRICE_INVALID_MESSAGE)
    if value > MAX_PRICE:
        raise PydanticCustomError("price_too_high", PRICE_TOO_HIGH_MESSAGE)
    return value


def clean_text(text: str) -> str:
    """Recorta y colapsa los espacios internos, sin cambiar mayúsculas ni tildes."""
    return " ".join(text.split())


def normalize_key(text: str) -> str:
    """Clave para comparar nombres: sin mayúsculas, tildes ni espacios sobrantes.

    La ñ se conserva porque no es una tilde: cambia la palabra («Piña» ≠ «Pina»).
    """
    decomposed = unicodedata.normalize("NFD", clean_text(text).casefold())
    kept: list[str] = []
    for char in decomposed:
        is_enie_tilde = char == _COMBINING_TILDE and kept[-1:] == ["n"]
        if unicodedata.combining(char) and not is_enie_tilde:
            continue
        kept.append(char)
    return unicodedata.normalize("NFC", "".join(kept))


class Product(SQLModel, table=True):
    """Algo que vende el negocio, con su precio en pesos enteros."""

    __table_args__ = (
        CheckConstraint(f"price > 0 AND price <= {MAX_PRICE}", name="ck_product_price_range"),
        # RESTRICT: borrar los datos de un negocio debe ser deliberado (data-model.md).
        ForeignKeyConstraint(
            ["business_id"], ["business.id"], name="fk_product_business", ondelete="RESTRICT"
        ),
        # Destino de las llaves compuestas: variantes y líneas solo de este negocio (FR-003).
        UniqueConstraint("id", "business_id", name="uq_product_id_business"),
        # PED-118, parte B: solo una sección del mismo negocio. Sin ON DELETE SET NULL: al borrar
        # una sección, sus productos pasan a NULL por código (research R13).
        ForeignKeyConstraint(
            ["section_id", "business_id"],
            ["catalog_section.id", "catalog_section.business_id"],
            name="fk_product_section",
        ),
        # Solo entre activos y dentro de cada negocio (FR-004).
        Index(
            "ux_product_active_name",
            "business_id",
            "name_key",
            unique=True,
            sqlite_where=text("is_active"),
            postgresql_where=text("is_active"),
        ),
    )

    id: int | None = Field(default=None, primary_key=True)
    business_id: int
    name: str = Field(max_length=NAME_MAX_LENGTH)
    name_key: str = Field(max_length=NAME_MAX_LENGTH)
    description: str = Field(default="", max_length=DESCRIPTION_MAX_LENGTH)
    price: int
    tracks_inventory: bool = False
    is_active: bool = True
    # PED-118, parte B: la sección del catálogo; nula si el producto no tiene (FR-019).
    section_id: int | None = None

    variants: list["ProductVariant"] = Relationship(back_populates="product")


class ProductInput(BaseModel):
    """Datos del formulario de producto, ya validados (equivale a un DTO con Bean Validation)."""

    name: str
    description: str = ""
    price: int
    tracks_inventory: bool = False

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        name = clean_text(value)
        if not name:
            raise PydanticCustomError("name_required", NAME_REQUIRED_MESSAGE)
        if len(name) > NAME_MAX_LENGTH:
            raise PydanticCustomError("name_too_long", NAME_TOO_LONG_MESSAGE)
        return name

    @field_validator("description")
    @classmethod
    def _validate_description(cls, value: str) -> str:
        description = value.strip()
        if len(description) > DESCRIPTION_MAX_LENGTH:
            raise PydanticCustomError("description_too_long", DESCRIPTION_TOO_LONG_MESSAGE)
        return description

    @field_validator("price", mode="before")
    @classmethod
    def _validate_price(cls, value: object) -> int:
        return parse_price(str(value))


class VariantKind(StrEnum):
    """Tipos de variante admitidos (se guardan como texto en la base)."""

    SABOR = "sabor"
    PESO = "peso"
    COLOR = "color"
    MARCA = "marca"
    TAMANO = "tamano"

    @property
    def label(self) -> str:
        """Nombre para mostrar en la interfaz."""
        return _VARIANT_KIND_LABELS[self]


_VARIANT_KIND_LABELS = {
    VariantKind.SABOR: "Sabor",
    VariantKind.PESO: "Peso",
    VariantKind.COLOR: "Color",
    VariantKind.MARCA: "Marca",
    VariantKind.TAMANO: "Tamaño",
}
_VARIANT_KINDS_SQL = ", ".join(f"'{kind.value}'" for kind in VariantKind)


class ProductVariant(SQLModel, table=True):
    """Presentación de un producto (sabor, peso, color, marca o tamaño)."""

    __tablename__ = "product_variant"
    __table_args__ = (
        CheckConstraint(
            f"price IS NULL OR (price > 0 AND price <= {MAX_PRICE})",
            name="ck_variant_price_range",
        ),
        CheckConstraint(f"kind IN ({_VARIANT_KINDS_SQL})", name="ck_variant_kind"),
        ForeignKeyConstraint(
            ["business_id"], ["business.id"], name="fk_variant_business", ondelete="RESTRICT"
        ),
        # La variante es del mismo negocio que su producto: lo impone la base (FR-003).
        # RESTRICT: nunca hay borrado definitivo; un producto con variantes no se puede borrar.
        ForeignKeyConstraint(
            ["product_id", "business_id"],
            ["product.id", "product.business_id"],
            name="fk_variant_product_business",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("id", "business_id", name="uq_variant_id_business"),
        # Solo entre activas: una variante desactivada puede repetirse.
        Index(
            "ux_variant_active_kind_value",
            "product_id",
            "kind",
            "value_key",
            unique=True,
            sqlite_where=text("is_active"),
            postgresql_where=text("is_active"),
        ),
    )

    id: int | None = Field(default=None, primary_key=True)
    business_id: int
    product_id: int = Field(index=True)
    kind: str = Field(max_length=10)
    value: str = Field(max_length=VARIANT_VALUE_MAX_LENGTH)
    value_key: str = Field(max_length=VARIANT_VALUE_MAX_LENGTH)
    # None: usa el precio vigente del producto.
    price: int | None = None
    is_active: bool = True

    product: Product | None = Relationship(back_populates="variants")

    @property
    def label(self) -> str:
        """Tipo y valor para mostrar: «Peso: 500 g»."""
        return f"{VariantKind(self.kind).label}: {self.value}"


class VariantInput(BaseModel):
    """Datos del formulario de variante, ya validados."""

    kind: VariantKind
    value: str
    price: int | None = None

    @field_validator("kind", mode="before")
    @classmethod
    def _validate_kind(cls, value: object) -> VariantKind:
        try:
            return VariantKind(str(value))
        except ValueError:
            raise PydanticCustomError("variant_kind", VARIANT_KIND_INVALID_MESSAGE) from None

    @field_validator("value")
    @classmethod
    def _validate_value(cls, value: str) -> str:
        cleaned = clean_text(value)
        if not cleaned:
            raise PydanticCustomError("variant_value_required", VARIANT_VALUE_REQUIRED_MESSAGE)
        if len(cleaned) > VARIANT_VALUE_MAX_LENGTH:
            raise PydanticCustomError("variant_value_too_long", VARIANT_VALUE_TOO_LONG_MESSAGE)
        return cleaned

    @field_validator("price", mode="before")
    @classmethod
    def _validate_price(cls, value: object) -> int | None:
        """Vacío significa «usa el precio del producto»; si no, las reglas de siempre."""
        text_value = "" if value is None else str(value)
        if not text_value.strip():
            return None
        return parse_price(text_value)


class QuotableItem(BaseModel):
    """Algo que se puede cotizar, con su precio efectivo en pesos."""

    product_id: int
    variant_id: int | None
    label: str
    unit_price: int


def item_key(item: QuotableItem) -> str:
    """Referencia de un ítem: «producto» o «producto:variante».

    La usan la línea manual del dueño (`LineInput.item`) y la selección del catálogo (PED-118).
    """
    return (
        f"{item.product_id}" if item.variant_id is None else f"{item.product_id}:{item.variant_id}"
    )
