"""Entradas de dev (v2 y real) para evaluar los modelos de Hugging Face fuera de `atender` (paso 2b).
System y user exactos de producción con Ollama. El historial de los mensajes con conversación es el de la corrida de
Haiku de ese set (mensaje del vecino y respuesta), el mismo para todos los modelos. Dentro de consorcio-papers:
    python experimentos/lora-router/papers/prompts_eval.py     # deja datos/procesados/lora-router/papers/eval-dev.jsonl
"""
import csv
import json
import sys
from pathlib import Path

from consorcio.agente.grafo import _entrada_router
from consorcio.config import Config

RAIZ = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(RAIZ / "experimentos" / "lora-router" / "entrenar"))
from humo import sistema_de_produccion  # noqa: E402

EV = RAIZ / "docs" / "evaluaciones"
SETS = {"v2": ("mensajes_router_v2.csv", EV / "lora-router" / "haiku-prompt-router-dev.json"),
        "real": ("mensajes_agente.csv", EV / "benchmark" / "haiku-prompt-router-dev.json")}

sistema = sistema_de_produccion()
memoria = Config().memoria_mensajes
salida = []
for set_, (csv_, corrida) in SETS.items():
    respuesta = {str(f["id"]): f["respuesta"] for f in
                 json.loads(corrida.read_text(encoding="utf-8"))["resultado"]["routers"]["modelo"]["detalle"]}
    with open(RAIZ / "datos" / "evaluacion" / csv_, encoding="utf-8") as fh:
        filas = [f for f in csv.DictReader(fh) if f["particion"] == "dev"]
    historial: dict[str, list[dict]] = {}
    for f in filas:
        clave = f["conversacion"].strip()
        previo = historial.get(clave, []) if clave else []
        estado = {"_historial": previo[-memoria:], "entrada": f["mensaje"]}
        salida.append({"set": set_, "id": f["id"], "esperada": f["intencion_esperada"], "con_historial": bool(previo),
                       "system": sistema, "user": _entrada_router(estado)})
        if clave:
            historial[clave] = previo + [{"rol": "usuario", "texto": f["mensaje"]},
                                         {"rol": "asistente", "texto": respuesta[f["id"]] or ""}]
ruta = RAIZ / "datos" / "procesados" / "lora-router" / "papers" / "eval-dev.jsonl"
ruta.parent.mkdir(parents=True, exist_ok=True)
ruta.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in salida), encoding="utf-8")
print(ruta, len(salida))
