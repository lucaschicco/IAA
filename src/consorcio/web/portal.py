"""Portal del proveedor (`/proveedor/<token>`), sin login: sus pedidos y una conversación en cada uno. El link de una
sola tarea, el que va por SMS (`/proveedor/pedido/<token>`), abre directo ese chat y no muestra los demás pedidos.

No pide sesión, así que no pasa por la redirección a `/entrar`. El token del link es la autorización y el CSRF se ata a
él, no a una sesión. Cualquier token que no sirve y cualquier tarea que no es suya dan la misma página, con 404: la del
portal, no la de error general, que sin sesión muestra la bienvenida para vecinos. La lógica está en
`mantenimiento/portal.py`.
"""
from __future__ import annotations

import hmac
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response

from ..mantenimiento import conversacion, portal
from ..mantenimiento.configuracion import _id_de
from ..mantenimiento.tareas import ZONA
from .rutas import Formulario, _campo, _ir_a, limitar_formulario, plantillas
from .sesion import token_csrf_proveedor

router = APIRouter()


class _NoValido(Exception):
    """Token que no sirve o tarea que no es del proveedor."""


def _no_valido(request: Request) -> Response:
    return plantillas.TemplateResponse(request, "portal_invalido.html", {}, status_code=404)


def _proveedor(token: str) -> portal.ProveedorDelLink:
    proveedor = portal.proveedor_del_link(token) if len(token) <= 100 else None
    if proveedor is None:
        raise _NoValido
    return proveedor


def _pedido_del_link(token: str) -> tuple[portal.ProveedorDelLink, int]:
    encontrado = portal.pedido_del_link(token) if len(token) <= 100 else None
    if encontrado is None:
        raise _NoValido
    return encontrado


def _tarea_id(valor: str) -> int:
    numero = _id_de(valor)
    if numero is None:
        raise _NoValido
    return numero


def _fragmento(request: Request, plantilla: str, status_code: int = 200, **datos) -> Response:
    """Lo que pide `conversacion.js`: solo los mensajes nuevos, o el aviso. La cabecera le dice que es un fragmento."""
    return plantillas.TemplateResponse(request, plantilla, datos, status_code=status_code, headers={"X-Fragmento": "1"})


def _desde(request: Request) -> int | None:
    """Cuántos mensajes ya muestra la página, si el pedido viene de `conversacion.js`."""
    valor = request.headers.get("X-Fragmento", "")
    return int(valor) if valor.isdecimal() and len(valor) < 6 else None


def _pantalla_pedido(request: Request, proveedor: portal.ProveedorDelLink, tarea_id: int, aqui: str, volver: str | None,
                     status_code: int = 200, aviso: str = "", texto: str = "") -> Response:
    """`aqui` es la dirección del chat (a donde se escribe) y `volver`, la de todos sus pedidos: None con el link de una
    sola tarea."""
    datos = portal.pedido(proveedor, tarea_id)
    if datos is None:
        raise _NoValido
    return plantillas.TemplateResponse(request, "portal_pedido.html", {
        "proveedor": proveedor, "aqui": aqui, "volver": volver, "pedido": datos, "aviso": aviso, "texto": texto,
        "csrf": token_csrf_proveedor(proveedor.token_hash), "maximo": conversacion.MAX_MENSAJE,
    }, status_code=status_code)


@router.get("/proveedor/{token}")
def inicio(request: Request, token: str) -> Response:
    try:
        proveedor = _proveedor(token)
    except _NoValido:
        return _no_valido(request)
    return plantillas.TemplateResponse(request, "portal_inicio.html", {
        "proveedor": proveedor, "token": token, **portal.pedidos(proveedor)})


@router.get("/proveedor/{token}/tareas/{tarea_id}")
def ver_pedido(request: Request, token: str, tarea_id: str) -> Response:
    try:
        numero = _tarea_id(tarea_id)
        return _pantalla_pedido(request, _proveedor(token), numero, f"/proveedor/{token}/tareas/{numero}", f"/proveedor/{token}")
    except _NoValido:
        return _no_valido(request)


@router.post("/proveedor/{token}/tareas/{tarea_id}", dependencies=[Depends(limitar_formulario)])
def escribir(request: Request, token: str, tarea_id: str, datos: Formulario) -> Response:
    try:
        proveedor, numero = _proveedor(token), _tarea_id(tarea_id)
    except _NoValido:
        return _no_valido(request)
    return _escribir(request, proveedor, numero, datos, f"/proveedor/{token}/tareas/{numero}", f"/proveedor/{token}")


@router.get("/proveedor/pedido/{token}")
def ver_pedido_del_link(request: Request, token: str) -> Response:
    try:
        proveedor, numero = _pedido_del_link(token)
        return _pantalla_pedido(request, proveedor, numero, f"/proveedor/pedido/{token}", None)
    except _NoValido:
        return _no_valido(request)


@router.post("/proveedor/pedido/{token}", dependencies=[Depends(limitar_formulario)])
def escribir_del_link(request: Request, token: str, datos: Formulario) -> Response:
    try:
        proveedor, numero = _pedido_del_link(token)
    except _NoValido:
        return _no_valido(request)
    return _escribir(request, proveedor, numero, datos, f"/proveedor/pedido/{token}", None)


def _escribir(request: Request, proveedor: portal.ProveedorDelLink, numero: int, datos: Formulario, aqui: str,
              volver: str | None) -> Response:
    enviado = _campo(datos, "csrf").encode("utf-8", "replace")
    if not hmac.compare_digest(enviado, token_csrf_proveedor(proveedor.token_hash).encode()):
        raise HTTPException(status_code=403)
    texto, desde = _campo(datos, "mensaje"), _desde(request)
    try:
        aviso = portal.escribir(proveedor, numero, texto, datetime.now(ZONA))
    except conversacion.TareaNoDisponible:
        return _no_valido(request)
    except portal.PedidoCerrado:
        aviso, codigo = "Este pedido está cerrado: ya no se puede escribir.", 409
    else:
        codigo = 429 if aviso in (portal.SIN_CUPO_MINUTO, portal.SIN_CUPO_DIA) else 422
    if desde is not None:  # con JavaScript: sin recargar
        if aviso:
            return _fragmento(request, "_conv_aviso.html", codigo, aviso=aviso)
        mensajes = portal.pedido(proveedor, numero)["mensajes"]
        return _fragmento(request, "_conv_mensajes.html", mensajes=mensajes[desde:], ancla=False, para_admin=False)
    if aviso:
        return _pantalla_pedido(request, proveedor, numero, aqui, volver, codigo, aviso, texto if codigo != 409 else "")
    return _ir_a(f"{aqui}#ultimo")
