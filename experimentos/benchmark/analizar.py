"""KPIs, estadística y gráficos del benchmark, a partir de los JSON de `docs/evaluaciones/benchmark/`.

    python experimentos/benchmark/analizar.py [--particion dev] [--usd-hora 0.10]

Corre en el host (solo lee archivos; necesita matplotlib). Deja `kpis-<particion>.json`, `tablas-<particion>.md`
y los PNG en `docs/evaluaciones/benchmark/graficos/`. `--usd-hora` es el costo de la VM: sin el dato real, la
estimación por defecto (US$ 0,10/h, una VM de 4 vCPU y 8 GB) queda anotada en la salida.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import statistics as st
from pathlib import Path

DIR = Path(__file__).resolve().parents[2] / "docs" / "evaluaciones" / "benchmark"
# Color por modelo, en orden fijo (paleta validada: docs de dataviz, slots 1-6). La variante va por la forma
MODELOS = ["haiku", "qwen3-1.7b", "qwen3-0.6b", "lfm2-700m", "lfm2-350m", "gemma3-270m"]
COLORES = dict(zip(MODELOS, ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17"], strict=True))
COLORES["clasificador-e5"] = "#6a4ce2"  # slot 7: la vía sin chat
NOMBRES = {"clasificador-e5": "Clasificador e5-small", "haiku": "Haiku 5.5", "qwen3-1.7b": "Qwen3 1.7B", "qwen3-0.6b": "Qwen3 0.6B", "lfm2-700m": "LFM2 700M",
           "lfm2-350m": "LFM2 350M", "gemma3-270m": "Gemma3 270M"}
TINTA, TINTA_2, GRILLA = "#1f1f1f", "#6b6b6b", "#e6e6e6"


def ic95(aciertos: list[bool], n_boot: int = 2000) -> tuple[float, float]:
    if not aciertos:
        return (0.0, 0.0)
    r = random.Random(0)
    medias = sorted(sum(r.choices(aciertos, k=len(aciertos))) / len(aciertos) for _ in range(n_boot))
    return medias[int(0.025 * n_boot)], medias[int(0.975 * n_boot) - 1]


def mcnemar(a: list[bool], b: list[bool]) -> dict:
    """Exacta (binomial), de dos colas, sobre los pares discordantes."""
    solo_a = sum(1 for x, y in zip(a, b, strict=True) if x and not y)
    solo_b = sum(1 for x, y in zip(a, b, strict=True) if y and not x)
    n = solo_a + solo_b
    p = 1.0 if n == 0 else min(1.0, 2 * sum(math.comb(n, k) for k in range(min(solo_a, solo_b) + 1)) / 2**n)
    return {"solo_haiku": solo_a, "solo_modelo": solo_b, "p": round(p, 4)}


def _p95(v: list[float]) -> float | None:
    v = sorted(v)
    return v[min(len(v) - 1, math.ceil(0.95 * len(v)) - 1)] if v else None


def _formato(llamadas: list[dict]) -> dict:
    est = [c for c in llamadas if c.get("valida") is not None and c.get("nodo") != "extraer" or
           (c.get("nodo") == "extraer" and "puntajes_top5" not in c and c.get("valida") is not None)]
    n = len(est)
    return {"llamadas": n,
            "parsea": round(sum(1 for c in est if c.get("parsea") is not False) / n, 3) if n else None,
            "valida": round(sum(1 for c in est if c.get("valida")) / n, 3) if n else None,
            "cortadas": sum(1 for c in llamadas if c.get("done_reason") == "length"),
            "caidas_500": sum(1 for c in llamadas if c.get("done_reason") == "error_500")}


def kpis_consulta(d: dict, usd_hora: float, juez: dict) -> dict:
    det = d["resultado"]["detalle"]
    ok = [bool(f["correcta"]) for f in det]
    con_busqueda = [f for f in det if f["busqueda_acierta"] or f["debe_derivar"]]
    seg = [f["segundos"] for f in det if f.get("segundos")]
    respondidas = [f for f in det if not f["derivada"]]
    local = d["config"] != "haiku"
    usd = (st.mean(seg) * usd_hora / 3600 if seg else None) if local else (
        sum(f["costo_usd"] or 0 for f in det) / len(det))
    puntos = [j for j in juez.values() if j["config"] == d["config"] and j["variante"] == d["variante"]]
    return {
        "config": d["config"], "variante": d["variante"], "extraer": d.get("extraer", "llm"),
        "parametros_b": d.get("parametros_b"), "n": len(det),
        "correctas": sum(ok), "tasa_correctas": round(sum(ok) / len(det), 3), "ic95": [round(x, 3) for x in ic95(ok)],
        "correctas_con_busqueda": sum(f["correcta"] for f in con_busqueda), "n_con_busqueda": len(con_busqueda),
        "responde_bien": sum(1 for f in det if not f["debe_derivar"] and f["correcta"]),
        "deriva_bien": sum(1 for f in det if f["debe_derivar"] and f["derivada"]),
        "derivaciones_de_mas": sum(1 for f in det if not f["debe_derivar"] and f["derivada"]),
        "derivaciones_de_menos": sum(1 for f in det if f["debe_derivar"] and not f["derivada"]),
        "responde_mal": sum(1 for f in det if not f["debe_derivar"] and not f["derivada"] and not f["correcta"]),
        "errores": sum(1 for f in det if f.get("error")),
        "segundos_mediana": round(st.median(seg), 2) if seg else None, "segundos_p95": _p95(seg),
        "palabras_mediana": st.median([f["palabras"] for f in respondidas]) if respondidas else None,
        "usd_por_consulta": usd, "usd_por_1000": round(usd * 1000, 3) if usd is not None else None,
        "formato": _formato(d["llamadas"]),
        "juez": {k: round(st.mean(j[k] for j in puntos), 2) for k in ("pertinencia", "fidelidad", "claridad",
                                                                       "coincide_referencia")} if puntos else None,
        "_ok": ok,
    }


def kpis_router(d: dict, usd_hora: float) -> dict:
    det = d["resultado"]["routers"]["modelo"]["detalle"]
    seg = [f["segundos"] for f in det if f.get("segundos")]
    seg_router = [c["segundos"] for f in det for c in f.get("llamadas", []) if c.get("nodo") == "router" and c.get("segundos")]
    local = d["config"] != "haiku"
    ok = [bool(f["acierta_intencion"]) for f in det]
    return {
        "config": d["config"], "variante": d["variante"], "parametros_b": d.get("parametros_b"), "n": len(det),
        "acierta_intencion": sum(ok), "ic95": [round(x, 3) for x in ic95(ok)],
        "intencion_directos": f"{sum(f['acierta_intencion'] for f in det if f['estilo'] == 'directo')}/"
                              f"{sum(1 for f in det if f['estilo'] == 'directo')}",
        "intencion_indirectos": f"{sum(f['acierta_intencion'] for f in det if f['estilo'] != 'directo')}/"
                                f"{sum(1 for f in det if f['estilo'] != 'directo')}",
        "acierta_resultado": sum(1 for f in det if f["acierta_resultado"]),
        "derivaciones_de_mas": sum(1 for f in det if f["derivacion_de_mas"]),
        "derivaciones_de_menos": sum(1 for f in det if f["derivacion_de_menos"]),
        "segundos_router_mediana": round(st.median(seg_router), 2) if seg_router else None,
        "segundos_router_p95": _p95(seg_router),
        "segundos_turno_mediana": round(st.median(seg), 2) if seg else None,
        "usd_por_mensaje": (st.mean(seg) * usd_hora / 3600 if seg else None) if local else
        sum(f["costo_usd"] or 0 for f in det) / len(det),
        "formato": _formato(d["llamadas"]), "_ok": ok,
    }


def _etiqueta(k: dict) -> str:
    v = k["variante"].replace("-reranker", "")
    via = " + reranker" if k.get("extraer") == "reranker" or "reranker" in k["variante"] else ""
    return f"{NOMBRES[k['config']]} · {v}{via}"


def _ejes(ax):
    ax.spines[["top", "right"]].set_visible(False)
    ax.spines[["left", "bottom"]].set_color(GRILLA)
    ax.tick_params(colors=TINTA_2, labelsize=9)
    ax.grid(axis="x", color=GRILLA, linewidth=0.8)
    ax.set_axisbelow(True)


def graficos(consulta: list[dict], router: list[dict], salida: Path, n_derivar: int) -> list[str]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update({"font.size": 10, "text.color": TINTA, "axes.labelcolor": TINTA_2,
                         "axes.titlesize": 12, "axes.titleweight": "bold", "axes.titlelocation": "left"})
    salida.mkdir(parents=True, exist_ok=True)
    hechos = []

    # 1. Correctas por configuración, con IC 95 %
    orden = sorted(consulta, key=lambda k: k["tasa_correctas"])
    fig, ax = plt.subplots(figsize=(8, 0.34 * len(orden) + 1.4))
    for i, k in enumerate(orden):
        lo, hi = k["ic95"]
        ax.barh(i, k["tasa_correctas"] * 100, height=0.62, color=COLORES[k["config"]], edgecolor="white", linewidth=2)
        ax.plot([lo * 100, hi * 100], [i, i], color=TINTA_2, linewidth=1.2)
        ax.text(hi * 100 + 1, i, f"{k['correctas']}/{k['n']}", va="center", fontsize=8.5, color=TINTA)
    piso = n_derivar / orden[0]["n"] * 100
    ax.axvline(piso, color=TINTA_2, linestyle=(0, (3, 3)), linewidth=1)
    ax.text(piso + 0.5, len(orden) - 0.4, "derivar todo", fontsize=8, color=TINTA_2)
    ax.set_yticks(range(len(orden)), [_etiqueta(k) for k in orden])
    ax.set_xlim(0, 100)
    ax.set_xlabel("% de consultas correctas (barra: IC 95 % por bootstrap)")
    ax.set_title("Consulta: correctas por modelo y variante")
    _ejes(ax)
    fig.tight_layout()
    fig.savefig(salida / "consulta-correctas.png", dpi=160)
    plt.close(fig)
    hechos.append("consulta-correctas.png")

    # 2. Calidad contra latencia (escala log): la frontera de lo que conviene
    fig, ax = plt.subplots(figsize=(8, 5))
    for k in consulta:
        if not k["segundos_mediana"]:
            continue
        reranker = "reranker" in k["variante"]
        ax.scatter(k["segundos_mediana"], k["tasa_correctas"] * 100, s=70, marker="^" if reranker else "o",
                   color=COLORES[k["config"]], edgecolor="white", linewidth=2, zorder=3)
    mejores = sorted(consulta, key=lambda k: -k["tasa_correctas"])[:5]
    # Los mejores quedan juntos: etiquetas escalonadas a izquierda y derecha para que no se pisen
    desplazamientos = [(8, 4), (8, 4), (8, 2), (-8, 10), (8, -12)]
    for k, (dx, dy) in zip(mejores, desplazamientos, strict=False):
        if k["segundos_mediana"]:
            ax.annotate(_etiqueta(k), (k["segundos_mediana"], k["tasa_correctas"] * 100), xytext=(dx, dy),
                        textcoords="offset points", fontsize=8, color=TINTA, ha="left" if dx > 0 else "right")
    ax.set_xscale("log")
    ax.set_xlabel("Segundos por consulta, mediana (escala log; locales en CPU, 4 hilos)")
    ax.set_ylabel("% correctas")
    ax.set_ylim(0, 100)
    ax.set_title("Consulta: calidad contra latencia")
    from matplotlib.lines import Line2D

    leyenda = [Line2D([], [], marker="o", linestyle="", color=COLORES[m], label=NOMBRES[m], markersize=8)
               for m in MODELOS if any(k["config"] == m for k in consulta)]
    leyenda += [Line2D([], [], marker="o", linestyle="", color=TINTA_2, label="extraer con chat", markersize=8),
                Line2D([], [], marker="^", linestyle="", color=TINTA_2, label="extraer con reranker", markersize=8)]
    ax.legend(handles=leyenda, frameon=False, fontsize=8, loc="upper left", bbox_to_anchor=(1, 1))
    _ejes(ax)
    ax.grid(axis="y", color=GRILLA, linewidth=0.8)
    fig.tight_layout()
    fig.savefig(salida / "consulta-calidad-latencia.png", dpi=160)
    plt.close(fig)
    hechos.append("consulta-calidad-latencia.png")

    # 3. Cómo termina cada consulta (apilado)
    partes = [("responde_bien", "responde bien", "#257de0"), ("deriva_bien", "deriva bien", "#00b894"),
              ("derivaciones_de_mas", "deriva de más", "#f2a600"), ("responde_mal", "responde mal", "#6a4ce2"),
              ("derivaciones_de_menos", "contesta lo que debía derivar", "#ec4647")]
    fig, ax = plt.subplots(figsize=(9, 0.34 * len(orden) + 1.8))
    for i, k in enumerate(orden):
        x = 0
        for campo, _, color in partes:
            ax.barh(i, k[campo], left=x, height=0.62, color=color, edgecolor="white", linewidth=2)
            x += k[campo]
    ax.set_yticks(range(len(orden)), [_etiqueta(k) for k in orden])
    ax.set_xlabel(f"Consultas (de las {consulta[0]['n']})")
    ax.set_title("Consulta: cómo termina cada pregunta")
    ax.legend([plt.Rectangle((0, 0), 1, 1, color=c) for _, _, c in partes], [n for _, n, _ in partes],
              frameon=False, fontsize=8, ncol=3, loc="upper center", bbox_to_anchor=(0.4, -0.12))
    _ejes(ax)
    fig.tight_layout()
    fig.savefig(salida / "consulta-derivacion.png", dpi=160)
    plt.close(fig)
    hechos.append("consulta-derivacion.png")

    # 4. Formato: JSON que parsea y que valida, por prompt contra forzada (solo llamadas de chat)
    con_formato = [k for k in consulta + router if k["config"] != "haiku" and k["formato"]["llamadas"]]
    if con_formato:
        filas = sorted(con_formato, key=lambda k: (MODELOS.index(k["config"]), k["variante"]))
        fig, ax = plt.subplots(figsize=(8, 0.34 * len(filas) + 1.4))
        for i, k in enumerate(filas):
            ax.barh(i, k["formato"]["parsea"] * 100, height=0.62, color="#b6d5f8", edgecolor="white", linewidth=2)
            ax.barh(i, k["formato"]["valida"] * 100, height=0.62, color=COLORES[k["config"]], edgecolor="white",
                    linewidth=2)
            ax.text(101, i, f"{k['formato']['valida'] * 100:.0f} %", va="center", fontsize=8.5)
        tarea = ["consulta" if k in consulta else "router" for k in filas]
        ax.set_yticks(range(len(filas)), [f"{_etiqueta(k)} ({t})" for k, t in zip(filas, tarea, strict=True)])
        ax.set_xlim(0, 112)
        ax.set_xlabel("% de llamadas: celeste = el JSON parsea; color = además valida con pydantic")
        ax.set_title("Formato de la salida estructurada")
        _ejes(ax)
        fig.tight_layout()
        fig.savefig(salida / "formato.png", dpi=160)
        plt.close(fig)
        hechos.append("formato.png")

    # 5. Router: acierto de intención
    if router:
        orden_r = sorted(router, key=lambda k: k["acierta_intencion"])
        fig, ax = plt.subplots(figsize=(8, 0.34 * len(orden_r) + 1.4))
        for i, k in enumerate(orden_r):
            ax.barh(i, k["acierta_intencion"], height=0.62, color=COLORES.get(k["config"], TINTA_2), edgecolor="white",
                    linewidth=2)
            seg = k["segundos_router_mediana"]
            ax.text(k["acierta_intencion"] + 0.2, i, f"{k['acierta_intencion']}/{k['n']}" + (f" · {seg} s" if seg else ""),
                    va="center", fontsize=8.5)
        ax.set_yticks(range(len(orden_r)), [_etiqueta(k) if k["config"] in NOMBRES else k["config"] for k in orden_r])
        ax.set_xlim(0, orden_r[0]["n"] + 4)
        ax.set_xlabel("Mensajes con la intención correcta (texto: aciertos · segundos del router, mediana)")
        ax.set_title("Router: acierto de intención")
        _ejes(ax)
        fig.tight_layout()
        fig.savefig(salida / "router-intencion.png", dpi=160)
        plt.close(fig)
        hechos.append("router-intencion.png")
    return hechos


def _tabla(filas: list[dict], columnas: list[tuple[str, str]]) -> str:
    def celda(v):
        if isinstance(v, float):
            return f"{v:.4f}" if v < 0.01 else f"{v:.2f}"
        return "—" if v is None else str(v)

    return "\n".join(["| " + " | ".join(t for t, _ in columnas) + " |", "|" + "---|" * len(columnas)] +
                     ["| " + " | ".join(celda(c(f) if callable(c) else f.get(c)) for _, c in columnas) + " |" for f in filas])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--particion", choices=["dev", "test"], default="dev")
    ap.add_argument("--usd-hora", type=float, default=0.10)
    ap.add_argument("--hardware", choices=["cpu", "gpu"], default="cpu", help="de dónde leer los modelos locales")
    args = ap.parse_args()
    sufijo = args.particion + ("-gpu" if args.hardware == "gpu" else "")
    # Haiku no depende del hardware: siempre sale de benchmark/; los locales en GPU, de benchmark/gpu/
    rutas = sorted(DIR.glob(f"haiku-*-{args.particion}.json")) + sorted(
        (DIR / "gpu").glob(f"*-{args.particion}.json") if args.hardware == "gpu" else
        (r for r in DIR.glob(f"*-{args.particion}.json") if not r.name.startswith("haiku-")))
    juez_ruta = DIR / f"juez-{args.particion}.json"
    juez = json.loads(juez_ruta.read_text(encoding="utf-8")) if juez_ruta.exists() else {}

    consulta, router = [], []
    for ruta in rutas:
        if ruta.name.startswith(("juez", "kpis")):
            continue
        d = json.loads(ruta.read_text(encoding="utf-8"))
        (consulta if d["tarea"] == "consulta" else router).append(
            kpis_consulta(d, args.usd_hora, juez) if d["tarea"] == "consulta" else kpis_router(d, args.usd_hora))

    # Vía sin chat del router: e5-small + regresión logística (sin_chat/router), latencia y RAM de la versión ONNX int8
    sin_chat = DIR.parents[2] / "experimentos" / "benchmark" / "sin_chat"
    clasif = sin_chat / "router" / f"resultados-onnx-{args.particion}.json"
    if not clasif.exists():
        clasif = sin_chat / "router" / f"resultados-{args.particion}.json"
    haiku_r = next((k for k in router if k["config"] == "haiku"), None)
    if clasif.exists() and haiku_r:
        c = json.loads(clasif.read_text(encoding="utf-8"))
        onnx = json.loads((sin_chat / "onnx" / "resultados.json").read_text(encoding="utf-8"))["router"]["onnx_int8"]
        d_h = json.loads((DIR / f"haiku-prompt-router-{args.particion}.json").read_text(encoding="utf-8"))
        det_h = d_h["resultado"]["routers"]["modelo"]["detalle"]
        malos = {e["id"] for e in c["errores"]}
        ok = [f["id"] not in malos for f in det_h]
        directos = [o for o, f in zip(ok, det_h, strict=True) if f["estilo"] == "directo"]
        otros = [o for o, f in zip(ok, det_h, strict=True) if f["estilo"] != "directo"]
        router.append({"config": "clasificador-e5", "variante": "onnx-int8", "parametros_b": 0.118, "n": c["n"],
                       "acierta_intencion": sum(ok), "ic95": [round(x, 3) for x in ic95(ok)],
                       "intencion_directos": f"{sum(directos)}/{len(directos)}",
                       "intencion_indirectos": f"{sum(otros)}/{len(otros)}",
                       "acierta_resultado": None, "derivaciones_de_mas": None, "derivaciones_de_menos": None,
                       "segundos_router_mediana": onnx["latencia_ms"]["p50"] / 1000,
                       "segundos_router_p95": onnx["latencia_ms"]["p95"] / 1000, "segundos_turno_mediana": None,
                       "ram_mb_pico": onnx["ram_mb"]["pico"], "usd_por_mensaje": None,
                       "formato": {"llamadas": 0, "parsea": None, "valida": None, "cortadas": 0, "caidas_500": 0},
                       "_ok": ok})

    for lista in (consulta, router):
        base = next((k for k in lista if k["config"] == "haiku"), None)
        for k in lista:
            k["mcnemar_vs_haiku"] = mcnemar(base["_ok"], k["_ok"]) if base and k is not base and len(base["_ok"]) == len(k["_ok"]) else None

    n_derivar = sum(1 for _ in [0])  # se recalcula abajo
    if consulta:
        d0 = json.loads(next(DIR.glob(f"*-consulta-{args.particion}.json")).read_text(encoding="utf-8"))
        n_derivar = sum(1 for f in d0["resultado"]["detalle"] if f["debe_derivar"])
    haiku = next((k for k in consulta if k["config"] == "haiku"), None)
    vm_mes = args.usd_hora * 730
    equilibrio = round(vm_mes / haiku["usd_por_consulta"]) if haiku and haiku["usd_por_consulta"] else None

    hechos = graficos(consulta, router, DIR / "graficos" if sufijo == "dev" else DIR / "graficos" / sufijo, n_derivar) if consulta or router else []
    for k in consulta + router:
        k.pop("_ok")
    salida = {"particion": args.particion, "hardware_locales": args.hardware, "usd_hora_vm": args.usd_hora, "usd_mes_vm": round(vm_mes, 2),
              "consultas_mes_equilibrio_vs_haiku": equilibrio, "n_deben_derivar": n_derivar,
              "consulta": consulta, "router": router, "graficos": hechos}
    (DIR / f"kpis-{sufijo}.json").write_text(json.dumps(salida, ensure_ascii=False, indent=1), encoding="utf-8")

    col_c = [("Modelo · variante", _etiqueta), ("Correctas", lambda k: f"{k['correctas']}/{k['n']}"),
             ("IC 95 %", lambda k: f"{k['ic95'][0] * 100:.0f}–{k['ic95'][1] * 100:.0f} %"),
             ("Con buena búsqueda", lambda k: f"{k['correctas_con_busqueda']}/{k['n_con_busqueda']}"),
             ("Deriva de más", "derivaciones_de_mas"), ("Deriva de menos", "derivaciones_de_menos"),
             ("JSON válido", lambda k: f"{k['formato']['valida'] * 100:.0f} %" if k["formato"]["valida"] is not None else "—"),
             ("s mediana", "segundos_mediana"), ("s p95", "segundos_p95"), ("Palabras", "palabras_mediana"),
             ("USD / 1000", "usd_por_1000"),
             ("McNemar p", lambda k: k["mcnemar_vs_haiku"]["p"] if k["mcnemar_vs_haiku"] else None)]
    col_r = [("Modelo · variante", lambda k: _etiqueta(k) if k["config"] in NOMBRES else k["config"]),
             ("Intención", lambda k: f"{k['acierta_intencion']}/{k['n']}"),
             ("Directos", "intencion_directos"), ("Indirectos", "intencion_indirectos"),
             ("Resultado", lambda k: f"{k['acierta_resultado']}/{k['n']}" if k["acierta_resultado"] is not None else None),
             ("Deriva de más", "derivaciones_de_mas"), ("Deriva de menos", "derivaciones_de_menos"),
             ("s router", "segundos_router_mediana"), ("s router p95", "segundos_router_p95"),
             ("McNemar p", lambda k: k["mcnemar_vs_haiku"]["p"] if k["mcnemar_vs_haiku"] else None)]
    md = [f"## Consulta ({sufijo})", "", _tabla(sorted(consulta, key=lambda k: -k["tasa_correctas"]), col_c), "",
          f"## Router ({sufijo})", "", _tabla(sorted(router, key=lambda k: -k["acierta_intencion"]), col_r), "",
          *(["Segundos y USD de los locales medidos en GPU: sirven para comparar calidad, no representan la VM.", ""]
            if args.hardware == "gpu" else []),
          f"VM: US$ {args.usd_hora}/h (US$ {vm_mes:.0f}/mes). Equilibrio contra Haiku: {equilibrio} consultas por mes."]
    (DIR / f"tablas-{sufijo}.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
