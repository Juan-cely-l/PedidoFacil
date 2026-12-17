"""Dependencias de FastAPI que comparten varios routers.

Aquí y no en un router, para que los routers dependan de servicios y no unos de otros
(routers → services → repositories). Es el equivalente de un bean compartido en Spring.
"""

from typing import Annotated

from fastapi import Depends, Request
from pydantic_ai import Agent

from app.services.business import provisional_business_id
from app.services.quote_ai import QuoteExtraction

QuoteExtractor = Agent[None, QuoteExtraction]

# El negocio de la petición web. Hoy envuelve el puente provisional; PED-114 decide de dónde
# sale en cada entrada (DA-1) y reemplaza el puente, no esta dependencia.
BusinessIdDep = Annotated[int, Depends(provisional_business_id)]


def get_quote_extractor(request: Request) -> QuoteExtractor | None:
    """Dependencia: el agente construido al arrancar (`app.state`), o `None` sin IA."""
    extractor: QuoteExtractor | None = request.app.state.quote_extractor
    return extractor
