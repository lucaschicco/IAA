"""Evaluación de las consultas contra `datos/evaluacion/preguntas.csv`.

Columnas del CSV: id, particion (dev|test), pregunta, documento (fragmento del nombre
del archivo esperado), seccion_clave (palabra o frase que tiene que aparecer en el título
o resumen de la sección esperada), debe_derivar (si|no: preguntas que el sistema NO debe
responder, p. ej. el DNI de un vecino), respuesta_esperada (texto libre, para revisión).

Mide dos cosas por separado, como pide la consigna:
1. Retrieval: para cada método de búsqueda (tsvector = sistema, palabras = baseline),
   si la sección esperada está entre las k recuperadas (recall@k) y en qué posición (MRR),
   con dos criterios de acierto (`CRITERIOS`, ver `es_acierto`).
2. Generación (opcional, gasta tokens): cuántas preguntas se respondieron, cuántas citas
   se verificaron y cuánto costó. Revisa la respuesta igual que el agente (`validar_respuesta`),
   así que mide lo que ve el vecino en la web; las corridas anteriores al 02/11 no la revisaban.
   Ninguna métrica automática dice si la respuesta es correcta: para eso, `guardar_correccion`
   escribe un CSV con un `veredicto` vacío para corregir a mano.

La corrida con modelo sobre test se guarda sola en `docs/evaluaciones/`: es lo que lee el CRM.
"""
from __future__ import annotations

import csv
import json
import logging
from datetime import UTC, datetime
from pathlib import Path

from ..config import RAIZ_REPO, config
from ..texto import normalizar
from .buscador import buscar_secciones, paginas_de

log = logging.getLogger("consorcio.evaluar")

METODOS = ("tsvector", "palabras")
# Dos criterios porque las secciones no guardan texto propio, solo sus páginas, y varias secciones comparten
# página. «estricta»: la clave en el título o el resumen, que describen solo a esa sección. «por_pagina»: también
# en el texto de sus páginas, que es lo que lee el modelo; cuenta una sección vecina de la misma página.
CRITERIOS = ("estricta", "por_pagina")
DIR_EVALUACIONES = RAIZ_REPO / "docs" / "evaluaciones"
# Fuera de git (.gitignore): trae preguntas y respuestas, y el repo es público
DIR_CORRECCIONES = RAIZ_REPO / "datos" / "evaluacion" / "correcciones"
COLUMNAS_CORRECCION = ("id", "pregunta", "respuesta_esperada", "respuesta_del_sistema", "derivo", "fuente_citada",
                       "veredicto")


def leer_preguntas(ruta_csv: str, particion: str = "dev") -> list[dict]:
    with open(ruta_csv, encoding="utf-8", newline="") as f:
        filas = [dict(r) for r in csv.DictReader(f)]
    if particion != "todas":
        filas = [r for r in filas if r["particion"] == particion]
    return filas


def es_acierto(resultado: dict, esperado: dict, consorcio_id: str | None = None, por_pagina: bool = True) -> bool:
    """Acierto = archivo esperado y `seccion_clave` en el título o el resumen (criterio estricto) o, con
    `por_pagina`, también en el texto de las páginas de la sección, las mismas que recibe el modelo para
    citar. El 28/11 se agregó mirar las páginas: el resumen de "Seguimiento de reparaciones y reclamos" del
    acta del 3/12/2025 dice "12 D" y no "5C", aunque la página sí lo dice. Desde el 29/11 se informan los
    dos: en una página con seis rubros, cualquiera de ellos cuenta por página."""
    # `documento` admite alternativas separadas por "|": el acta del 30/04/2026 transcribe los
    # artículos del reglamento de cocheras, así que cualquiera de los dos es una fuente válida
    archivo = normalizar(resultado["nombre_archivo"])
    if not any(normalizar(d) in archivo for d in esperado["documento"].split("|") if d.strip()):
        return False
    clave = normalizar(esperado["seccion_clave"])
    if not clave or clave in normalizar(f"{resultado['titulo']} {resultado['resumen']}"):
        return True
    return por_pagina and clave in normalizar(texto_de_seccion(resultado, consorcio_id))


def texto_de_seccion(resultado: dict, consorcio_id: str | None) -> str:
    if not resultado.get("documento_id"):
        return ""
    paginas = paginas_de(resultado["documento_id"], resultado.get("pagina_inicio"), resultado.get("pagina_fin"),
                         consorcio_id)
    return " ".join(p["texto"] for p in paginas)


def debe_derivar(q: dict) -> bool:
    return (q.get("debe_derivar") or "no").strip().lower() in ("si", "sí", "true", "1")


