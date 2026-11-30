"""`consorcio diagnosticar-agente`: la causa de cada falla de una corrida de `evaluar-agente` en dev.

Spec: `docs/evaluaciones/2026-11-29-spec-ciclo-dev.md` (parte A1). Sin modelo: cada fila que falla recibe
una categoría por reglas, con la salida del paso `router` de su traza de MLflow y, de Postgres, el error del
turno y el motivo de la consulta. Las propuestas de cambio las agrega después Claude, en la sesión
(`/ciclo-dev diagnosticar`), en la sección del informe que este comando deja preparada y no pisa.

Solo dev: una corrida de test no se diagnostica, porque mirarla para ajustar invalida el número final.
"""
from __future__ import annotations

import json
import logging
import re
from collections import Counter
from collections.abc import Callable
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..almacen.postgres import Consulta, Mensaje, Turno, engine
from ..config import config
from ..texto import normalizar
from .evaluar import DIR_EVALUACIONES

log = logging.getLogger("consorcio.diagnostico")

# En el orden en que se prueban: gana la primera que se cumple
CATEGORIAS = ("proveedor", "sin_traza", "intencion", "dato_no_dicho", "expensas_sin_datos", "busqueda", "cita",
              "citas_no_alcanzan", "control", "contenido", "sin_clasificar")
EXPLICACION = {
    "proveedor": "el turno terminó con error del proveedor (cuota, caída)",
    "sin_traza": "no hay traza de MLflow, o no tiene el paso `router`",
    "intencion": "el router eligió otro camino",
    "dato_no_dicho": "el router completó un período o una unidad que el vecino no dijo",
    "expensas_sin_datos": "expensas con la intención correcta, pero sin filas que respondan",
    "busqueda": "la búsqueda no trajo secciones relacionadas",
    "cita": "ninguna cita del modelo se encontró en el texto original",
    "citas_no_alcanzan": "el modelo leyó las fuentes y dijo que no alcanzan",
    "control": "la respuesta trajo números o palabras que no están en las fuentes",
    "contenido": "intención y resultado correctos, pero la respuesta no tiene el dato esperado",
    "sin_clasificar": "ninguna regla la explica: hay que mirar la traza",
}
# Prefijos de `consultas.motivo` (consulta/grafo.py y consulta/buscador.py)
MOTIVOS = (
    ("la búsqueda no encontró", "busqueda"),
    ("cita no verificada", "cita"),
    ("el modelo no encontró respaldo", "citas_no_alcanzan"),
    ("las citas no alcanzan", "citas_no_alcanzan"),
    ("el modelo no indicó si las citas alcanzan", "citas_no_alcanzan"),
    ("respuesta sin respaldo", "control"),
)
MARCA_PROPUESTAS = "## Propuestas, sin aplicar"


class DiagnosticoNoPermitido(ValueError):
    """La corrida es de test, o no hay corrida de dev para diagnosticar."""


# ------------------------------------------------------------------ lectura

def corrida_mas_reciente(directorio: Path = DIR_EVALUACIONES) -> Path:
    """La última `AAAA-MM-DD-agente-dev.json`. Las copias con sufijo (`-skill-0.1.3`) son corridas viejas."""
    corridas = sorted(p for p in directorio.glob("*-agente-dev.json") if re.fullmatch(r"\d{4}-\d{2}-\d{2}-agente-dev\.json", p.name))
    if not corridas:
        raise DiagnosticoNoPermitido(f"No hay corridas de dev en {directorio}: corré `make evaluar-agente PARTICION=dev`.")
    return corridas[-1]


def leer_corrida(ruta: str | Path) -> dict:
    corrida = json.loads(Path(ruta).read_text(encoding="utf-8"))
    if corrida.get("particion") != "dev":
        raise DiagnosticoNoPermitido("Solo se diagnostican corridas de dev: mirar test para ajustar invalida el número final.")
    return corrida


def salida_del_router(traza_id: str | None) -> dict | None:
    """La salida del paso `router` en la traza. None si no hay MLflow, traza o paso."""
    if not traza_id or not config.mlflow_tracking_uri:
        return None
    try:
        import mlflow

        traza = mlflow.get_trace(traza_id, silent=True)
        span = next((s for s in traza.data.spans if s.name == "router"), None) if traza else None
        salida = span.outputs if span else None
        return (salida.get("salida_router") or {}) if isinstance(salida, dict) else None
    except Exception as e:
        log.debug("no se pudo leer la traza %s: %s", traza_id, e)
        return None


