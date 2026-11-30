"""Análisis de los pasos 1 y 3 sobre las corridas del router ya hechas (no llama a ningún modelo). Solo dev.
Dentro de consorcio-papers (necesita scipy):
    python experimentos/lora-router/papers/analizar.py formato     # 1a/1b/1c: JSON válido y contenido, por set
    python experimentos/lora-router/papers/analizar.py cp          # 1d: Clopper-Pearson del error de e5
    python experimentos/lora-router/papers/analizar.py rescate     # 3: rescates y daños local → Haiku
    python experimentos/lora-router/papers/analizar.py prueba
Deja los números en docs/evaluaciones/lora-router/papers/.
"""
from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
EV = RAIZ / "docs" / "evaluaciones"
SALIDA = EV / "lora-router" / "papers"
# set → carpeta de las corridas. "real" = mensajes_agente.csv (benchmark), "v2" = mensajes_router_v2.csv (sintético)
SETS = {"real": EV / "benchmark", "v2": EV / "lora-router"}
SOLAS = {"reglamento", "documentos", "fuera_de_alcance"}
_INTENCION = re.compile(r'"intencion"\s*:\s*"([a-z_]+)"')


CON_SOLICITUD = {"derivada", "reclamo_pendiente"}


def _detalle(ruta: Path) -> list[dict]:
    """Detalle por mensaje, vuelto a puntuar contra el CSV de hoy: los JSON guardan la puntuación de cuando se
    corrieron, y la revisión del set v2 (b6601e8) cambió r36 de reclamo a derivar."""
    det = json.loads(ruta.read_text(encoding="utf-8"))["resultado"]["routers"]["modelo"]["detalle"]
    filas = _filas_csv("v2" if "lora-router" in ruta.parts else "real")
    salida = []
    for f in det:
        e = filas[str(f["id"])]
        esperaba = e["resultado_esperado"] in CON_SOLICITUD
        # Vale porque ningún mensaje de dev cambió entre esperar y no esperar solicitud (r36: reclamo → derivar)
        con_solicitud = f["derivacion_de_mas"] or (esperaba and not f["derivacion_de_menos"])
        salida.append(dict(f, acierta_intencion=f.get("intencion") == e["intencion_esperada"],
                           acierta_resultado=f.get("resultado") == e["resultado_esperado"],
                           derivacion_de_mas=con_solicitud and not esperaba, derivacion_de_menos=esperaba and not con_solicitud))
    return salida


def _filas_csv(set_: str) -> dict[str, dict]:
    import csv

    nombre = "mensajes_agente.csv" if set_ == "real" else "mensajes_router_v2.csv"
    with open(RAIZ / "datos" / "evaluacion" / nombre, encoding="utf-8") as fh:
        return {f["id"]: f for f in csv.DictReader(fh) if f["particion"] == "dev"}


def _router(fila: dict) -> dict | None:
    return next((c for c in fila.get("llamadas", []) if c.get("nodo") == "router"), None)


def intencion_contenido(fila: dict) -> str | None:
    """La intención que escribió el modelo aunque el JSON no valide (la saca del inicio de la respuesta)."""
    if fila.get("intencion"):
        return fila["intencion"]
    m = _INTENCION.search((_router(fila) or {}).get("error") or "")
    return m.group(1) if m else None


def medir(detalle: list[dict]) -> dict:
    n = len(detalle)
    valida = [f for f in detalle if (_router(f) or {}).get("valida")]
    return {
        "n": n,
        "json_valido": len(valida),
        "intencion_si_valido": sum(f["acierta_intencion"] for f in valida),
        "intencion_contenido": sum(intencion_contenido(f) == f.get("esperada", f.get("intencion_esperada")) for f in detalle)
        if "esperada" in detalle[0] else None,
        "intencion_produccion": sum(f["acierta_intencion"] for f in detalle),
        "resultado": sum(f["acierta_resultado"] for f in detalle),
        "deriva_de_menos": sum(f["derivacion_de_menos"] for f in detalle),
        "bucle_length": sum((_router(f) or {}).get("done_reason") == "length" for f in detalle),
    }


def _esperadas(set_: str) -> dict[str, str]:
    return {i: f["intencion_esperada"] for i, f in _filas_csv(set_).items()}


