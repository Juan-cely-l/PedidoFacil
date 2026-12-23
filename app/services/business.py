"""El negocio sobre el que opera cada entrada mientras haya uno solo (PED-112, FR-015)."""


def provisional_business_id() -> int:
    """Negocio de la petición: el único lugar que conoce el negocio 1.

    Puente provisional mientras exista un solo negocio: la web, el bot y la siembra lo usan, y
    ninguna otra parte de `app/` repite el literal (lo vigila
    `tests/unit/test_business.py::test_solo_el_puente_conoce_el_negocio_1`). PED-114 lo
    reemplaza al resolver de dónde sale el negocio de cada petición (DA-1).
    """
    return 1
