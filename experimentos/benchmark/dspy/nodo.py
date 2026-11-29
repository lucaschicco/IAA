"""Carga un programa compilado y lo deja como la llamada del nodo en producción.

    from nodo import cargar
    llamar = cargar("experimentos/benchmark/dspy/programas/router-haiku-bootstrap.json")
    salida = llamar(usuario)   # usuario: el mismo string que recibe invocar_estructurado; devuelve SalidaRouter

El modelo sale del archivo (`modelo`); `lm=` lo reemplaza (por ejemplo, para correr un programa en otro modelo).
"""
from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel

import comun
import dspy


def cargar(ruta: str | Path, lm: dspy.LM | None = None) -> Callable[[str], BaseModel]:
    datos = json.loads(Path(ruta).read_text(encoding="utf-8"))
    prog = comun.programa(datos["nodo"])
    prog.load_state(datos["estado"])
    lm = lm or comun.crear_lm(datos["modelo"])
    esquema = comun.NODOS[datos["nodo"]][0]

    def llamar(usuario: str) -> BaseModel:
        with dspy.context(lm=lm, adapter=comun.ADAPTADOR):
            return esquema.model_validate(prog(entrada=usuario).salida.model_dump())

    return llamar
