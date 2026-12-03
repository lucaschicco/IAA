"""MLflow para las llamadas al modelo del mantenimiento: `docs/2026-12-01-spec-mlflow-mantenimiento.md` y
`docs/2026-12-02-spec-mlflow-agente-mantenimiento.md`.

Cada llamada del módulo (el pedido al proveedor, la respuesta a un mensaje del proveedor, el aviso y la interpretación
del reporte de la visita) corre dentro de `trazar_paso`:

    with trazar_paso("respuesta-proveedor", consorcio_id=cid, tarea_id=tarea.id, contador=contador,
                     sesion=f"tarea-{tarea.id}") as (traza, contador):
        ...

Así queda igual que el resto del sistema:
- un run `mantenimiento-<paso>` con el consorcio, la tarea, el paso y el origen como etiquetas, y lo que gastó el
  contador (llamadas, tokens, costo, segundos) como métricas, también si la llamada falla;
- un paso raíz con el nombre del run, que junta en una sola traza lo que arma el autolog de LangChain, con los datos
  tapados; desde ahí se fija la sesión, así MLflow junta los mensajes de una misma tarea;
- el costo llega a `gastos_modelo` con el nodo del contador (`mantenimiento_<paso>` o el que use quien llama).

Es solo la capa de MLflow: no cambia lo que hace la llamada. Sin MLflow, o con MLflow caído, la traza queda inactiva y
la llamada se hace igual. Las etiquetas son ids: el nombre y el contacto del proveedor no van.
"""
from __future__ import annotations

import contextlib
import logging
import time
from collections.abc import Iterator
from typing import Any

from ..llm import Contador
from ..observabilidad import _Traza, trazar_corrida

PASOS = ("pedido", "respuesta-proveedor", "aviso", "reporte-visita")

log = logging.getLogger("consorcio.mantenimiento.trazas")


def ultima_traza() -> str | None:
    """La última traza que terminó en este hilo, o None sin MLflow. Para la evaluación, que corre un caso tras otro."""
    try:
        import mlflow

        return mlflow.get_last_active_trace_id(thread_local=True)
    except Exception:
        return None


def metricas_de_resumen(resumen: dict) -> dict[str, float]:
    """El resumen de `evaluar.resumir` como métricas planas de MLflow."""
    m: dict[str, float] = {}
    for campo in ("paso", "fecha_exacta", "etiqueta"):
        m[f"{campo}_aciertos"], m[f"{campo}_n"] = resumen[campo]["aciertos"], resumen[campo]["n"]
    for campo in ("escalados_de_mas", "escalados_de_menos", "errores_del_modelo"):
        m[campo] = resumen[campo]
    m["costo_usd"] = resumen["costo_usd"]["total"]
    m["segundos_mediana"], m["segundos_p95"] = resumen["segundos"]["mediana"], resumen["segundos"]["p95"]
    return m


def nodo(paso: str) -> str:
    """El nodo del contador y de `gastos_modelo` para un paso."""
    return "mantenimiento_" + paso.replace("-", "_")


@contextlib.contextmanager
def _paso_raiz(traza: _Traza, nombre: str, entrada: dict, sesion: str | None,
               usuario_id: int | None = None) -> Iterator[None]:
    """El span raíz de la traza. Si MLflow no lo deja abrir, sigue sin él: la llamada no depende de esto."""
    if not traza.activo:
        yield
        return
    try:
        import mlflow

        span = mlflow.start_span(name=nombre)
        abierto = span.__enter__()
    except Exception as e:
        log.debug("no se pudo abrir el paso raíz %s: %s", nombre, e)
        yield
        return
    try:
        with contextlib.suppress(Exception):
            abierto.set_inputs(entrada)
            if sesion:
                mlflow.update_current_trace(session_id=sesion)
            if usuario_id is not None:  # por su número, nunca por nombre ni mail, como en el chat
                mlflow.update_current_trace(user=str(usuario_id))
            traza._id = mlflow.get_active_trace_id() or traza._id
        yield
    except BaseException as e:
        span.__exit__(type(e), e, e.__traceback__)
        raise
    else:
        span.__exit__(None, None, None)


@contextlib.contextmanager
def trazar_paso(paso: str, consorcio_id: str | None = None, tarea_id: int | None = None, origen: str = "web",
                contador: Contador | None = None, sesion: str | None = None,
                etiquetas: dict[str, Any] | None = None,
                usuario_id: int | None = None) -> Iterator[tuple[_Traza, Contador]]:
    """`consorcio_id` puede faltar: la evaluación corre sin consorcio. `contador`, el de quien llama, si ya tiene uno.
    Con una tarea, la sesión es `tarea-<id>` aunque no se la pasen: así los cuatro pasos de una tarea quedan juntos.
    `usuario_id`, la persona de la administración que hizo el paso, si la hay (el cierre)."""
    if paso not in PASOS:
        raise ValueError(f"paso desconocido: {paso!r}; los pasos son {', '.join(PASOS)}")
    contador = contador if contador is not None else Contador(consorcio_id=consorcio_id or None)
    todas = {**(etiquetas or {}), "consorcio": consorcio_id or "", "tarea_id": "" if tarea_id is None else tarea_id,
             "paso": paso, "origen": origen}
    nombre = f"mantenimiento-{paso}"
    if sesion is None and tarea_id is not None:
        sesion = f"tarea-{tarea_id}"
    inicio, fallo = time.perf_counter(), 0
    with trazar_corrida(nombre, todas) as traza, _paso_raiz(traza, nombre, {"paso": paso, "tarea_id": tarea_id}, sesion,
                                                           usuario_id):
        try:
            yield traza, contador
        except BaseException:
            fallo = 1
            raise
        finally:
            # También si la llamada falló: lo que se gastó, se gastó. `segundos` es el paso entero; `segundos_modelo`,
            # solo las llamadas al modelo. El estado del run (FAILED) y de la traza (ERROR) lo pone MLflow
            traza.registrar_metricas({}, {**contador.resumen(), "segundos": round(time.perf_counter() - inicio, 3),
                                          "excepcion": fallo})
