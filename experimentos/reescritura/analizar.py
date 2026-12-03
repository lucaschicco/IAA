"""Umbral (dev del baseline), métricas en test por variante, tabla Markdown y gráfico. Lee resultados/*.json.

    python experimentos/reescritura/analizar.py
"""
from __future__ import annotations

import json
import statistics as st
from pathlib import Path

DIR = Path(__file__).parent / "resultados"
VARIANTES = ["haiku-sinonimos", "haiku-pseudodoc", "qwen-sinonimos", "qwen-pseudodoc"]


def filas(nombre: str) -> dict[str, dict]:
    return {f["id"]: f for f in json.loads((DIR / f"{nombre}.json").read_text(encoding="utf-8"))["filas"]}


def umbral(base: dict[str, dict]) -> float:
    """Punto medio entre la media del top-1 de los aciertos y la de los fallos, en las preguntas de dev que debían
    responderse y llegaron a la consulta."""
    dev = [f for f in base.values() if f["particion"] == "dev" and f["debe"] == "responder" and f["top1"] is not None]
    return (st.mean(f["top1"] for f in dev if f["acierto"]) + st.mean(f["top1"] for f in dev if not f["acierto"])) / 2


def metricas(base: dict[str, dict], var: dict[str, dict]) -> dict:
    ids = list(var)
    resp = [i for i in ids if var[i]["debe"] == "responder"]
    der = [i for i in ids if var[i]["debe"] == "derivar"]
    consultas = [i for i in ids if var[i]["top1"] is not None]
    reescritas = [i for i in consultas if var[i]["reescrita"]]
    return {
        "aciertos": sum(var[i]["acierto"] for i in ids),
        "recuperadas": sum(not base[i]["respondida"] and var[i]["acierto"] for i in resp),
        "nuevas_incorrectas": sum(var[i]["respondida"] and not var[i]["acierto"] and not base[i]["respondida"]
                                  for i in resp),
        "rotas": sum(base[i]["acierto"] and not var[i]["acierto"] for i in resp),
        "derivar_responde": sum(var[i]["respondida"] for i in der),
        "pct_reescribe": 100 * len(reescritas) / len(consultas) if consultas else 0,
        "seg_mediana": st.median(var[i]["segundos"] for i in ids),
        "seg_reescribir": st.mean(var[i]["reescribir_seg"] for i in reescritas) if reescritas else 0,
    }


def main() -> None:
    base = filas("baseline")
    u = umbral(base)
    test = {i: f for i, f in base.items() if f["particion"] == "test"}
    resultados = {"baseline": metricas(test, test)}
    for v in VARIANTES:
        if (DIR / f"{v}.json").exists():
            resultados[v] = metricas(test, filas(v))
    n_resp = sum(f["debe"] == "responder" for f in test.values())
    print(f"umbral (dev) = {u:.3f}; test: {n_resp} a responder, {len(test) - n_resp} a derivar\n")
    print(f"| Variante | Aciertos /{len(test)} | Derivaciones recuperadas | Nuevas incorrectas | Aciertos perdidos | "
          f"Debían derivar y responden /{len(test) - n_resp} | % consultas que reescriben | Mediana s/turno | s de la reescritura |")
    print("|---|---|---|---|---|---|---|---|---|")
    for v, m in resultados.items():
        print(f"| {v} | {m['aciertos']} | {m['recuperadas']} | {m['nuevas_incorrectas']} | {m['rotas']} | "
              f"{m['derivar_responde']} | {m['pct_reescribe']:.0f} % | {m['seg_mediana']:.1f} | {m['seg_reescribir']:.1f} |")
    (DIR / "resumen.json").write_text(json.dumps({"umbral": u, "metricas": resultados}, indent=1), encoding="utf-8")
    grafico(resultados, len(test), len(test) - n_resp)


def grafico(resultados: dict, n: int, n_der: int) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    nombres = list(resultados)
    fig, ax = plt.subplots(figsize=(8, 3.6))
    x = range(len(nombres))
    ax.bar([i - 0.2 for i in x], [resultados[n]["aciertos"] for n in nombres], 0.4, label=f"Aciertos (de {n})", color="#2a6f97")
    ax.bar([i + 0.2 for i in x], [resultados[n]["derivar_responde"] for n in nombres], 0.4,
           label=f"Debían derivar y responden (de {n_der})", color="#c8553d")
    ax.set_xticks(list(x), nombres, fontsize=9)
    ax.set_ylabel("preguntas de test")
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(frameon=False, fontsize=9)
    fig.tight_layout()
    fig.savefig(Path(__file__).parents[2] / "docs" / "evaluaciones" / "2026-12-03-reescritura-condicional.png", dpi=120)


if __name__ == "__main__":
    main()