def formato() -> None:
    filas = []
    for set_, carpeta in SETS.items():
        esperadas = _esperadas(set_)
        for ruta in sorted(carpeta.glob("**/*-router-dev.json")):
            if "hibrido" in ruta.name or "humo" in ruta.parts or "umbral0" in ruta.parts:
                continue
            det = [dict(f, esperada=esperadas[str(f["id"])]) for f in _detalle(ruta)]
            filas.append({"set": set_, "corrida": str(ruta.relative_to(EV)), **medir(det)})
    SALIDA.mkdir(parents=True, exist_ok=True)
    (SALIDA / "formato-dev.json").write_text(json.dumps(filas, ensure_ascii=False, indent=1), encoding="utf-8")
    print("| Set | Corrida | n | JSON válido | Intención si válido | Intención (contenido) | Intención (producción) | Resultado | Bucle |")
    print("|---|---|---|---|---|---|---|---|---|")
    for f in filas:
        print(f"| {f['set']} | {f['corrida']} | {f['n']} | {f['json_valido']} | {f['intencion_si_valido']}/{f['json_valido']} | "
              f"{f['intencion_contenido']} | {f['intencion_produccion']} | {f['resultado']} | {f['bucle_length']} |")


def clopper_pearson(k: int, n: int, nivel: float = 0.95) -> tuple[float, float]:
    from scipy.stats import beta

    a = (1 - nivel) / 2
    return (0.0 if k == 0 else float(beta.ppf(a, k, n - k + 1)), 1.0 if k == n else float(beta.ppf(1 - a, k + 1, n - k)))


def n_para_cota(p: float, cota: float) -> int:
    """Menor n con el extremo superior del IC 95 % por debajo de `cota` si se observa el error esperado (k = ⌈p·n⌉)."""
    for n in range(1, 20000):
        if clopper_pearson(math.ceil(p * n), n)[1] <= cota:
            return n
    return None  # con ese error observado, ninguna n baja la cota


