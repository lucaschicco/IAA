"""Cierre de una visita y comprobante (docs/mantenimiento.md §4 y §9).

Desde el detalle de la tarea, en un solo formulario: la administración elige el resultado y, si quiere, escribe una
observación (la ve el consejo) y adjunta el comprobante. `confirmar` lo aplica y deja un evento `reporte_visita` con el
resultado y la observación.

- `realizada`: la tarea pasa a realizada, avanza el vencimiento y el proveedor recibe un agradecimiento.
- `no_vino`: vuelve a esperar al proveedor, sin fecha, con el motivo `no_vino` (el "no se presentó" del historial) y un
  mensaje que le pide otra fecha.
- `no_pudo_entrar`, `parcial` o `requiere_seguimiento`: escala con su motivo.

El comprobante (PDF, JPG o PNG) va al bucket con `crudos.subir_comprobante`, antes de tocar la tarea.
"""
from __future__ import annotations

import logging
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..almacen import crudos
from ..almacen.postgres import Tarea, crear_tablas, engine
from ..identidad import Identidad
from . import avisos
from .configuracion import DatosInvalidos
from .conversacion import _evento, _tarea_de
from .tareas import MOTIVO_NO_VINO, avanzar_vencimiento, cambiar_estado

log = logging.getLogger("consorcio.mantenimiento")

RESULTADOS = {"realizada": "Realizada", "no_vino": "El proveedor no se presentó", "no_pudo_entrar": "No se pudo entrar",
              "parcial": "Quedó a medias", "requiere_seguimiento": "Requiere seguimiento"}
MOTIVOS = {"no_pudo_entrar": "sin_acceso", "parcial": "parcial", "requiere_seguimiento": "requiere_seguimiento"}
GRACIAS = "La administración registró la visita como realizada. ¡Gracias por el trabajo!"
NO_VINO = "La administración nos avisó que la visita no se hizo porque no pudiste venir. ¿Qué otro día y a qué hora podés venir?"
MAX_OBSERVACION = 300  # caracteres
MAX_COMPROBANTE = 10 * 1024 * 1024  # bytes
FIRMAS = {b"%PDF-": "pdf", b"\xff\xd8\xff": "jpg", b"\x89PNG\r\n\x1a\n": "png"}


def se_puede_cerrar(estado: str, motivo_escalado: str | None) -> bool:
    """Una visita confirmada, o una escalada porque nadie reportó la visita."""
    return estado == "confirmada" or (estado == "escalada" and motivo_escalado == "sin_reporte")


def _cerrable(s: Session, identidad: Identidad, tarea_id: int) -> Tarea:
    tarea = _tarea_de(s, identidad, tarea_id)
    if not se_puede_cerrar(tarea.estado, tarea.motivo_escalado):
        raise DatosInvalidos("Esta tarea no tiene una visita para cerrar.")
    return tarea


def _realizada(s: Session, identidad: Identidad, tarea: Tarea, ahora: datetime) -> None:
    cambiar_estado(s, tarea.id, (tarea.estado,), "realizada", "administracion", identidad.usuario_id, ahora=ahora)
    avanzar_vencimiento(s, tarea.id)
    tarea.sin_comprobante = tarea.comprobante_clave is None


def _guardar_comprobante(s: Session, identidad: Identidad, tarea: Tarea, clave: str, ahora: datetime) -> None:
    tarea.comprobante_clave, tarea.sin_comprobante = clave, False
    _evento(s, tarea, "comprobante_adjuntado", "administracion", None, ahora, identidad.usuario_id)