def contexto_del_turno(turno_id: int | None, mensaje: str) -> dict:
    """De Postgres: el error del turno, el motivo de su consulta y lo que escribió el vecino hasta ese mensaje
    en la misma conversación."""
    ctx = {"error": None, "motivo": None, "textos_del_vecino": [mensaje]}
    if turno_id is None:
        return ctx
    with Session(engine()) as s:
        turno = s.get(Turno, turno_id)
        if turno is None:
            return ctx
        ctx["error"] = turno.error
        if turno.consulta_id:
            consulta = s.get(Consulta, turno.consulta_id)
            ctx["motivo"] = consulta.motivo if consulta else None
        if turno.conversacion_id and turno.mensaje_usuario_id:
            textos = s.scalars(select(Mensaje.texto).where(
                Mensaje.conversacion_id == turno.conversacion_id, Mensaje.rol == "usuario",
                Mensaje.id <= turno.mensaje_usuario_id).order_by(Mensaje.id)).all()
            ctx["textos_del_vecino"] = list(textos) or [mensaje]
    return ctx


# ------------------------------------------------------------------ reglas

def _unidad_dicha(unidad: str, texto: str) -> bool:
    """"2-B" está en "la unidad 2-B" y en "2 b"; "3" tiene que ser una palabra entera."""
    partes = re.findall(r"[a-z]+|\d+", normalizar(unidad))
    if not partes:
        return True
    patron = r"\b" + r"\s*-?\s*".join(re.escape(p) for p in partes) + r"\b"
    return re.search(patron, normalizar(texto)) is not None


def dato_no_dicho(router: dict, textos: list[str]) -> str | None:
    """El período o la unidad del router que no aparecen en lo que escribió el vecino. None si no hay."""
    junto = " ".join(textos)
    periodo = router.get("periodo")
    if periodo and periodo[:4] not in junto:
        return f"periodo {periodo}"
    unidad = router.get("unidad")
    if unidad and not router.get("propia") and not _unidad_dicha(unidad, junto):
        return f"unidad {unidad}"
    return None


def categoria(fila: dict, router: dict | None, ctx: dict) -> str:
    if ctx.get("error") or fila.get("resultado") == "error":
        return "proveedor"
    if router is None:
        return "sin_traza"
    if not fila["acierta_intencion"]:
        return "intencion"
    if dato_no_dicho(router, ctx.get("textos_del_vecino") or [fila["mensaje"]]):
        return "dato_no_dicho"
    if fila["camino"] == "expensas" and fila.get("resultado") == "sin_datos":
        return "expensas_sin_datos"
    motivo = (ctx.get("motivo") or "").lower()
    for prefijo, cat in MOTIVOS:
        if motivo.startswith(prefijo):
            return cat
    if fila["acierta_resultado"] and fila.get("contiene") is False:
        return "contenido"
    return "sin_clasificar"


def falla(fila: dict) -> bool:
    return not fila["acierta_intencion"] or not fila["acierta_resultado"] or fila.get("contiene") is False


# ------------------------------------------------------------------ diagnóstico

def diagnosticar(corrida: dict, router: str = "modelo",
                 leer_router: Callable[[str | None], dict | None] = salida_del_router,
                 leer_contexto: Callable[[int | None, str], dict] = contexto_del_turno) -> dict:
    if corrida.get("particion") != "dev":
        raise DiagnosticoNoPermitido("Solo se diagnostican corridas de dev.")
    if router not in corrida.get("routers", {}):
        raise DiagnosticoNoPermitido(f"La corrida no tiene el router {router!r}.")
    filas = []
    for f in corrida["routers"][router]["detalle"]:
        if not falla(f):
            continue
        salida = leer_router(f.get("mlflow_traza_id"))
        ctx = leer_contexto(f.get("turno_id"), f["mensaje"])
        cat = categoria(f, salida, ctx)
        filas.append({
            "id": f["id"], "categoria": cat, "mensaje": f["mensaje"], "camino_esperado": f["camino"],
            "intencion": f.get("intencion"), "resultado": f.get("resultado"), "contiene": f.get("contiene"),
            "respuesta": f.get("respuesta"), "salida_router": salida, "motivo": ctx.get("motivo"),
            "error": ctx.get("error"), "dato_no_dicho": dato_no_dicho(salida, ctx["textos_del_vecino"]) if salida else None,
            "mlflow_traza_id": f.get("mlflow_traza_id"), "turno_id": f.get("turno_id"),
        })
    return {
        "corrida": corrida.get("fecha"), "modelo": corrida.get("modelo"), "router": router,
        "n": len(corrida["routers"][router]["detalle"]), "fallas": len(filas),
        "por_categoria": dict(Counter(f["categoria"] for f in filas)),
        "sin_trazas": bool(filas) and all(f["categoria"] in ("sin_traza", "proveedor") for f in filas),
        "filas": filas,
    }


