"""El negocio sobre el que opera cada entrada mientras haya uno solo (PED-112, FR-015)."""


def provisional_business_id() -> int:
    """Negocio de la petición: el único lugar que conoce el negocio 1.

    Puente provisional mientras exista un solo negocio; PED-114 lo reemplaza al resolver de
    dónde sale el negocio de cada petición (DA-1). Esqueleto del rojo.
    """
    raise NotImplementedError