def confirmar(identidad: Identidad, tarea_id: int, resultado: str, observacion: str, comprobante: bytes | None,
              ahora: datetime) -> None:
    """Aplica el resultado y la observación que eligió la administración. `comprobante`: el archivo, o None. Se sube
    antes de tocar la tarea; con `no_vino` no se guarda, porque no hubo visita."""
    observacion = observacion.strip()
    if resultado not in RESULTADOS:
        raise DatosInvalidos("Elegí cómo salió la visita.")
    if len(observacion) > MAX_OBSERVACION:
        raise DatosInvalidos(f"La observación no puede tener más de {MAX_OBSERVACION} caracteres.")
    crear_tablas()
    with Session(engine()) as s:
        _cerrable(s, identidad, tarea_id)  # antes de subir el comprobante
    nombre = subir_comprobante(identidad, comprobante) if comprobante is not None and resultado != "no_vino" else None
    with Session(engine()) as s, s.begin():
        tarea = _cerrable(s, identidad, tarea_id)
        _evento(s, tarea, "reporte_visita", "administracion", None, ahora, identidad.usuario_id,
                final={"resultado": resultado, "observacion": observacion})
        tarea.sin_reporte = False
        if nombre:
            _guardar_comprobante(s, identidad, tarea, _clave(identidad, nombre), ahora)
        if resultado == "realizada":
            _realizada(s, identidad, tarea, ahora)
            _evento(s, tarea, "mensaje_agente", "sistema", GRACIAS, ahora)
        elif resultado == "no_vino":
            cambiar_estado(s, tarea.id, (tarea.estado,), "esperando_proveedor", "administracion", identidad.usuario_id,
                           MOTIVO_NO_VINO, ahora)
            tarea.fecha_confirmada = tarea.fecha_propuesta = None
            avisos.al_cancelar(s, tarea.id, ahora)  # una visita que ya pasó no lleva aviso de cancelación
            _evento(s, tarea, "mensaje_agente", "sistema", NO_VINO, ahora)
        else:
            cambiar_estado(s, tarea.id, (tarea.estado,), "escalada", "administracion", identidad.usuario_id,
                           MOTIVOS[resultado], ahora)


def cerrar_como_realizada(identidad: Identidad, tarea_id: int, ahora: datetime) -> None:
    """Desde una escalada: la administración decide que el trabajo está hecho."""
    crear_tablas()
    with Session(engine()) as s, s.begin():
        tarea = _tarea_de(s, identidad, tarea_id)
        if tarea.estado != "escalada":
            raise DatosInvalidos("Solo se cierra así una tarea escalada.")
        _realizada(s, identidad, tarea, ahora)


# ------------------------------------------------------------------ comprobante


def subir_comprobante(identidad: Identidad, contenido: bytes) -> str:
    """Valida el archivo y lo sube. Devuelve el nombre (`<sha256>.<ext>`). Sin bucket no se ofrece adjuntar."""
    if len(contenido) > MAX_COMPROBANTE:
        raise DatosInvalidos("El comprobante no puede pesar más de 10 MB.")
    extension = next((e for firma, e in FIRMAS.items() if contenido.startswith(firma)), None)
    if extension is None:
        raise DatosInvalidos("El comprobante tiene que ser un PDF, un JPG o un PNG.")
    if not crudos.configurado():
        raise DatosInvalidos("No hay dónde guardar comprobantes: se puede cerrar igual, sin adjuntarlo.")
    try:
        clave = crudos.subir_comprobante(contenido, identidad.consorcio_id, extension)
    except crudos.CrudoNoDisponible as e:
        log.warning("no se pudo guardar el comprobante: %s", e)
        raise DatosInvalidos("No se pudo guardar el comprobante. Probá de nuevo o cerrá sin adjuntarlo.") from e
    return clave.rsplit("/", 1)[1]


def _clave(identidad: Identidad, nombre: str) -> str:
    """La clave del bucket de un comprobante subido (`<sha256>.<ext>`)."""
    sha256, extension = nombre.split(".")
    return crudos.clave_comprobante(identidad.consorcio_id, sha256, extension)


def adjuntar(identidad: Identidad, tarea_id: int, nombre: str, ahora: datetime) -> None:
    """Después del cierre: a una tarea realizada sin comprobante."""
    crear_tablas()
    with Session(engine()) as s, s.begin():
        tarea = _tarea_de(s, identidad, tarea_id)
        if tarea.estado != "realizada" or tarea.comprobante_clave:
            raise DatosInvalidos("Solo se adjunta a una tarea realizada que todavía no tiene comprobante.")
        _guardar_comprobante(s, identidad, tarea, _clave(identidad, nombre), ahora)


def leer(identidad: Identidad, tarea_id: int) -> tuple[bytes, str, str] | None:
    """El archivo, su tipo y su extensión, o None si la tarea no es de este consorcio o no tiene comprobante. Quién lo
    puede ver lo decide la ruta."""
    crear_tablas()
    with Session(engine()) as s:
        clave = s.scalar(select(Tarea.comprobante_clave).where(Tarea.id == tarea_id,
                                                               Tarea.consorcio_id == identidad.consorcio_id))
    if not clave:
        return None
    extension = clave.rsplit(".", 1)[1]
    return crudos.leer_comprobante(clave), crudos.TIPOS_COMPROBANTE[extension], extension
