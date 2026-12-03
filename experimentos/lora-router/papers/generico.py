"""Texto genérico en español para la imatrix de control: extractos de Wikipedia de temas ajenos a los consorcios, hasta
el largo (en caracteres) de la muestra de calibración del dominio.
    python experimentos/lora-router/papers/generico.py <muestra_del_dominio.txt> <salida.txt>"""
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

TEMAS = ["Fotosíntesis", "Sistema solar", "Ajedrez", "Imperio romano", "Volcán", "Ballena azul", "Música barroca",
         "Revolución francesa", "Café", "Teoría de la relatividad", "Selva amazónica", "Pintura impresionista",
         "Antiguo Egipto", "Tectónica de placas", "Historia del cine", "Abeja", "Matemática", "Océano Pacífico"]
n = len(Path(sys.argv[1]).read_text(encoding="utf-8"))
texto = ""
for tema in TEMAS:
    url = ("https://es.wikipedia.org/w/api.php?action=query&prop=extracts&explaintext=1&format=json&titles="
           + urllib.parse.quote(tema))
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "experimento-calibracion/1.0"})) as r:
        texto += next(iter(json.load(r)["query"]["pages"].values())).get("extract", "") + "\n\n"
    if len(texto) >= n:
        break
assert len(texto) >= n, f"faltan caracteres: {len(texto)} de {n}"
Path(sys.argv[2]).write_text(texto[:n], encoding="utf-8")
print(f"{n} caracteres de {TEMAS.index(tema) + 1} artículos")
