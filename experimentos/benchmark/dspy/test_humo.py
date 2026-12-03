"""Humo de nodo.cargar: un programa del router, un mensaje, sale un SalidaRouter válido.

    MSYS_NO_PATHCONV=1 docker compose -p iaa exec -T -e ANTHROPIC_API_KEY app \
        /tmp/dspy/bin/python experimentos/benchmark/dspy/test_humo.py [programa.json]
"""
import sys

import comun
from nodo import cargar

from consorcio.agente.esquemas import SalidaRouter
from consorcio.agente.grafo import _entrada_router

ruta = sys.argv[1] if len(sys.argv) > 1 else comun.ruta_programa("router", "haiku", "base")
llamar = cargar(ruta)
salida = llamar(_entrada_router({"entrada": "¿Cuánto pagué de expensas en agosto?"}))
assert isinstance(salida, SalidaRouter), type(salida)
assert salida.intencion == "expensas", salida
print("ok", salida.model_dump(exclude_none=True))
