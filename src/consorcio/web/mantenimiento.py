"""Rutas del mantenimiento: proveedores (con el link a su portal), planes (en pantalla, "mantenimientos programados"),
tareas (con su conversación, sus avisos y las acciones de la administración), agenda y calendario de visitas. El portal del
proveedor, que no tiene login, está en `portal.py`. Solo la administración del consorcio elegido; el resto recibe 403, como en las otras pantallas de
administración. Un id de otro consorcio da 404. Las excepciones son `/avisos`, la pantalla de los vecinos y el consejo, y
`/mantenimiento/consejo`, la del consejo, donde la administración recibe 403; el comprobante de una tarea lo ven la
administración y el consejo.

La lógica y las validaciones están en `mantenimiento/`: acá solo se lee el formulario y se elige la pantalla.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from starlette.datastructures import FormData, UploadFile

from ..almacen import crudos
from ..identidad import Identidad
from ..mantenimiento import (
    agenda,
    avisos,
    cierre,
    configuracion,
    consulta_tareas,
    conversacion,
    demo,
    llamadas,
    portal,
)
from ..mantenimiento.interpretacion import InterpretacionCierre
from ..mantenimiento.revision_diaria import ZONA, revisar_consorcio
from .rutas import (
    MARGEN_MULTIPART,
    POST_ADMINISTRADOR,
    Administrador,
    Formulario,
    Miembro,
    _campo,
    _exigir_longitud,
    _id,
    _ir_a,
    pagina,
    plantillas,
)
from .sesion import Sesion, SesionActual, exigir_administrador, token_csrf, verificar_csrf

router = APIRouter()


def limitar_comprobante(request: Request) -> None:
    _exigir_longitud(request, cierre.MAX_COMPROBANTE + MARGEN_MULTIPART)


POST_CON_COMPROBANTE = [Depends(exigir_administrador), Depends(limitar_comprobante), Depends(verificar_csrf)]

CAMPOS_PROVEEDOR = ("nombre", "rubro", "contacto", "telefono", "habitual")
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
                          aviso: str = "", link_nuevo: dict | None = None) -> Response:
    """`error` es del formulario de alta o edición; `aviso`, de dar de baja o copiar. `link_nuevo` se muestra una sola vez."""
    return pagina(request, "mantenimiento_proveedores.html", sesion, identidad, status_code=status_code,
                  lista=configuracion.proveedores(identidad), para_copiar=configuracion.proveedores_para_copiar(identidad),
                  editando=editando, valores=valores or {}, error=error, aviso=aviso,
                  con_link=portal.con_link_activo(identidad), link_nuevo=link_nuevo, rubros=configuracion.RUBROS,
                  cumplimiento=consulta_tareas.cumplimiento(identidad))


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


@router.post("/mantenimiento/proveedores/{proveedor_id}/link", dependencies=POST_ADMINISTRADOR)
def proveedor_link(request: Request, proveedor_id: str, sesion: SesionActual, identidad: Administrador) -> Response:
    """El link al portal del proveedor, que se ve una sola vez. Generar otro anula el anterior."""
    token = portal.generar_link(identidad, _id(proveedor_id))
    if token is None:
        raise HTTPException(status_code=404)
    url = f"{str(request.base_url).rstrip('/')}/proveedor/{token}"
    return _pantalla_proveedores(request, sesion, identidad, link_nuevo={"proveedor_id": _id(proveedor_id), "url": url})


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
    """Los proveedores del rubro del equipo van primero; `programado.js` los reordena al cambiar el equipo."""
    rubro = configuracion.RUBRO_DEL_EQUIPO.get(valores.get("equipo", ""))
    proveedores = sorted((p for p in configuracion.proveedores(identidad) if p["activo"]),
                         key=lambda p: (p["rubro"] != rubro, p["nombre"]))
    return pagina(request, "mantenimiento_plan.html", sesion, identidad, status_code=status_code,
                  plan_id=plan_id, valores=valores, error=error, quien_da_acceso=configuracion.QUIEN_DA_ACCESO,
                  proveedores=proveedores, unidades=configuracion.unidades(identidad), equipos=configuracion.EQUIPOS,
                  tipos=configuracion.TIPOS, rubro_del_equipo=configuracion.RUBRO_DEL_EQUIPO)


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
                     fecha: str | None = None, error: str = "", resumen: dict | None = None,
                     reinicio: dict | None = None, error_reinicio: str = "", panel: int | None = None,
                     error_panel: str = "") -> Response:
    """`panel`: la tarea cuyo panel lateral se abre al cargar; `error_panel`, el motivo de una acción del panel que no
    se pudo hacer."""
    hoy = datetime.now(ZONA).date().isoformat()
    return pagina(request, "mantenimiento_tareas.html", sesion, identidad, status_code=status_code,
                  **consulta_tareas.tareas(identidad), estados=consulta_tareas.ROTULOS_ESTADO,
                  motivos=consulta_tareas.ROTULOS_MOTIVO, revision_a_mano=demo.habilitada(),
                  fecha=hoy if fecha is None else fecha, error=error, resumen=resumen,
                  aprobar_fechas=conversacion.aprobar_fechas(identidad), reinicio=reinicio, error_reinicio=error_reinicio,
                  panel=panel, error_panel=error_panel)


@router.get("/mantenimiento/tareas")
def tareas(request: Request, sesion: SesionActual, identidad: Administrador, tarea: str = "") -> Response:
    """`?tarea=<id>`: la lista con el panel lateral de esa tarea abierto (la conversación). Así entran la Bandeja, el
    Panel (también a una tarea de otro consorcio: ver `DESTINO_VALIDO`) y las acciones del panel."""
    return _pantalla_tareas(request, sesion, identidad, panel=_id_o_404(tarea) if tarea else None)


@router.post("/mantenimiento/tareas/aprobacion", dependencies=POST_ADMINISTRADOR)
def tareas_aprobacion(identidad: Administrador, datos: Formulario) -> Response:
    """El interruptor "quiero aprobar las fechas y los avisos antes de que salgan"."""
    conversacion.cambiar_aprobar_fechas(identidad, _activo(datos))
    return _ir_a("/mantenimiento/tareas")


@router.post("/mantenimiento/tareas/revisar", dependencies=POST_ADMINISTRADOR)
def tareas_revisar(request: Request, sesion: SesionActual, identidad: Administrador, datos: Formulario) -> Response:
    """Solo en modo demo (`demo.habilitada`): la revisión diaria de este consorcio, en la fecha elegida."""
    if not demo.habilitada():
        raise HTTPException(status_code=404)
    fecha = _campo(datos, "fecha")
    try:
        ahora = datetime.combine(date.fromisoformat(fecha), time(8), ZONA)
    except ValueError:
        return _pantalla_tareas(request, sesion, identidad, 422, fecha=fecha, error="Elegí una fecha válida.")
    resumen = revisar_consorcio(identidad.consorcio_id, ahora)
    return _pantalla_tareas(request, sesion, identidad, fecha=fecha, resumen=resumen)


@router.post("/mantenimiento/tareas/reiniciar-demo", dependencies=POST_ADMINISTRADOR)
def tareas_reiniciar_demo(request: Request, sesion: SesionActual, identidad: Administrador, datos: Formulario) -> Response:
    """Solo en la demo y solo en un consorcio de la demo: borra sus tareas y vuelve los vencimientos a los de la siembra."""
    try:
        if _campo(datos, "confirmar") != "si":
            demo.reiniciar([])  # igual controla que sea la demo: si no, 404
            return _pantalla_tareas(request, sesion, identidad, 422, error_reinicio="Marcá la casilla para confirmar.")
        reinicio = demo.reiniciar([identidad.consorcio_id])
    except demo.DemoNoDisponible as e:
        raise HTTPException(status_code=404) from e
    return _pantalla_tareas(request, sesion, identidad, reinicio=reinicio)


def _pantalla_tarea(request: Request, sesion: Sesion, identidad: Identidad, tarea_id: int, status_code: int = 200,
                    error: str = "", valores: dict | None = None, paso_cierre: dict | None = None) -> Response:
    """`error` y `valores` son de la acción que se rechazó. `paso_cierre`: lo que se entendió del cierre, para confirmar."""
    datos = consulta_tareas.tarea(identidad, tarea_id)
    if datos is None:
        raise HTTPException(status_code=404)
    return pagina(request, "mantenimiento_tarea.html", sesion, identidad, status_code=status_code, tarea=datos,
                  estados=consulta_tareas.ROTULOS_ESTADO, motivos=consulta_tareas.ROTULOS_MOTIVO,
                  eventos=consulta_tareas.ROTULOS_EVENTO, actores=consulta_tareas.ROTULOS_ACTOR, error=error,
                  valores=valores or {}, maximo=conversacion.MAX_MENSAJE, maximo_aviso=avisos.MAX_TEXTO,
                  paso_cierre=paso_cierre, resultados=cierre.RESULTADOS, con_bucket=crudos.configurado(),
                  maximo_observacion=cierre.MAX_OBSERVACION)


def _version(datos) -> str:
    """Para saber si cambió lo que se muestra: el navegador la manda al consultar y, si es la misma, no se reemplaza nada."""
    return hashlib.sha256(json.dumps(datos, default=str, sort_keys=True).encode()).hexdigest()[:16]


def _vivo(datos: dict) -> dict:
    """Lo que usan las partes del panel que se actualizan solas (`_tarea_partes.html`): la llamada, la versión y cada
    cuántos segundos consultar: 3 con una llamada en curso, 10 con la tarea abierta; cerrada, ninguno."""
    llamada = llamadas.de_la_tarea(datos["id"], datos["estado"], datos["telefono_proveedor"], datetime.now(ZONA))
    en_curso = llamada["estado"] in ("llamando", "en curso")
    return {"llamada": llamada, "version": _version([datos, llamada]),
            "cada": None if not datos["abierta"] else 3 if en_curso else 10}


@router.get("/mantenimiento/tareas/{tarea_id}")
def tarea(request: Request, tarea_id: str, sesion: SesionActual, identidad: Administrador) -> Response:
    return _pantalla_tarea(request, sesion, identidad, _id_o_404(tarea_id))


@router.get("/mantenimiento/tareas/{tarea_id}/vivo")
def tarea_vivo(request: Request, tarea_id: str, sesion: SesionActual, identidad: Administrador, v: str = "") -> Response:
    """Lo que consulta el panel lateral para actualizarse solo: 204 si no cambió nada desde la versión `v`."""
    datos = consulta_tareas.tarea(identidad, _id_o_404(tarea_id))
    if datos is None:
        raise HTTPException(status_code=404)
    vivo = _vivo(datos)
    if vivo["version"] == v:
        return Response(status_code=204)
    return plantillas.TemplateResponse(request, "_tarea_vivo.html", {
        "tarea": datos, "estados": consulta_tareas.ROTULOS_ESTADO, "motivos": consulta_tareas.ROTULOS_MOTIVO,
        "csrf": token_csrf(sesion), **vivo})


@router.get("/mantenimiento/tareas/{tarea_id}/panel")
def tarea_panel(request: Request, tarea_id: str, sesion: SesionActual, identidad: Administrador) -> Response:
    """El panel lateral de la lista: la conversación, el cuadro para responder y "Llamar al proveedor"."""
    datos = consulta_tareas.tarea(identidad, _id_o_404(tarea_id))
    if datos is None:
        raise HTTPException(status_code=404)
    return plantillas.TemplateResponse(request, "_tarea_panel.html", {
        "tarea": datos, "estados": consulta_tareas.ROTULOS_ESTADO, "motivos": consulta_tareas.ROTULOS_MOTIVO,
        "csrf": token_csrf(sesion), "maximo": conversacion.MAX_MENSAJE, **_vivo(datos)})


def _accion(request: Request, sesion: Sesion, identidad: Identidad, tarea_id: str, hacer, valores: dict | None = None,
            ancla: str = "", desde_el_panel: bool = False) -> Response:
    """Una acción de la administración sobre la tarea: si no se puede, la misma pantalla con el motivo. Las del panel
    lateral vuelven a la lista con el panel abierto; las demás, al detalle."""
    numero = _id(tarea_id)
    try:
        hacer(numero, datetime.now(ZONA))
    except (conversacion.TareaNoDisponible, avisos.AvisoNoDisponible) as e:
        raise HTTPException(status_code=404) from e
    except configuracion.DatosInvalidos as e:
        if desde_el_panel:
            return _pantalla_tareas(request, sesion, identidad, 422, panel=numero, error_panel=str(e))
        return _pantalla_tarea(request, sesion, identidad, numero, 422, str(e), valores)
    if desde_el_panel:
        return _ir_a(f"/mantenimiento/tareas?tarea={numero}")
    return _ir_a(f"/mantenimiento/tareas/{numero}" + (f"#{ancla}" if ancla else ""))


@router.post("/mantenimiento/tareas/{tarea_id}/responder", dependencies=POST_ADMINISTRADOR)
def tarea_responder(request: Request, tarea_id: str, sesion: SesionActual, identidad: Administrador,
                    datos: Formulario) -> Response:
    """Con una tarea escalada, la casilla "devolver" la retoma (el formulario va sin JavaScript: cambia el estado)."""
    texto, devolver = _campo(datos, "mensaje"), _campo(datos, "devolver") == "si"
    desde = request.headers.get("X-Fragmento", "")
    if not (desde.isdecimal() and len(desde) < 6):
        return _accion(request, sesion, identidad, tarea_id,
                       lambda t, ahora: conversacion.responder(identidad, t, texto, ahora, devolver), desde_el_panel=True)
    # Con JavaScript (conversacion.js): sin recargar, solo los mensajes nuevos o el motivo
    numero = _id(tarea_id)
    cabecera = {"X-Fragmento": "1"}
    try:
        conversacion.responder(identidad, numero, texto, datetime.now(ZONA))
    except conversacion.TareaNoDisponible as e:
        raise HTTPException(status_code=404) from e
    except configuracion.DatosInvalidos as e:
        return plantillas.TemplateResponse(request, "_conv_aviso.html", {"aviso": str(e)}, status_code=422, headers=cabecera)
    mensajes = consulta_tareas.tarea(identidad, numero)["conversacion"][int(desde):]
    return plantillas.TemplateResponse(request, "_conv_mensajes.html", {"mensajes": mensajes, "ancla": False, "para_admin": True},
                                       headers=cabecera)


@router.post("/mantenimiento/tareas/{tarea_id}/llamar", dependencies=POST_ADMINISTRADOR)
def tarea_llamar(request: Request, tarea_id: str, sesion: SesionActual, identidad: Administrador) -> Response:
    """Llama al proveedor con Twilio y le ofrece el primer horario libre (`mantenimiento/llamadas.py`)."""
    return _accion(request, sesion, identidad, tarea_id, lambda t, ahora: llamadas.iniciar(identidad, t, ahora),
                   desde_el_panel=True)


@router.post("/mantenimiento/tareas/{tarea_id}/aprobar-fecha", dependencies=POST_ADMINISTRADOR)
def tarea_aprobar_fecha(request: Request, tarea_id: str, sesion: SesionActual, identidad: Administrador) -> Response:
    return _accion(request, sesion, identidad, tarea_id, lambda t, ahora: conversacion.aprobar_fecha(identidad, t, ahora),
                   desde_el_panel=True)


@router.post("/mantenimiento/tareas/{tarea_id}/no-aceptar-fecha", dependencies=POST_ADMINISTRADOR)
def tarea_no_aceptar_fecha(request: Request, tarea_id: str, sesion: SesionActual, identidad: Administrador) -> Response:
    return _accion(request, sesion, identidad, tarea_id, lambda t, ahora: conversacion.no_aceptar_fecha(identidad, t, ahora),
                   desde_el_panel=True)


@router.post("/mantenimiento/tareas/{tarea_id}/fecha", dependencies=POST_ADMINISTRADOR)
def tarea_fecha(request: Request, tarea_id: str, sesion: SesionActual, identidad: Administrador,
                datos: Formulario) -> Response:
    fecha, hora = _campo(datos, "fecha"), _campo(datos, "hora")
    return _accion(request, sesion, identidad, tarea_id,
                   lambda t, ahora: conversacion.cargar_fecha(identidad, t, fecha, hora, ahora), {"fecha": fecha, "hora": hora})


@router.post("/mantenimiento/tareas/{tarea_id}/retomar", dependencies=POST_ADMINISTRADOR)
def tarea_retomar(request: Request, tarea_id: str, sesion: SesionActual, identidad: Administrador,
                  datos: Formulario) -> Response:
    texto = _campo(datos, "mensaje")
    return _accion(request, sesion, identidad, tarea_id, lambda t, ahora: conversacion.retomar(identidad, t, texto, ahora),
                   {"retomar": texto})


@router.post("/mantenimiento/tareas/{tarea_id}/cancelar", dependencies=POST_ADMINISTRADOR)
def tarea_cancelar(request: Request, tarea_id: str, sesion: SesionActual, identidad: Administrador) -> Response:
    return _accion(request, sesion, identidad, tarea_id, lambda t, ahora: conversacion.cancelar(identidad, t, ahora))


@router.post("/mantenimiento/tareas/{tarea_id}/avisos/{aviso_id}/aprobar", dependencies=POST_ADMINISTRADOR)
def tarea_aviso_aprobar(request: Request, tarea_id: str, aviso_id: str, sesion: SesionActual, identidad: Administrador,
                        datos: Formulario) -> Response:
    """Guarda el texto y lo aprueba: con el interruptor apagado ya estaba aprobado, y solo cambia el texto."""
    numero, texto = _id(aviso_id), _campo(datos, "texto")
    return _accion(request, sesion, identidad, tarea_id, lambda t, ahora: avisos.aprobar(identidad, t, numero, texto, ahora),
                   ancla="avisos")


@router.post("/mantenimiento/tareas/{tarea_id}/avisos/{aviso_id}/retirar", dependencies=POST_ADMINISTRADOR)
def tarea_aviso_retirar(request: Request, tarea_id: str, aviso_id: str, sesion: SesionActual, identidad: Administrador) -> Response:
    numero = _id(aviso_id)
    return _accion(request, sesion, identidad, tarea_id, lambda t, ahora: avisos.retirar(identidad, t, numero), ancla="avisos")


# ------------------------------------------------------------------ cierre de la visita y comprobante


def _archivo(datos: FormData) -> bytes | None:
    """El comprobante, si se eligió uno. Se lee uno más que el máximo, para saber si se pasa."""
    archivo = datos.get("comprobante")
    if not isinstance(archivo, UploadFile) or not archivo.filename:
        return None
    return archivo.file.read(cierre.MAX_COMPROBANTE + 1)


@router.post("/mantenimiento/tareas/{tarea_id}/cierre", dependencies=POST_CON_COMPROBANTE)
def tarea_cierre(request: Request, tarea_id: str, sesion: SesionActual, identidad: Administrador,
                 datos: Formulario) -> Response:
    """Primer paso: interpreta lo que contó la administración y sube el comprobante. No toca la tarea: muestra lo que se
    entendió para confirmarlo o corregirlo."""
    numero, texto = _id(tarea_id), _campo(datos, "texto")
    try:
        contenido = _archivo(datos)
        propuesto = cierre.interpretar(identidad, numero, texto)
        comprobante = "" if contenido is None else cierre.subir_comprobante(identidad, contenido)
    except conversacion.TareaNoDisponible as e:
        raise HTTPException(status_code=404) from e
    except configuracion.DatosInvalidos as e:
        return _pantalla_tarea(request, sesion, identidad, numero, 422, str(e), {"texto_cierre": texto})
    return _pantalla_tarea(request, sesion, identidad, numero, paso_cierre={
        "texto": texto, "propuesto": propuesto, "comprobante": comprobante,
        "observacion": propuesto.observacion[:cierre.MAX_OBSERVACION] if propuesto else ""})


def _propuesto(datos: FormData) -> InterpretacionCierre | None:
    resultado = _campo(datos, "propuesto_resultado")
    if resultado not in cierre.RESULTADOS:
        return None
    return InterpretacionCierre(resultado=resultado, observacion=_campo(datos, "propuesto_observacion")[:300])


@router.post("/mantenimiento/tareas/{tarea_id}/cierre/confirmar", dependencies=POST_ADMINISTRADOR)
def tarea_cierre_confirmar(request: Request, tarea_id: str, sesion: SesionActual, identidad: Administrador,
                           datos: Formulario) -> Response:
    """Segundo paso: vale el resultado que eligió la administración."""
    numero = _id(tarea_id)
    paso = {"texto": _campo(datos, "texto"), "propuesto": _propuesto(datos), "comprobante": _campo(datos, "comprobante"),
            "observacion": _campo(datos, "observacion")}
    try:
        cierre.confirmar(identidad, numero, paso["texto"], _campo(datos, "resultado"), paso["propuesto"], paso["comprobante"],
                         datetime.now(ZONA), paso["observacion"])
    except conversacion.TareaNoDisponible as e:
        raise HTTPException(status_code=404) from e
    except configuracion.DatosInvalidos as e:
        return _pantalla_tarea(request, sesion, identidad, numero, 422, str(e), paso_cierre=paso)
    return _ir_a(f"/mantenimiento/tareas/{numero}")


@router.post("/mantenimiento/tareas/{tarea_id}/cerrar", dependencies=POST_ADMINISTRADOR)
def tarea_cerrar(request: Request, tarea_id: str, sesion: SesionActual, identidad: Administrador) -> Response:
    return _accion(request, sesion, identidad, tarea_id, lambda t, ahora: cierre.cerrar_como_realizada(identidad, t, ahora))


@router.post("/mantenimiento/tareas/{tarea_id}/comprobante", dependencies=POST_CON_COMPROBANTE)
def tarea_comprobante_adjuntar(request: Request, tarea_id: str, sesion: SesionActual, identidad: Administrador,
                               datos: Formulario) -> Response:
    """Después del cierre, a una tarea realizada sin comprobante."""
    contenido = _archivo(datos)

    def adjuntar(numero: int, ahora: datetime) -> None:
        if contenido is None:
            raise configuracion.DatosInvalidos("Elegí el archivo del comprobante.")
        cierre.adjuntar(identidad, numero, cierre.subir_comprobante(identidad, contenido), ahora)

    return _accion(request, sesion, identidad, tarea_id, adjuntar)


@router.get("/mantenimiento/tareas/{tarea_id}/comprobante")
def tarea_comprobante(tarea_id: str, identidad: Miembro) -> Response:
    """Lo ven la administración y el consejo del consorcio; un vecino recibe 403 y una tarea de otro consorcio da 404."""
    if not (identidad.es_administracion or "consejo" in identidad.roles):
        raise HTTPException(status_code=403)
    archivo = cierre.leer(identidad, _id_o_404(tarea_id))
    if archivo is None:
        raise HTTPException(status_code=404)
    contenido, tipo, extension = archivo
    return Response(contenido, media_type=tipo, headers={
        "Content-Disposition": f'inline; filename="comprobante.{extension}"', "Cache-Control": "private, no-store"})


# ------------------------------------------------------------------ vista del consejo


@router.get("/mantenimiento/consejo")
def consejo(request: Request, sesion: SesionActual, identidad: Miembro) -> Response:
    """Solo para mirar. Propietarios, inquilinos y la administración (que tiene sus pantallas) reciben 403."""
    if identidad.es_administracion or "consejo" not in identidad.roles:
        raise HTTPException(status_code=403)
    return pagina(request, "mantenimiento_consejo.html", sesion, identidad,
                  **consulta_tareas.consejo(identidad, datetime.now(ZONA)))


# ------------------------------------------------------------------ avisos de los vecinos y el consejo


@router.get("/avisos")
def avisos_del_vecino(request: Request, sesion: SesionActual, identidad: Miembro) -> Response:
    """Lo más nuevo primero. Los no leídos quedan leídos al verlos, así que el número del menú ya sale actualizado."""
    if identidad.es_administracion:
        raise HTTPException(status_code=403)
    lista = avisos.del_vecino(identidad, datetime.now(ZONA))
    return pagina(request, "avisos.html", sesion, identidad, lista=lista)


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
