"""Las URLs que llama Twilio durante la llamada al proveedor (`mantenimiento/llamadas.py`).

Públicas, sin login ni CSRF, y solo POST. El token del camino es el de la llamada, secreto: va solo a Twilio y en la base
queda su hash.
- Con la cabecera `X-Twilio-Signature`, la firma tiene que ser válida: se calcula con el Auth Token y la URL pública, la que
  llamó Twilio (detrás del túnel el servidor ve otra).
- Sin la cabecera: Twilio pide la TwiML (`voz`, y por las dudas `respuesta`) sin firmar en una cuenta de prueba. Esos dos se
  aceptan solo si el AccountSid es el nuestro y el CallSid es el de la llamada de ese token. El `estado` llega firmado y la
  exige siempre.
Todo rechazo queda en el log y contesta una TwiML que corta, nunca la página de la web: 404 sin Twilio configurado o con
un token que no es de ninguna llamada, 403 si no pasa la validación. La TwiML va como `text/xml`.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response

from ..config import config
from ..mantenimiento import llamadas
from ..mantenimiento.tareas import ZONA
from .rutas import Formulario, _campo, limitar_formulario

router = APIRouter()
log = logging.getLogger("consorcio.mantenimiento")

CORTAR = '<?xml version="1.0" encoding="UTF-8"?><Response><Hangup/></Response>'


def _cortar(status_code: int) -> Response:
    return Response(CORTAR, status_code=status_code, media_type="text/xml")


def _rechazo(request: Request, datos: Formulario, token: str, sin_firma: bool) -> Response | None:
    """None si el pedido es de Twilio; si no, la respuesta. `sin_firma`: si se acepta sin la cabecera, con el CallSid."""
    from twilio.request_validator import RequestValidator

    if not config.twilio_configurado:
        return _cortar(404)
    publica = config.url_publica.rstrip("/") + request.url.path + (f"?{request.url.query}" if request.url.query else "")
    parametros = {clave: valor for clave, valor in datos.items() if isinstance(valor, str)}
    firma = request.headers.get("X-Twilio-Signature", "")
    sin_token = re.sub(r"/llamadas/[^/]+/", "/llamadas/<token>/", publica)
    if firma and RequestValidator(config.twilio_auth_token).validate(publica, parametros, firma):
        return None
    if not firma and sin_firma and llamadas.es_de_la_llamada(token, _campo(datos, "AccountSid"), _campo(datos, "CallSid")):
        log.info("pedido de Twilio sin firma aceptado por el CallSid de la llamada: %s", sin_token)
        return None
    # Para ver en la demo por qué no coincide: la URL contra la que se validó (sin el token de la llamada) y la que vio el
    # servidor
    log.warning("firma de Twilio rechazada: url_validada=%s, host=%s, con_firma=%s, parametros=%s", sin_token,
                request.headers.get("host"), bool(firma), sorted(parametros))
    return _cortar(403)


def _twiml(hacer) -> Response:
    try:
        return Response(hacer(), media_type="text/xml")
    except llamadas.LlamadaNoEncontrada:
        return _cortar(404)


@router.post("/twilio/llamadas/{token}/voz", dependencies=[Depends(limitar_formulario)])
def voz(request: Request, token: str, datos: Formulario) -> Response:
    return _rechazo(request, datos, token, sin_firma=True) or _twiml(lambda: llamadas.voz(token))


@router.post("/twilio/llamadas/{token}/respuesta", dependencies=[Depends(limitar_formulario)])
def respuesta(request: Request, token: str, datos: Formulario, turno: int = 1, silencios: int = 0,
              vuelta: int = 0) -> Response:
    """`SpeechResult`: lo que dijo, vacío si calló. `turno`, `silencios` y `vuelta` (las veces que Twilio volvió a pedir
    el resultado del mismo turno) los pone la TwiML anterior."""
    return _rechazo(request, datos, token, sin_firma=True) or _twiml(lambda: llamadas.responder(
        token, _campo(datos, "SpeechResult"), max(1, min(turno, llamadas.MAX_TURNOS)),
        max(0, min(silencios, llamadas.SILENCIOS - 1)), max(0, vuelta), datetime.now(ZONA)))


@router.post("/twilio/llamadas/{token}/estado", dependencies=[Depends(limitar_formulario)])
def estado(request: Request, token: str, datos: Formulario) -> Response:
    """El statusCallback: `CallStatus` es completed, busy, no-answer, failed o canceled. Llega firmado: la exige siempre."""
    return _rechazo(request, datos, token, sin_firma=False) or _twiml(
        lambda: llamadas.estado(token, _campo(datos, "CallStatus"), datetime.now(ZONA)) or "")
