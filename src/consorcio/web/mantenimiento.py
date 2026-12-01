"""Rutas del mantenimiento: proveedores, planes (en pantalla, "mantenimientos programados"), tareas, agenda y
calendario de visitas. Solo la administración del consorcio elegido; el resto recibe 403, como en las otras pantallas de
administración. Un id de otro consorcio da 404.

La lógica y las validaciones están en `mantenimiento/`: acá solo se lee el formulario y se elige la pantalla.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from starlette.datastructures import FormData

from ..config import config
from ..identidad import Identidad
from ..mantenimiento import agenda, configuracion, consulta_tareas
from ..mantenimiento.revision_diaria import ZONA, revisar_consorcio
from .rutas import (
    POST_ADMINISTRADOR,
    Administrador,
    Formulario,
    _campo,
    _id,
    _ir_a,
    pagina,
)
from .sesion import Sesion, SesionActual

router = APIRouter()

CAMPOS_PROVEEDOR = ("nombre", "rubro", "contacto", "habitual")
CAMPOS_PLAN = ("equipo", "tipo", "frecuencia_meses", "proximo_vencimiento", "proveedor_id", "duracion_minutos",
               "requiere_acceso", "acceso_lo_da", "acceso_unidad_id", "plazo_coordinacion_dias", "plazo_aviso_horas",
               "plazo_escalado_dias", "dias_tolerancia", "avisar_vecinos", "avisar_consejo")


def _activo(datos: FormData) -> bool:
    valor = _campo(datos, "activo")
    if valor not in ("si", "no"):
        raise HTTPException(status_code=422)
    return valor == "si"


def _id_o_404(valor: str) -> int:
    """Un id que no es un número da 404, como uno que no existe o es de otro consorcio."""
    numero = configuracion._id_de(valor)
    if numero is None:
        raise HTTPException(status_code=404)
    return numero


# ------------------------------------------------------------------ proveedores


def _pantalla_proveedores(request: Request, sesion: Sesion, identidad: Identidad, status_code: int = 200,
                          editando: int | None = None, valores: dict | None = None, error: str = "",
                          aviso: str = "") -> Response:
    """`error` es del formulario de alta o edición; `aviso`, de dar de baja o copiar."""
    return pagina(request, "mantenimiento_proveedores.html", sesion, identidad, status_code=status_code,
                  lista=configuracion.proveedores(identidad), para_copiar=configuracion.proveedores_para_copiar(identidad),
                  editando=editando, valores=valores or {}, error=error, aviso=aviso)


def _datos_proveedor(datos: FormData) -> dict:
    return {campo: _campo(datos, campo) for campo in CAMPOS_PROVEEDOR}


@router.get("/mantenimiento/proveedores")
def proveedores(request: Request, sesion: SesionActual, identidad: Administrador) -> Response:
    return _pantalla_proveedores(request, sesion, identidad)


@router.post("/mantenimiento/proveedores", dependencies=POST_ADMINISTRADOR)
def proveedores_alta(request: Request, sesion: SesionActual, identidad: Administrador, datos: Formulario) -> Response:
    valores = _datos_proveedor(datos)
    try:
        configuracion.guardar_proveedor(identidad, valores)
    except configuracion.DatosInvalidos as e:
        return _pantalla_proveedores(request, sesion, identidad, 422, valores=valores, error=str(e))
    return _ir_a("/mantenimiento/proveedores")


@router.post("/mantenimiento/proveedores/copiar", dependencies=POST_ADMINISTRADOR)
def proveedores_copiar(request: Request, sesion: SesionActual, identidad: Administrador,
                       datos: Formulario) -> Response:
    """El proveedor de origen se valida contra las membresías de la persona, no contra el formulario."""
    try:
        copia = configuracion.copiar_proveedor(identidad, _id(_campo(datos, "proveedor_id")))
    except configuracion.DatosInvalidos as e:
        return _pantalla_proveedores(request, sesion, identidad, 422, aviso=str(e))
    if copia is None:
        raise HTTPException(status_code=404)
    return _ir_a("/mantenimiento/proveedores")


@router.get("/mantenimiento/proveedores/{proveedor_id}")
def proveedor_editar(request: Request, proveedor_id: str, sesion: SesionActual, identidad: Administrador) -> Response:
    valores = configuracion.proveedor(identidad, _id_o_404(proveedor_id))
    if valores is None:
        raise HTTPException(status_code=404)
    return _pantalla_proveedores(request, sesion, identidad, editando=valores["id"], valores=valores)


@router.post("/mantenimiento/proveedores/{proveedor_id}", dependencies=POST_ADMINISTRADOR)
def proveedor_guardar(request: Request, proveedor_id: str, sesion: SesionActual, identidad: Administrador,
                      datos: Formulario) -> Response:
    if configuracion.proveedor(identidad, _id(proveedor_id)) is None:
        raise HTTPException(status_code=404)
    valores = _datos_proveedor(datos)
    try:
        configuracion.guardar_proveedor(identidad, valores, _id(proveedor_id))
    except configuracion.DatosInvalidos as e:
        return _pantalla_proveedores(request, sesion, identidad, 422, editando=_id(proveedor_id), valores=valores,
                                     error=str(e))
    return _ir_a("/mantenimiento/proveedores")


@router.post("/mantenimiento/proveedores/{proveedor_id}/activo", dependencies=POST_ADMINISTRADOR)
def proveedor_activo(request: Request, proveedor_id: str, sesion: SesionActual, identidad: Administrador,
                     datos: Formulario) -> Response:
    try:
        cambiado = configuracion.cambiar_activo_proveedor(identidad, _id(proveedor_id), _activo(datos))
    except configuracion.DatosInvalidos as e:
        return _pantalla_proveedores(request, sesion, identidad, 422, aviso=str(e))
    if not cambiado:
        raise HTTPException(status_code=404)
    return _ir_a("/mantenimiento/proveedores")


# ------------------------------------------------------------------ planes


def _pantalla_plan(request: Request, sesion: Sesion, identidad: Identidad, valores: dict, plan_id: int | None = None,
                   status_code: int = 200, error: str = "") -> Response:
    return pagina(request, "mantenimiento_plan.html", sesion, identidad, status_code=status_code,
                  plan_id=plan_id, valores=valores, error=error, quien_da_acceso=configuracion.QUIEN_DA_ACCESO,
                  proveedores=[p for p in configuracion.proveedores(identidad) if p["activo"]],
                  unidades=configuracion.unidades(identidad))


def _datos_plan(datos: FormData) -> dict:
    return {**{campo: _campo(datos, campo) for campo in CAMPOS_PLAN},
            "unidades": [u for u in datos.getlist("unidades") if isinstance(u, str)]}


def _pantalla_planes(request: Request, sesion: Sesion, identidad: Identidad, status_code: int = 200,
                     aviso: str = "") -> Response:
    return pagina(request, "mantenimiento_planes.html", sesion, identidad, status_code=status_code,
                  lista=configuracion.planes(identidad), aviso=aviso)


@router.get("/mantenimiento/planes")
def planes(request: Request, sesion: SesionActual, identidad: Administrador) -> Response:
    return _pantalla_planes(request, sesion, identidad)


@router.get("/mantenimiento/planes/nuevo")
def plan_nuevo(request: Request, sesion: SesionActual, identidad: Administrador) -> Response:
    valores = {campo: str(valor) for campo, valor in configuracion.PLAZOS_POR_DEFECTO.items()}
    valores["dias_tolerancia"] = "0"
    return _pantalla_plan(request, sesion, identidad, valores)


@router.post("/mantenimiento/planes", dependencies=POST_ADMINISTRADOR)
def plan_alta(request: Request, sesion: SesionActual, identidad: Administrador, datos: Formulario) -> Response:
    valores = _datos_plan(datos)
    try:
        configuracion.guardar_plan(identidad, valores)
    except configuracion.DatosInvalidos as e:
        return _pantalla_plan(request, sesion, identidad, valores, status_code=422, error=str(e))
    return _ir_a("/mantenimiento/planes")


@router.get("/mantenimiento/planes/{plan_id}")
def plan_editar(request: Request, plan_id: str, sesion: SesionActual, identidad: Administrador) -> Response:
    valores = configuracion.plan(identidad, _id_o_404(plan_id))
    if valores is None:
        raise HTTPException(status_code=404)
    return _pantalla_plan(request, sesion, identidad, valores, _id_o_404(plan_id))


@router.post("/mantenimiento/planes/{plan_id}", dependencies=POST_ADMINISTRADOR)
def plan_guardar(request: Request, plan_id: str, sesion: SesionActual, identidad: Administrador,
                 datos: Formulario) -> Response:
    if configuracion.plan(identidad, _id(plan_id)) is None:
        raise HTTPException(status_code=404)
    valores = _datos_plan(datos)
    try:
        configuracion.guardar_plan(identidad, valores, _id(plan_id))
    except configuracion.DatosInvalidos as e:
        return _pantalla_plan(request, sesion, identidad, valores, _id(plan_id), 422, str(e))
    return _ir_a("/mantenimiento/planes")


@router.post("/mantenimiento/planes/{plan_id}/activo", dependencies=POST_ADMINISTRADOR)
def plan_activo(request: Request, plan_id: str, sesion: SesionActual, identidad: Administrador,
                datos: Formulario) -> Response:
    try:
        cambiado = configuracion.cambiar_activo_plan(identidad, _id(plan_id), _activo(datos))
    except configuracion.DatosInvalidos as e:
        return _pantalla_planes(request, sesion, identidad, 422, aviso=str(e))
    if not cambiado:
        raise HTTPException(status_code=404)
    return _ir_a("/mantenimiento/planes")


# ------------------------------------------------------------------ tareas


def _pantalla_tareas(request: Request, sesion: Sesion, identidad: Identidad, status_code: int = 200,
                     fecha: str | None = None, error: str = "", resumen: dict | None = None) -> Response:
    hoy = datetime.now(ZONA).date().isoformat()
    return pagina(request, "mantenimiento_tareas.html", sesion, identidad, status_code=status_code,
                  **consulta_tareas.tareas(identidad), estados=consulta_tareas.ROTULOS_ESTADO,
                  motivos=consulta_tareas.ROTULOS_MOTIVO, revision_a_mano=config.web_selector_usuarios,
                  fecha=hoy if fecha is None else fecha, error=error, resumen=resumen)


@router.get("/mantenimiento/tareas")
def tareas(request: Request, sesion: SesionActual, identidad: Administrador, tarea: str = "") -> Response:
    """`?tarea=` es como el Panel entra a una tarea de otro consorcio (ver `DESTINO_VALIDO`)."""
    if tarea:
        return _ir_a(f"/mantenimiento/tareas/{_id_o_404(tarea)}")
    return _pantalla_tareas(request, sesion, identidad)


@router.post("/mantenimiento/tareas/revisar", dependencies=POST_ADMINISTRADOR)
def tareas_revisar(request: Request, sesion: SesionActual, identidad: Administrador, datos: Formulario) -> Response:
    """Solo en la demo (con el selector de usuarios): la revisión diaria de este consorcio, en la fecha elegida."""
    if not config.web_selector_usuarios:
        raise HTTPException(status_code=404)
    fecha = _campo(datos, "fecha")
    try:
        ahora = datetime.combine(date.fromisoformat(fecha), time(8), ZONA)
    except ValueError:
        return _pantalla_tareas(request, sesion, identidad, 422, fecha=fecha, error="Elegí una fecha válida.")
    resumen = revisar_consorcio(identidad.consorcio_id, ahora)
    return _pantalla_tareas(request, sesion, identidad, fecha=fecha, resumen=resumen)


@router.get("/mantenimiento/tareas/{tarea_id}")
def tarea(request: Request, tarea_id: str, sesion: SesionActual, identidad: Administrador) -> Response:
    datos = consulta_tareas.tarea(identidad, _id_o_404(tarea_id))
    if datos is None:
        raise HTTPException(status_code=404)
    return pagina(request, "mantenimiento_tarea.html", sesion, identidad, tarea=datos,
                  estados=consulta_tareas.ROTULOS_ESTADO, motivos=consulta_tareas.ROTULOS_MOTIVO,
                  eventos=consulta_tareas.ROTULOS_EVENTO, actores=consulta_tareas.ROTULOS_ACTOR)


# ------------------------------------------------------------------ agenda y calendario


def _pantalla_agenda(request: Request, sesion: Sesion, identidad: Identidad, status_code: int = 200,
                     horario: list[tuple[str, str]] | None = None, error: str = "") -> Response:
    """`horario` es lo escrito en el formulario cuando se rechazó."""
    return pagina(request, "mantenimiento_agenda.html", sesion, identidad, status_code=status_code, dias=agenda.DIAS,
                  horas=agenda.HORAS, horario=horario or agenda.horario(identidad), error=error,
                  visitas=agenda.proximas_visitas(identidad, datetime.now(ZONA)))


@router.get("/mantenimiento/agenda")
def agenda_visitas(request: Request, sesion: SesionActual, identidad: Administrador) -> Response:
    return _pantalla_agenda(request, sesion, identidad)


@router.post("/mantenimiento/agenda", dependencies=POST_ADMINISTRADOR)
def agenda_guardar(request: Request, sesion: SesionActual, identidad: Administrador, datos: Formulario) -> Response:
    horario = [(_campo(datos, f"desde_{dia}"), _campo(datos, f"hasta_{dia}")) for dia in range(7)]
    try:
        agenda.guardar_horario(identidad, horario)
    except configuracion.DatosInvalidos as e:
        return _pantalla_agenda(request, sesion, identidad, 422, horario, str(e))
    return _ir_a("/mantenimiento/agenda")


@router.get("/mantenimiento/calendario")
def calendario(request: Request, sesion: SesionActual, identidad: Administrador, semana: str = "") -> Response:
    """`semana` es cualquier día de la semana a mostrar; si no es una fecha válida o está fuera de rango, se muestra
    la actual. En los extremos del rango no hay flecha."""
    ahora = datetime.now(ZONA)
    actual = ahora.date() - timedelta(days=ahora.weekday())
    primera = actual - timedelta(weeks=agenda.SEMANAS_CALENDARIO)
    ultima = actual + timedelta(weeks=agenda.SEMANAS_CALENDARIO)
    try:
        lunes = date.fromisoformat(semana)
        lunes -= timedelta(days=lunes.weekday())
    except ValueError:
        lunes = actual
    if not primera <= lunes <= ultima:
        lunes = actual
    anterior = lunes - timedelta(weeks=1) if lunes > primera else None
    siguiente = lunes + timedelta(weeks=1) if lunes < ultima else None
    return pagina(request, "mantenimiento_calendario.html", sesion, identidad, anterior=anterior, siguiente=siguiente,
                  nombres=agenda.DIAS, rotulos=agenda.ROTULOS_CASILLA, **agenda.calendario(identidad, lunes, ahora))