def evaluar_retrieval(preguntas: list[dict], k: int = 3, consorcio_id: str | None = None) -> dict:
    preguntas = [q for q in preguntas if not debe_derivar(q)]  # las "trampa" no miden retrieval
    por_metodo: dict[str, dict] = {}
    detalle = []
    for m in METODOS:
        rangos: dict[str, list[int | None]] = {c: [] for c in CRITERIOS}
        for q in preguntas:
            res = buscar_secciones(q["pregunta"], k, m, consorcio_id)
            fila = {"id": q["id"], "metodo": m}
            for c in CRITERIOS:
                rango = next((i for i, r in enumerate(res, start=1)
                              if es_acierto(r, q, consorcio_id, por_pagina=c == "por_pagina")), None)
                rangos[c].append(rango)
                fila[f"rango_{c}"] = rango
            fila["recuperadas"] = [f"{r['nombre_archivo'][:30]} · {r['titulo'][:50]}" for r in res]
            detalle.append(fila)
        por_metodo[m] = {"n": len(preguntas)} | {c: medidas(rangos[c]) for c in CRITERIOS}
    return {"k": k, "por_metodo": por_metodo, "detalle": detalle}


def medidas(rangos: list[int | None]) -> dict:
    """recall@k y MRR a partir del puesto del primer acierto de cada pregunta (None si no hubo)."""
    n = max(len(rangos), 1)
    aciertos = [r for r in rangos if r]
    return {"recall_at_k": round(len(aciertos) / n, 3), "mrr": round(sum(1 / r for r in aciertos) / n, 3),
            "aciertos": len(aciertos)}


def tabla_retrieval(retrieval: dict) -> str:
    """Las dos medidas de cada método en texto, para la terminal (stdout queda como JSON)."""
    lineas = [f"retrieval, k = {retrieval['k']}:", f"{'método':<10} {'criterio':<11} {'recall':>7} {'MRR':>6} aciertos"]
    for m, v in retrieval["por_metodo"].items():
        for c in CRITERIOS:
            lineas.append(f"{m:<10} {c:<11} {v[c]['recall_at_k']:>7.3f} {v[c]['mrr']:>6.3f} {v[c]['aciertos']}/{v['n']}")
    return "\n".join(lineas)


def evaluar_generacion(
    preguntas: list[dict], k: int = 3, metodo: str = "tsvector", consorcio_id: str | None = None
) -> dict:
    from .grafo import preguntar

    filas = []
    for q in preguntas:
        final = preguntar(q["pregunta"], k=k, metodo_busqueda=metodo, origen="evaluacion", consorcio_id=consorcio_id,
                          validar_respuesta=True)
        fuente = final.get("fuente") or {}
        respuesta = final.get("respuesta") or {}
        fuente_correcta = es_acierto(fuente, q, consorcio_id) if fuente else False
        filas.append(
            {
                "id": q["id"], "pregunta": q["pregunta"], "derivada": final.get("derivada"),
                "verificada": final.get("verificada"), "motivo": final.get("motivo"),
                "debe_derivar": debe_derivar(q),
                "fuente_correcta": fuente_correcta,
                # Hasta el 29/11 se llamaba `correcta`, pero no mira la respuesta: solo que se respondió (una
                # derivada no tiene fuente) citando la sección esperada. En las que deben derivar, que derivó.
                "fuente_correcta_y_respondida": bool(final.get("derivada")) if debe_derivar(q) else fuente_correcta,
                "respuesta": respuesta.get("respuesta"),
                "cita": respuesta.get("cita"),
                "fuente_citada": (f"{fuente['nombre_archivo']} · {fuente['titulo']}"
                                  + (f", pág. {respuesta['pagina']}" if respuesta.get("pagina") else "")) if fuente else "",
                "respuesta_esperada": q.get("respuesta_esperada"),
                "costo_usd": (final.get("costo") or {}).get("costo_usd"), "segundos": final.get("segundos"),
            }
        )
    n = max(len(filas), 1)
    costos = [f["costo_usd"] for f in filas if f["costo_usd"] is not None]
    return {
        "n": len(filas),
        "respondidas": sum(1 for f in filas if not f["derivada"]),
        "tasa_respondidas": round(sum(1 for f in filas if not f["derivada"]) / n, 3),
        "tasa_citas_verificadas": round(sum(1 for f in filas if f["verificada"]) / n, 3),
        "tasa_fuente_correcta": round(sum(1 for f in filas if f["fuente_correcta"]) / n, 3),
        "tasa_fuente_correcta_y_respondida": round(sum(1 for f in filas if f["fuente_correcta_y_respondida"]) / n, 3),
        "derivadas_cuando_debia": sum(1 for f in filas if f["debe_derivar"] and f["derivada"]),
        "debian_derivar": sum(1 for f in filas if f["debe_derivar"]),
        "costo_usd_total": round(sum(costos), 4) if costos else None,
        "segundos_promedio": round(sum(f["segundos"] or 0 for f in filas) / n, 1),
        "detalle": filas,
    }


