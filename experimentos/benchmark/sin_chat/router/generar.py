"""Genera datos_sinteticos.csv con claude-haiku-5-5 (prompt en prompt_generacion.md).

Uso: python generar.py   (lee ANTHROPIC_API_KEY del .env del repo; no la escribe en ningún lado)
"""
import csv
import json
import re
import sys
import urllib.request
from pathlib import Path

AQUI = Path(__file__).resolve().parent
REPO = AQUI.parents[3]
MODELO = "claude-haiku-5-5"
PRECIO = (0.10, 0.50)  # USD por millón de tokens de entrada y salida, según src/consorcio/config.py
TOPE_USD = 2.0
N = 17
# Mismo orden que src/consorcio/agente/esquemas.py::Intencion
INTENCIONES = ("reglamento", "expensas", "documentos", "reclamo", "derivar", "fuera_de_alcance")

DEFINICIONES = """- `reglamento`: qué dicen el reglamento, las actas u otros documentos del consorcio. Un importe que no es de la liquidación mensual (un presupuesto, el costo de una obra, una cotización, una cuota extraordinaria aprobada en asamblea) es `reglamento`.
- `expensas`: la liquidación de un mes, importes, rubros, gastos, vencimientos o lo que paga cada unidad. "La liquidación de un mes" es `expensas`, no `documentos`.
- `documentos`: solo cuando pide la lista de documentos cargados.
- `reclamo`: el vecino informa un problema para que la administración lo resuelva (una rotura, una pérdida, una molestia) y quiere dejarlo registrado. Incluye las molestias entre vecinos (ruidos, olores, mascotas ajenas), aunque no diga "reclamo".
- `derivar`: pide hablar con una persona, o necesita algo que solo puede resolver la administración (un trámite, un certificado, un acuerdo de pago).
- `fuera_de_alcance`: nada que ver con el consorcio, y también un saludo o un agradecimiento sin pedido.
- Ante la duda entre `reglamento` y `derivar`, es `reglamento`."""

ESTILOS = {
    "directo": "El mensaje dice claramente lo que pide, con las palabras más esperables para esa intención.",
    "indirecto": "El mensaje pide lo mismo sin usar las palabras obvias (por ejemplo, un reclamo que solo cuenta el problema sin decir \"reclamo\", o una pregunta de expensas que no dice \"expensas\").",
    "ambiguo": "El mensaje está en el borde con otra intención o es poco claro, pero según las definiciones de arriba corresponde a `{intencion}`.",
}

SISTEMA = "Generás datos sintéticos para entrenar un clasificador de intenciones. Respondés solo con un arreglo JSON de strings, sin texto alrededor."


def usuario(intencion: str, estilo: str) -> str:
    md = (AQUI / "prompt_generacion.md").read_text(encoding="utf-8")
    plantilla = re.search(r"## User\s+```\n(.*?)\n```", md, re.S).group(1)
    return plantilla.format(n=N, intencion=intencion, definiciones=DEFINICIONES, estilo=estilo,
                            descripcion_estilo=ESTILOS[estilo].format(intencion=intencion))


def clave() -> str:
    for linea in (REPO / ".env").read_text(encoding="utf-8").splitlines():
        if linea.startswith("ANTHROPIC_API_KEY="):
            return linea.split("=", 1)[1].strip().strip('"')
    sys.exit("Falta ANTHROPIC_API_KEY en el .env del repo")


def pedir(k: str, texto: str) -> tuple[list[str], dict]:
    body = {"model": MODELO, "max_tokens": 3000, "temperature": 1, "system": SISTEMA,
            "messages": [{"role": "user", "content": texto}]}
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", json.dumps(body).encode(),
                                 {"content-type": "application/json", "x-api-key": k, "anthropic-version": "2023-06-01"})
    r = json.load(urllib.request.urlopen(req, timeout=180))
    # La respuesta puede traer bloques que no son de texto (p. ej. thinking) antes del texto.
    txt = next(b["text"] for b in r["content"] if b.get("type") == "text").strip()
    txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt)
    return [m.strip() for m in json.loads(txt) if isinstance(m, str) and m.strip()], r["usage"]


def main() -> None:
    k, filas, usd = clave(), [], 0.0
    for intencion in INTENCIONES:
        for estilo in ESTILOS:
            if usd >= TOPE_USD:
                sys.exit(f"Tope de US$ {TOPE_USD} alcanzado")
            mensajes, uso = pedir(k, usuario(intencion, estilo))
            usd += (uso["input_tokens"] * PRECIO[0] + uso["output_tokens"] * PRECIO[1]) / 1e6
            filas += [{"mensaje": m, "intencion": intencion, "estilo": estilo} for m in mensajes]
            print(f"{intencion:17} {estilo:9} {len(mensajes):3}  acumulado US$ {usd:.4f}", flush=True)
    vistos, unicos = set(), []
    for f in filas:  # quita repetidos exactos (sin mayúsculas ni espacios)
        clave_txt = " ".join(f["mensaje"].lower().split())
        if clave_txt not in vistos:
            vistos.add(clave_txt)
            unicos.append(f)
    with open(AQUI / "datos_sinteticos_crudos.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, ["mensaje", "intencion", "estilo"])
        w.writeheader()
        w.writerows(unicos)
    (AQUI / "generacion.json").write_text(json.dumps({"modelo": MODELO, "mensajes": len(unicos), "usd": round(usd, 4)}, indent=1))
    print(f"{len(unicos)} mensajes, US$ {usd:.4f}")


if __name__ == "__main__":
    main()
