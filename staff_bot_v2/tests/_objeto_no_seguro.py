# -*- coding: utf-8 -*-
"""Clase de prueba para test_durabilidad_postgres.py, NO para produccion.

Tiene que vivir en su propio modulo, importable por nombre (`staff_bot_v2.tests
._objeto_no_seguro`), porque asi es como el hueco real funciona: el deserializador
de LangGraph hace `importlib.import_module(modulo)` + `getattr(clase)(*args)` con
el modulo/clase que vengan EN el checkpoint guardado, no una lista fija de tipos
peligrosos. Cualquier clase importable del proceso sirve para probar el mismo
mecanismo -- esta es inofensiva a proposito (solo anota que la construyeron),
pero standin de una que no lo fuera. Es dataclass porque asi es como
`_msgpack_default` (jsonplus.py linea 489) decide que un objeto arbitrario se
puede reconstruir por modulo+clase+kwargs -- no cualquier objeto Python, solo
dataclasses, NamedTuple, Pydantic, etc.
"""
from dataclasses import dataclass

construcciones = []


@dataclass
class ObjetoNoSeguro:
    marca: str = "reconstruido"

    def __post_init__(self):
        construcciones.append(self.marca)