def evaluar_consultas(
    ruta_csv: str, particion: str = "dev", k: int = 3, con_modelo: bool = False, consorcio_id: str | None = None
) -> dict:
    """Evalúa sobre la base de un consorcio (el set de `datos/evaluacion/` es de Mercedes 274)."""
    from ..observabilidad import trazar_corrida

    consorcio_id = consorcio_id or config.consorcio_por_defecto
    preguntas = leer_preguntas(ruta_csv, particion)
    salida: dict = {"archivo": Path(ruta_csv).name, "particion": particion, "n": len(preguntas), "consorcio": consorcio_id}
    with trazar_corrida("evaluacion-consultas", {"particion": particion, "k": k, "con_modelo": con_modelo,
                                                 "consorcio": consorcio_id}) as traza:
        salida["retrieval"] = evaluar_retrieval(preguntas, k, consorcio_id)
        # sin sufijo, el criterio por página: es el que se registraba hasta el 29/11
        metricas = {}
        for m, v in salida["retrieval"]["por_metodo"].items():
            metricas |= {f"recall_{m}": v["por_pagina"]["recall_at_k"], f"mrr_{m}": v["por_pagina"]["mrr"],
                         f"recall_{m}_estricta": v["estricta"]["recall_at_k"], f"mrr_{m}_estricta": v["estricta"]["mrr"]}
        if con_modelo:
            salida["generacion"] = evaluar_generacion(preguntas, k, consorcio_id=consorcio_id)
            g = salida["generacion"]
            metricas |= {
                "tasa_respondidas": g["tasa_respondidas"], "tasa_citas_verificadas": g["tasa_citas_verificadas"],
                "tasa_fuente_correcta": g["tasa_fuente_correcta"],
                "tasa_fuente_correcta_y_respondida": g["tasa_fuente_correcta_y_respondida"],
                "costo_usd_total": g["costo_usd_total"] or 0.0,
            }
        traza.registrar_metricas({"n_preguntas": str(len(preguntas))}, metricas)
    return salida


def filas_correccion(salida: dict, preguntas: list[dict]) -> list[dict]:
    """Una fila por pregunta para que una persona ponga el veredicto (correcta, parcial o incorrecta). Una
    derivada muestra el texto que se descartó, si `redactar` llegó a escribirlo."""
    esperadas = {q["id"]: q.get("respuesta_esperada") or "" for q in preguntas}
    filas = []
    for f in salida["generacion"]["detalle"]:
        texto = f.get("respuesta") or ""
        if f["derivada"]:
            texto = f"(derivada: {f.get('motivo') or 'sin motivo'}; texto descartado: {texto})" if texto else (
                f"(derivada: {f.get('motivo') or 'sin motivo'})")
        filas.append({"id": f["id"], "pregunta": f["pregunta"], "respuesta_esperada": esperadas.get(f["id"], ""),
                      "respuesta_del_sistema": texto, "derivo": "si" if f["derivada"] else "no",
                      "fuente_citada": f.get("fuente_citada") or "", "veredicto": ""})
    return filas


def guardar_correccion(salida: dict, ruta_csv: str, carpeta: Path | None = None) -> Path | None:
    """CSV para corrección humana de una corrida con modelo: `<fecha>-<particion>.csv` en `DIR_CORRECCIONES`.
    En UTF-8 con BOM para que Excel abra bien los acentos."""
    if "generacion" not in salida:
        return None
    carpeta = carpeta or DIR_CORRECCIONES
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / f"{datetime.now(UTC).date().isoformat()}-{salida['particion']}.csv"
    with open(ruta, "w", encoding="utf-8-sig", newline="") as f:
        escritor = csv.DictWriter(f, fieldnames=COLUMNAS_CORRECCION)
        escritor.writeheader()
        escritor.writerows(filas_correccion(salida, leer_preguntas(ruta_csv, salida["particion"])))
    return ruta


def guardar_evaluacion(salida: dict) -> Path | None:
    """Guarda `<fecha>-consultas-test.json` si la corrida vale para el CRM: con modelo real, sobre test y
    sobre el consorcio del set. Una del fake o de otro consorcio mostraría como exactitud del sistema algo
    que no lo es, y de un mismo día queda la última. Sin `detalle`, que trae preguntas y respuestas: el
    repo es público."""
    if salida["particion"] != "test" or "generacion" not in salida:
        return None
    if config.llm_provider == "fake" or salida["consorcio"] != config.consorcio_por_defecto:
        log.warning("corrida no guardada: el CRM solo muestra las de un modelo real sobre %s", config.consorcio_por_defecto)
        return None
    sin_detalle = {
        **salida, "proveedor": config.llm_provider, "modelo": config.modelos,
        "modelos_por_nodo": config.modelos_por_nodo, "consulta_extraer": config.consulta_extraer,
        "retrieval": {k: v for k, v in salida["retrieval"].items() if k != "detalle"},
        "generacion": {k: v for k, v in salida["generacion"].items() if k != "detalle"},
    }
    ruta = DIR_EVALUACIONES / f"{datetime.now(UTC).date().isoformat()}-consultas-test.json"
    ruta.write_text(json.dumps(sin_detalle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return ruta
