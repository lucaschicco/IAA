"""`extraer` sin modelo de chat: un cross-encoder elige frases literales de las páginas (vía sin chat del plan).

Recibe el mismo texto que el `extraer` del modelo (pregunta + fuentes armadas por `armar_contexto`), lo parte
en frases y devuelve un `CitasExtraidas`. Como las citas son recortes del texto original, el verificador las
acepta siempre: lo que se mide es si son las frases que responden.
"""
from __future__ import annotations

import os
import re
import time

MODELO = os.environ.get("BENCH_RERANKER", "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1")
UMBRAL = float(os.environ.get("BENCH_UMBRAL", "0"))  # logit del cross-encoder; se ajusta solo con dev
MIN, MAX = 20, 300  # el verificador pide 15 caracteres normalizados; el schema, hasta 300

_FUENTE = re.compile(r"^\[Fuente (\d+)\]")
_PAGINA = re.compile(r"=== Página (\d+) ===\n")
_CORTE = re.compile(r"(?<=[.;:])\s+|\n\s*\n")
_modelo = None


def _cargar():
    global _modelo
    if _modelo is None and os.environ.get("BENCH_RERANKER_ONNX") == "1":
        import sys
        from pathlib import Path
        from types import SimpleNamespace

        sys.path.insert(0, str(Path(__file__).parent / "sin_chat" / "onnx"))
        import reranker_onnx  # int8 por canal, sin torch; devuelve el mismo logit que CrossEncoder.predict

        _modelo = SimpleNamespace(predict=lambda pares, batch_size=32: reranker_onnx.puntuar(pares))
    if _modelo is None:
        from sentence_transformers import CrossEncoder

        _modelo = CrossEncoder(MODELO, device="cpu")
    return _modelo


def _trozos(texto: str) -> list[str]:
    """Frases contiguas del texto; las largas se parten por palabras para no pasar de MAX."""
    salida = []
    for frase in _CORTE.split(texto):
        frase = " ".join(frase.split())  # `normalizar` colapsa los espacios: la cita sigue verificando
        while len(frase) > MAX:
            corte = frase.rfind(" ", 0, MAX)
            corte = corte if corte > MIN else MAX
            salida.append(frase[:corte])
            frase = frase[corte:].lstrip()
        if len(frase) >= MIN:
            salida.append(frase)
    return salida


def candidatos(usuario: str) -> tuple[str, list[dict]]:
    pregunta = usuario.split("\n\nFuentes:\n\n", 1)[0].removeprefix("Pregunta del vecino: ").strip()
    cuerpo = usuario.split("\n\nFuentes:\n\n", 1)[-1]
    filas = []
    for bloque in cuerpo.split("\n\n----------\n\n"):
        m = _FUENTE.match(bloque)
        if not m or "Texto de las páginas:\n" not in bloque:
            continue
        paginas = _PAGINA.split(bloque.split("Texto de las páginas:\n", 1)[1])
        # split con un grupo: ["", n1, texto1, n2, texto2, ...]
        for numero, texto in zip(paginas[1::2], paginas[2::2], strict=False):
            for t in _trozos(texto):
                filas.append({"fuente": int(m[1]), "pagina": int(numero), "cita": t})
    return pregunta, filas


def extraer(usuario: str):
    from consorcio.consulta.esquemas import MAX_CITAS, CitasExtraidas, CitaTextual

    pregunta, filas = candidatos(usuario)
    t0 = time.perf_counter()
    if not filas:
        return CitasExtraidas(puede_responder=False, citas=[], falta="sin texto en las fuentes"), 0.0, []
    puntajes = _cargar().predict([(pregunta, f["cita"]) for f in filas], batch_size=32)
    orden = sorted(zip(puntajes, filas, strict=True), key=lambda x: -x[0])
    elegidas = [f for p, f in orden[:MAX_CITAS] if p >= UMBRAL]
    salida = CitasExtraidas(puede_responder=bool(elegidas), citas=[CitaTextual(**f) for f in elegidas],
                            falta=None if elegidas else "ninguna frase supera el umbral del reranker")
    return salida, time.perf_counter() - t0, [round(float(p), 3) for p, _ in orden[:5]]


if __name__ == "__main__":  # autocomprobación del corte, sin modelo
    u = ("Pregunta del vecino: ¿Puedo tener un perro?\n\nFuentes:\n\n[Fuente 1] Documento: R (reglamento, fecha x)\n"
         "Sección: s · tema: t\nResumen de la sección (orientativo, no citar): r\nTexto de las páginas:\n"
         "=== Página 4 ===\nArtículo 1. Se prohíbe tener animales en las unidades. Otra frase bastante larga acá.\n\n"
         "----------\n\n[Fuente 2] Documento: A\nTexto de las páginas:\n=== Página 9 ===\nCorto.")
    p, f = candidatos(u)
    assert p == "¿Puedo tener un perro?", p
    assert {"fuente": 1, "pagina": 4, "cita": "Se prohíbe tener animales en las unidades."} in f, f
    assert all(x["fuente"] != 2 for x in f), "las frases de menos de MIN caracteres se descartan"
    assert all(len(x["cita"]) <= MAX for x in _trozos("palabra " * 200) for x in [{"cita": x}])
    print("ok", len(f))