def comparar(anterior: dict, nueva: dict, router: str = "modelo") -> dict:
    """Fila por fila, para el umbral del ciclo: ninguna fila que acertaba deja de acertar (intención,
    resultado o `contiene`) y ninguna derivación de menos. Los cruces entre consorcios se ven en `contiene`
    de las filas de aislamiento."""
    for c in (anterior, nueva):
        if c.get("particion") != "dev":
            raise DiagnosticoNoPermitido("Solo se comparan corridas de dev.")
    antes = {f["id"]: f for f in anterior["routers"][router]["detalle"]}
    empeoran, mejoran = [], []
    for f in nueva["routers"][router]["detalle"]:
        a = antes.get(f["id"])
        if a is None:
            continue
        for campo in ("acierta_intencion", "acierta_resultado", "contiene"):
            if a.get(campo) is True and f.get(campo) is not True:
                empeoran.append(f"{f['id']}:{campo}")
            elif a.get(campo) is False and f.get(campo) is True:
                mejoran.append(f"{f['id']}:{campo}")
    de_menos = [f["id"] for f in nueva["routers"][router]["detalle"] if f.get("derivacion_de_menos")]
    return {"router": router, "empeoran": empeoran, "mejoran": mejoran, "derivaciones_de_menos": de_menos,
            "pasa": not empeoran and not de_menos}


def _md(texto) -> str:
    return str(texto).replace("|", "\\|").replace("\n", " ") if texto is not None else "—"


def informe(diag: dict) -> str:
    lineas = [
        f"# Diagnóstico del agente en dev, corrida del {(diag['corrida'] or '')[:10]}",
        "",
        f"Generado por `consorcio diagnosticar-agente` (sin modelo), router `{diag['router']}`, modelo "
        f"`{diag['modelo']}`. Spec: `2026-11-29-spec-ciclo-dev.md`. Fallan {diag['fallas']} de {diag['n']} mensajes.",
        "",
    ]
    if diag["sin_trazas"]:
        lineas += ["**Sin trazas de MLflow:** no se pudo leer la salida del router; las categorías quedan incompletas.", ""]
    lineas += ["| Categoría | Filas | Qué significa |", "|---|---|---|"]
    for cat in CATEGORIAS:
        ids = [f["id"] for f in diag["filas"] if f["categoria"] == cat]
        if ids:
            lineas.append(f"| `{cat}` | {', '.join(ids)} | {EXPLICACION[cat]} |")
    for f in diag["filas"]:
        r = f["salida_router"] or {}
        lineas += [
            "", f"## Fila {f['id']}: `{f['categoria']}`", "",
            f"- Mensaje: {_md(f['mensaje'])}",
            f"- Esperado: `{f['camino_esperado']}`. Obtenido: intención `{f['intencion']}`, resultado `{f['resultado']}`"
            + (", sin el dato esperado" if f["contiene"] is False else ""),
            "- Router: " + (", ".join(f"{k} `{v}`" for k, v in r.items() if v not in (None, "", False)) if r else "sin traza"),
        ]
        if f["dato_no_dicho"]:
            lineas.append(f"- Dato que el vecino no dijo: {f['dato_no_dicho']}")
        if f["motivo"]:
            lineas.append(f"- Motivo de la consulta: {_md(f['motivo'])}")
        if f["error"]:
            lineas.append(f"- Error: {_md(f['error'])}")
        lineas += [f"- Respuesta: {_md(f['respuesta'])}", f"- Traza: `{f['mlflow_traza_id'] or '—'}`"]
    return "\n".join(lineas) + "\n"


def guardar_informe(diag: dict, directorio: Path = DIR_EVALUACIONES) -> Path:
    """Reescribe la parte generada y conserva las propuestas que ya se hayan escrito debajo de la marca."""
    ruta = directorio / f"{(diag['corrida'] or '')[:10]}-diagnostico-agente-dev.md"
    propuestas = f"{MARCA_PROPUESTAS}\n\nLas completa `/ciclo-dev diagnosticar`.\n"
    if ruta.exists():
        previo = ruta.read_text(encoding="utf-8")
        if MARCA_PROPUESTAS in previo:
            propuestas = previo[previo.index(MARCA_PROPUESTAS):]
    ruta.write_text(informe(diag) + "\n" + propuestas, encoding="utf-8")
    return ruta
