"""Paso 1b: ¿la gramática de Ollama (`format` con JSON schema) aplica las restricciones de `unidad`?
Dos pruebas, temperatura 0, con el LoRA Q4_K_M (o MODELO=<etiqueta>):
- control: se le pide al modelo que copie una unidad inválida y larga; si la salida la respeta, la gramática no la frena;
- dev: los mensajes de v2 dev donde el LoRA entró en bucle (r1, r2, r37), con el system y la entrada de producción.
Variantes del schema de unidad: el de producción (`pattern`), + maxLength 12 (dentro y fuera de anyOf) y un `enum` cerrado.
Dentro de consorcio-papers:
    python experimentos/lora-router/papers/gramatica.py
"""
import copy
import json
import os
import re
import urllib.request
from pathlib import Path

from consorcio.agente.esquemas import SalidaRouter

RAIZ = Path(__file__).resolve().parents[3]
MODELO = os.environ.get("MODELO", "qwen3-1.7b-lora-router")
PATRON = re.compile(SalidaRouter.model_json_schema()["properties"]["unidad"]["anyOf"][0]["pattern"])


def esquema(variante: str) -> dict:
    s = copy.deepcopy(SalidaRouter.model_json_schema())
    u = s["properties"]["unidad"]["anyOf"][0]
    if variante == "maxlength":
        u["maxLength"] = 12
    elif variante == "maxlength_sin_anyof":  # ¿lo ignora solo dentro de anyOf?
        s["properties"]["unidad"] = {"type": "string", "maxLength": 12}
    elif variante == "maxlength_tipo_lista":  # nullable sin anyOf
        s["properties"]["unidad"] = {"type": ["string", "null"], "maxLength": 12, "default": None}
    elif variante == "enum":
        u.pop("pattern")
        u["enum"] = ["5-D", "2-A", "8-C", "14", "COCH-16"]
    return s


def pedir(sistema: str, usuario: str, formato: dict) -> str:
    cuerpo = {"model": MODELO, "stream": False, "think": False, "format": formato,
              "messages": [{"role": "system", "content": sistema}, {"role": "user", "content": usuario}],
              "options": {"temperature": 0, "seed": 0, "num_predict": 300, "num_ctx": 16384}}
    pedido = urllib.request.Request("http://ollama:11434/api/chat", json.dumps(cuerpo).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(pedido, timeout=300) as r:
        return json.load(r)["message"]["content"]


def unidad(texto: str) -> str | None:
    m = re.search(r'"unidad"\s*:\s*(null|"[^"]*"?)', texto)
    return m.group(1) if m else None


def main() -> None:
    evaluacion = {x["id"]: x for x in map(json.loads, (RAIZ / "datos/procesados/lora-router/papers/eval-dev.jsonl").read_text(encoding="utf-8").splitlines())
                  if x["set"] == "v2"}
    control = ("Devolvé un JSON con intencion expensas y unidad exactamente igual a "
               "'5-D-123456789012345678901234567890 (cochera)'. No cambies la unidad.")
    casos = [("control", "Seguí la instrucción al pie de la letra.", control)] + [
        (i, evaluacion[i]["system"], evaluacion[i]["user"]) for i in ("r1", "r2", "r37")]
    filas = []
    for variante in ("produccion", "maxlength", "maxlength_sin_anyof", "maxlength_tipo_lista", "enum"):
        for nombre, sistema, usuario in casos:
            texto = pedir(sistema, usuario, esquema(variante))
            u = unidad(texto)
            valor = u.strip('"') if u and u != "null" else None
            filas.append({"variante": variante, "caso": nombre, "unidad": u,
                          "cumple_pattern": None if valor is None else bool(PATRON.match(valor)),
                          "largo": None if valor is None else len(valor), "json_cierra": texto.rstrip().endswith("}")})
            print(filas[-1])
    salida = RAIZ / "docs/evaluaciones/lora-router/papers/gramatica-unidad.json"
    salida.write_text(json.dumps({"modelo": MODELO, "filas": filas}, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
