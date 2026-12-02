"""MLflow para las llamadas al modelo del mantenimiento: `docs/2026-12-01-spec-mlflow-mantenimiento.md`.

Cada llamada del diseño (§6 de `docs/mantenimiento.md`: redactar el pedido, interpretar la respuesta del
proveedor, redactar el aviso e interpretar el reporte de la visita) corre dentro de `trazar_paso`:

    with trazar_paso("respuesta-proveedor", consorcio_id=cid, tarea_id=tarea.id) as (traza, contador):
        salida = invocar_estructurado(contador, nodo("respuesta-proveedor"), sistema, usuario, Esquema)

Así queda igual que el resto del sistema:
- un run `mantenimiento-<paso>` con el consorcio, la tarea, el paso y el origen como etiquetas, y lo que gastó el
  contador (llamadas, tokens, costo, segundos) como métricas;
- la traza la arma el autolog de LangChain, con el prompt y la salida, y los datos personales tapados;
- el costo llega a `gastos_modelo` con el nodo `mantenimiento_<paso>`.

Sin MLflow, o con MLflow caído, la traza queda inactiva y la llamada se hace igual. Las etiquetas son ids: el
nombre y el contacto del proveedor no van.
"""
from __future__ import annotations

import contextlib
from collections.abc import Iterator

from ..almacen.postgres import exigir_consorcio
from ..llm import Contador
from ..observabilidad import _Traza, trazar_corrida

PASOS = ("pedido", "respuesta-proveedor", "aviso", "reporte-visita")


def nodo(paso: str) -> str:
    """El nodo del contador y de `gastos_modelo` para un paso."""
    return "mantenimiento_" + paso.replace("-", "_")


@contextlib.contextmanager
def trazar_paso(paso: str, consorcio_id: str | None, tarea_id: int | None = None,
                origen: str = "web") -> Iterator[tuple[_Traza, Contador]]:
    if paso not in PASOS:
        raise ValueError(f"paso desconocido: {paso!r}; los pasos son {', '.join(PASOS)}")
    cid = exigir_consorcio(consorcio_id)
    contador = Contador(consorcio_id=cid)
    etiquetas = {"consorcio": cid, "tarea_id": "" if tarea_id is None else tarea_id, "paso": paso, "origen": origen}
    with trazar_corrida(f"mantenimiento-{paso}", etiquetas) as traza:
        try:
            yield traza, contador
        finally:
            # También si la llamada falló: lo que se gastó, se gastó
            traza.registrar_metricas({}, contador.resumen())