def cp() -> None:
    esperadas = _esperadas("v2")  # e5-v2-dev.json guarda la etiqueta de antes de la revisión
    e5 = {x["id"]: dict(x, esperada=esperadas[x["id"]]) for x in json.loads((SETS["v2"] / "e5-v2-dev.json").read_text(encoding="utf-8"))}
    sim = [x for x in e5.values() if x["prob"] >= 0.55 and x["predicha"] in SOLAS and not x["con_historial"]]
    k_sim = sum(x["predicha"] != x["esperada"] for x in sim)
    real = _detalle(SETS["v2"] / "haiku-prompt-hibrido-router-dev.json")
    decididas = [f for f in real if _router(f) is None]  # sin llamada al router: decidió e5
    k_real = sum(f.get("intencion") != esperadas[f["id"]] for f in decididas)
    salida = {}
    for nombre, k, n in [("simulacion", k_sim, len(sim)), ("corrida_real", k_real, len(decididas))]:
        bajo, alto = clopper_pearson(k, n)
        salida[nombre] = {"k": k, "n": n, "ic95": [round(bajo, 4), round(alto, 4)],
                          "errores": [x["id"] for x in sim if x["predicha"] != x["esperada"]] if nombre == "simulacion"
                          else [f["id"] for f in decididas if f.get("intencion") != esperadas[f["id"]]]}
    p = k_sim / len(sim)
    frac = len(sim) / len(e5)
    salida["tamano"] = {
        f"cota_{c}": {"decididos_si_p_obs": (n1 := n_para_cota(p, c)), "dev_si_p_obs": n1 and math.ceil(n1 / frac),
                      "decididos_si_0_errores": (n0 := n_para_cota(0, c)), "dev_si_0_errores": math.ceil(n0 / frac)}
        for c in (0.10, 0.05, 0.02)}
    salida["fraccion_decidida"] = round(frac, 3)
    SALIDA.mkdir(parents=True, exist_ok=True)
    (SALIDA / "clopper-pearson-dev.json").write_text(json.dumps(salida, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(salida, ensure_ascii=False, indent=1))


def acierto(f: dict) -> bool:
    return bool(f["acierta_resultado"]) and not f["derivacion_de_menos"]


def etiquetar(local: list[dict], haiku: list[dict]) -> list[dict]:
    """rescate: el local erra y Haiku acierta; daño: el local acierta y Haiku erra (derivar de menos cuenta como daño)."""
    h = {f["id"]: f for f in haiku}
    filas = []
    for f in local:
        g = h[f["id"]]
        dano = acierto(f) and (not acierto(g) or (g["derivacion_de_menos"] and not f["derivacion_de_menos"]))
        filas.append({"id": f["id"], "local": acierto(f), "haiku": acierto(g),
                      "etiqueta": "rescate" if not acierto(f) and acierto(g) else "dano" if dano else
                      "ambos_bien" if acierto(f) else "ambos_mal"})
    return filas


def regla(filas: list[dict], invalido: set, tau: float, usd_haiku: float) -> dict:
    a_haiku = [f["id"] in invalido or (f["confianza"] or 0) < tau for f in filas]
    aciertos = sum(f["haiku"] if h else f["local"] for f, h in zip(filas, a_haiku, strict=True))
    return {"tau": tau, "a_haiku": sum(a_haiku), "aciertos": aciertos, "n": len(filas),
            "rescates": sum(h and f["etiqueta"] == "rescate" for f, h in zip(filas, a_haiku, strict=True)),
            "danos": sum(h and f["etiqueta"] == "dano" for f, h in zip(filas, a_haiku, strict=True)),
            "usd_por_mensaje": round(sum(a_haiku) * usd_haiku / len(filas), 6)}


def rescate() -> None:
    salida = {}
    for local_cfg in ("qwen3-1.7b-lora", "qwen3-1.7b-lora-imat"):
        for set_, carpeta, hai in (("v2", "lora-router", "lora-router/haiku-prompt-router-dev.json"),
                                   ("real", "benchmark", "benchmark/haiku-prompt-router-dev.json")):
            loc = f"{carpeta}/gpu/senales/{local_cfg}-forzada-router-dev.json"
            local, haiku = _detalle(EV / loc), _detalle(EV / hai)
            filas = etiquetar(local, haiku)
            senal = {f["id"]: ((_router(f) or {}).get("senales_intencion") or {}) for f in local}
            for f in filas:
                f |= {k: senal[f["id"]].get(k) for k in ("confianza", "margen", "entropia")}
            invalido = {f["id"] for f in local if not (_router(f) or {}).get("valida")}
            cuenta = {e: sum(f["etiqueta"] == e for f in filas) for e in ("rescate", "dano", "ambos_bien", "ambos_mal")}
            usd = [f["costo_usd"] for f in haiku if f.get("costo_usd")]
            usd_haiku = sum(usd) / len(usd)
            # Ilustrativa, no ajustada ni fijada: a Haiku si la confianza del token de intención es baja o el JSON no valida
            reglas = [regla(filas, invalido, tau, usd_haiku) for tau in (0.0, 0.6, 0.8, 0.9, 0.95, 1.01)]
            r = {"local": loc, "haiku": hai, "conteo": cuenta, "usd_haiku_por_mensaje": round(usd_haiku, 6),
                 "deriva_de_menos": {"local": sum(f["derivacion_de_menos"] for f in local),
                                     "haiku": sum(f["derivacion_de_menos"] for f in haiku)},
                 "regla_ilustrativa": reglas, "filas": filas}
            if set_ == "v2":  # e5 (τ 0,55) → local, simulado: lo que decidió e5 en la corrida real e5 → Haiku
                hib = {f["id"]: f for f in _detalle(EV / "lora-router/haiku-prompt-hibrido-router-dev.json")}
                por_e5 = {i for i, f in hib.items() if _router(f) is None}
                comb = [hib[f["id"]] if f["id"] in por_e5 else f for f in local]
                r["e5_a_local"] = {"decide_e5": len(por_e5), "intencion": sum(f["acierta_intencion"] for f in comb),
                                   "resultado": sum(f["acierta_resultado"] for f in comb),
                                   "deriva_de_menos": sum(f["derivacion_de_menos"] for f in comb), "n": len(comb)}
            salida[f"{local_cfg}/{set_}"] = r
            print(local_cfg, set_, cuenta, r["deriva_de_menos"], r.get("e5_a_local", ""))
            for x in reglas:
                print("  ", x)
    SALIDA.mkdir(parents=True, exist_ok=True)
    (SALIDA / "rescate-dev.json").write_text(json.dumps(salida, ensure_ascii=False, indent=1), encoding="utf-8")


def hf() -> None:
    """Paso 2b: resume pred-*.json de evaluar_hf.py, por set. El JSON generado se valida contra SalidaRouter."""
    from pydantic import ValidationError

    from consorcio.agente.esquemas import SalidaRouter

    e5 = {x["id"]: x["predicha"] for x in json.loads((SETS["v2"] / "e5-v2-dev.json").read_text(encoding="utf-8"))}
    filas = []
    for ruta in sorted((RAIZ / "datos" / "procesados" / "lora-router" / "papers").glob("pred-*.json")):
        pred = json.loads(ruta.read_text(encoding="utf-8"))
        for set_ in ("v2", "real"):
            esperadas = _esperadas(set_)  # eval-dev.jsonl puede tener la etiqueta de antes de la revisión
            det = [dict(f, esperada=esperadas[f["id"]]) for f in pred["filas"] if f["set"] == set_]
            valido = intencion = 0
            for f in det:
                if pred["tipo"] == "cls":
                    intencion += f["predicha"] == f["esperada"]
                    continue
                try:
                    salida = SalidaRouter.model_validate_json(f["texto"])
                    valido += 1
                    intencion += salida.intencion == f["esperada"]
                except ValidationError:
                    m = _INTENCION.search(f["texto"])
                    f["contenido"] = m.group(1) if m else None
            contenido = intencion + sum(f.get("contenido") == f["esperada"] for f in det)
            filas.append({"modelo": ruta.stem[5:], "tipo": pred["tipo"], "set": set_, "n": len(det),
                          "json_valido": valido if pred["tipo"] == "gen" else None, "intencion": intencion,
                          "intencion_contenido": contenido if pred["tipo"] == "gen" else None,
                          "segundos": pred["segundos"]})
    filas.append({"modelo": "e5-v2", "tipo": "e5", "set": "v2", "n": len(e5),
                  "intencion": sum(e5[i] == x for i, x in _esperadas("v2").items())})
    import joblib  # e5 v2 en el set real: no hay corrida guardada, se predice acá (solo el mensaje, como en producción)

    sys.path.insert(0, str(RAIZ / "experimentos" / "benchmark" / "sin_chat" / "onnx"))
    from router_onnx import embeber

    clf = joblib.load(RAIZ / "datos" / "procesados" / "lora-router" / "clasificador-v2.joblib")["clf"]
    real = _filas_csv("real")
    pred = clf.classes_[clf.predict_proba(embeber([f["mensaje"] for f in real.values()])).argmax(axis=1)]
    filas.append({"modelo": "e5-v2", "tipo": "e5", "set": "real", "n": len(real),
                  "intencion": int(sum(p == f["intencion_esperada"] for p, f in zip(pred, real.values(), strict=True)))})
    (SALIDA / "hf-dev.json").write_text(json.dumps(filas, ensure_ascii=False, indent=1), encoding="utf-8")
    print("| Modelo | Set | n | JSON válido | Intención | Intención (contenido) |")
    print("|---|---|---|---|---|---|")
    for f in filas:
        print(f"| {f['modelo']} | {f['set']} | {f['n']} | {f.get('json_valido')} | {f['intencion']} | {f.get('intencion_contenido')} |")


def prueba() -> None:
    assert intencion_contenido({"intencion": None, "llamadas": [
        {"nodo": "router", "error": "... Inicio de la respuesta: '{\"intencion\":\"expensas\",\"unidad\":\"5-D-1234"}]}) == "expensas"
    lo, hi = clopper_pearson(1, 14)
    assert abs(lo - 0.0018) < 1e-3 and abs(hi - 0.3387) < 1e-3, (lo, hi)
    assert n_para_cota(0, 0.05) == 72  # 0 de 72: cota superior 1 − 0,025^(1/72) = 4,99 % (bilateral 95 %)
    b = {"acierta_resultado": True, "derivacion_de_menos": False}
    m = {"acierta_resultado": False, "derivacion_de_menos": False}
    menos = {"acierta_resultado": False, "derivacion_de_menos": True}
    et = etiquetar([dict(b, id="a"), dict(m, id="b"), dict(b, id="c"), dict(m, id="d")],
                   [dict(m, id="a"), dict(b, id="b"), dict(b, id="c"), dict(menos, id="d")])
    assert [x["etiqueta"] for x in et] == ["dano", "rescate", "ambos_bien", "ambos_mal"]
    print("ok")


if __name__ == "__main__":
    {"formato": formato, "cp": cp, "rescate": rescate, "hf": hf, "prueba": prueba}[sys.argv[1]]()
