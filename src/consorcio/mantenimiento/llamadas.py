"""Llamada al proveedor con Twilio (demo). Le ofrece un horario libre con anticipación (`horario_a_ofrecer`): con 1 o
"sí" se confirma con la misma herramienta que usa el agente (`Herramientas.confirmar_visita`: la misma validación, el
interruptor y los avisos); con 2, "no" o sin respuesta, se le pide que coordine por el link que le compartió la
administración. Además se intenta un SMS con el link al chat de esa tarea (`portal.link_de_tarea`; el permanente no
cambia), que puede no salir (`_sms`). Al publicarse un pedido, también se intenta por SMS (`mandar_pedido`).

Twilio llama a las URLs de `web/twilio.py` (públicas, con la firma validada), que traen el token propio de la llamada:
- `iniciar`: elige el horario, guarda la llamada y le pide a Twilio que llame.
- `voz`: la pregunta. `responder`: lo que marcó o dijo; vacío, se repite una vez y después se intenta el SMS.
- `estado`: el statusCallback; si no atendió, estuvo ocupado o falló, también se intenta el SMS.
Una llamada que ya no está `iniciada` no se procesa de nuevo. Cada paso, y cada SMS, queda en la conversación de la tarea
(evento `llamada`), que ven la administración, el proveedor y el agente. Las llamadas a Twilio van fuera de la transacción.
"""
from __future__ import annotations

import logging
import re
import secrets
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..almacen.postgres import (
    Consorcio,
    LlamadaProveedor,
    PlanMantenimiento,
    Proveedor,
    Tarea,
    crear_tablas,
    engine,
)
from ..auth.seguridad import hash_token
from ..config import config
from ..identidad import Identidad
from ..texto import normalizar
from . import agenda, portal
from .agenda import DIAS, FERIADOS
from .configuracion import DatosInvalidos
from .conversacion import AlmacenBase, _evento, _tarea_de, contexto_de_tarea
from .herramientas import Herramientas, fecha_texto
from .tareas import ZONA

log = logging.getLogger("consorcio.mantenimiento")

EN_CURSO = timedelta(minutes=5)  # mientras tanto no se puede llamar de nuevo
# El horario que se ofrece: el primero libre desde el segundo día hábil después de hoy (sin sábados, domingos ni feriados)
# y desde las 10, siempre antes de la fecha límite. Si no hay ninguno así, el primero libre
DIAS_HABILES_DE_ANTICIPACION = 2
DESDE_LAS = time(10)
ESPERA_SEGUNDOS = 8
MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre",
         "diciembre")
# Para decirlo con su artículo: "por la revisión mensual del ascensor". Un valor que no está en las listas va tal cual
TIPO_HABLADO = {"Revisión mensual": "la revisión mensual", "Control y recarga": "el control y recarga",
                "Limpieza y desinfección": "la limpieza y desinfección",
                "Desinfección y desratización": "la desinfección y desratización",
                "Destapación preventiva": "la destapación preventiva", "Inspección técnica": "la inspección técnica",
                "Service preventivo": "el service preventivo"}
EQUIPO_HABLADO = {"Ascensor": "del ascensor", "Tanque de agua": "del tanque de agua", "Bombas de agua": "de las bombas de agua",
                  "Matafuegos": "de los matafuegos", "Espacios comunes": "de los espacios comunes",
                  "Unidades": "de las unidades", "Cocheras y sótano": "de las cocheras y el sótano",
                  "Terraza": "de la terraza", "Portón": "del portón", "Instalación eléctrica": "de la instalación eléctrica",
                  "Instalación de gas": "de la instalación de gas", "Cañerías y desagües": "de las cañerías y desagües",
                  "Caldera": "de la caldera"}

PREGUNTA = ("Hola, te llamamos de la administración del {edificio} por {trabajo}. ¿Podés venir {fecha}? Si podés, decí sí o "
            "presioná 1. Si no, decí no o presioná 2.")
CONFIRMADA = "Listo, quedó confirmado {fecha}. ¡Gracias!"
PROPUESTA = "Listo, le pasamos {fecha} a la administración, que lo confirma por el chat. ¡Gracias!"
NO_SIRVE = "Ese horario ya no está disponible."
NO_HAY_PROBLEMA = "No hay problema."
AL_PORTAL = "Entrá al link que te compartió la administración: ahí podés elegir otro horario o escribirnos. ¡Gracias!"
SMS = "Hola, te escribimos de la administración del {edificio} por {trabajo}. Coordiná el día y la hora por acá: {link}"
PEDIDO_SMS = ("Hola, te escribimos de la administración del {edificio} por {trabajo}. Se puede hacer hasta el {limite}. "
              "Coordiná el día y la hora por acá: {link}")

OFRECIDO = "Llamada: se ofreció el {fecha}"
ACEPTO = "Aceptó por teléfono"
PEDIDO_ENVIADO = "Pedido enviado por SMS"
SMS_ENVIADO = "Se le mandó un SMS con el link al chat de este pedido"
SMS_NO_SALIO = "No se pudo mandar el SMS"
POR_EL_PORTAL = "se le pidió que coordine por el portal"
# Lo que queda en la conversación cuando no se confirma: los tres primeros, por lo que contestó en la llamada; el resto,
# por el statusCallback (no hubo con quién hablar)
SIN_CONFIRMAR = {"rechazada": f"No aceptó por teléfono: {POR_EL_PORTAL}",
                 "no_sirve": f"Aceptó, pero el horario ya no estaba libre: {POR_EL_PORTAL}",
                 "sin_respuesta": f"No respondió: {POR_EL_PORTAL}", "no-answer": "No atendió", "busy": "Estuvo ocupado",
                 "completed": "Cortó sin responder", "failed": "La llamada no se pudo hacer",
                 "canceled": "La llamada no se pudo hacer"}
NO_SE_PUDO_LLAMAR = "No se pudo hacer la llamada"
# Lo que la administración puede corregir, por código de error de Twilio (twilio.com/docs/api/errors)
CREDENCIALES = "Twilio rechazó las credenciales: revisá TWILIO_ACCOUNT_SID y TWILIO_AUTH_TOKEN."
ORIGEN = "Twilio no acepta el número de origen: TWILIO_NUMERO tiene que ser un número de la cuenta, con formato +…."
FORMATO = "Twilio no acepta el teléfono del proveedor: revisá el formato en Proveedores."
ERRORES_TWILIO = {
    20003: CREDENCIALES,
    21210: ORIGEN, 21212: ORIGEN,
    21219: ("La cuenta de prueba de Twilio solo llama a números verificados: verificá el teléfono del proveedor en la consola "
            "de Twilio (Verified Caller IDs)."),
    21215: ("Twilio no tiene habilitadas las llamadas a ese país: activalo en la consola de Twilio, en los permisos "
            "geográficos de voz (Geo Permissions)."),
    21211: FORMATO, 21217: FORMATO,
}


class LlamadaNoEncontrada(LookupError):
    """El token no es de ninguna llamada."""


def _cliente():
    from twilio.rest import Client

    return Client(config.twilio_account_sid, config.twilio_auth_token)


def _error_twilio(e: Exception) -> str:
    """Para el log: código, estado HTTP y mensaje de Twilio. Sin la URL (lleva el SID de la cuenta), y con los números de
    teléfono y los SID tapados."""
    mensaje = re.sub(r"\+?\d[\d ()-]{6,}\d", "<número>", str(getattr(e, "msg", "")))
    mensaje = re.sub(r"\b[A-Z]{2}[0-9a-f]{32}\b", "<sid>", mensaje)
    return f"{type(e).__name__} código={getattr(e, 'code', None)} http={getattr(e, 'status', None)} mensaje={mensaje!r}"


def url(token: str, paso: str) -> str:
    return f"{config.url_publica.rstrip('/')}/twilio/llamadas/{token}/{paso}"


# ------------------------------------------------------------------ lo que se dice


def _hora_hablada(h: datetime) -> str:
    hora = h.hour % 12 or 12
    franja = "de la mañana" if h.hour < 12 else "del mediodía" if h.hour == 12 else "de la tarde" if h.hour < 20 else "de la noche"
    minutos = {0: "", 15: " y cuarto", 30: " y media"}.get(h.minute, f" y {h.minute}")
    return f"{'la' if hora == 1 else 'las'} {hora}{minutos} {franja}"


def fecha_hablada(inicio: datetime) -> str:
    """"el viernes 4 de diciembre a las 2 de la tarde": la voz lee los números."""
    i = inicio.astimezone(ZONA)
    return f"el {DIAS[i.weekday()].lower()} {i.day} de {MESES[i.month - 1]} a {_hora_hablada(i)}"


def _trabajo(plan: PlanMantenimiento) -> str:
    tipo = TIPO_HABLADO.get(plan.tipo, f"el {plan.tipo.lower()}")
    return f"{tipo} {EQUIPO_HABLADO.get(plan.equipo, f'del {plan.equipo.lower()}')}"


def _link(s: Session, tarea: Tarea) -> str:
    return f"{config.url_publica.rstrip('/')}/proveedor/pedido/{portal.link_de_tarea(s, tarea)}"


def _edificio(nombre: str) -> str:
    """El nombre del consorcio como se dice: sin lo que va entre paréntesis ("Edificio Las Palmeras (demo)")."""
    return re.sub(r"\s*\([^)]*\)", "", nombre).strip()


def _datos(s: Session, llamada: LlamadaProveedor) -> tuple[Tarea, PlanMantenimiento, Proveedor, str]:
    tarea = s.scalars(select(Tarea).where(Tarea.id == llamada.tarea_id).with_for_update()).one()
    edificio = _edificio(s.get(Consorcio, tarea.consorcio_id).nombre)
    return tarea, s.get(PlanMantenimiento, tarea.plan_id), s.get(Proveedor, tarea.proveedor_id), edificio


def _twiml_pregunta(token: str, texto: str, intento: int) -> str:
    from twilio.twiml.voice_response import VoiceResponse

    r = VoiceResponse()
    pregunta = r.gather(input="dtmf speech", num_digits=1, timeout=ESPERA_SEGUNDOS, speech_timeout="auto", language="es-US",
                        hints="sí, no", action=f"{url(token, 'respuesta')}?intento={intento}", method="POST",
                        action_on_empty_result=True)
    pregunta.say(texto, voice=config.twilio_voz, language="es-US")
    return str(r)


def _twiml_decir(texto: str | None) -> str:
    from twilio.twiml.voice_response import VoiceResponse

    r = VoiceResponse()
    if texto:
        r.say(texto, voice=config.twilio_voz, language="es-US")
    r.hangup()
    return str(r)


def _respuesta(digitos: str, habla: str) -> str | None:
    """"si", "no" o None. Una tecla manda; si habló, vale la primera de las dos palabras que dijo."""
    if digitos in ("1", "2"):
        return "si" if digitos == "1" else "no"
    palabra = re.search(r"\b(si|no)\b", normalizar(habla))
    return palabra.group(1) if palabra else None


# ------------------------------------------------------------------ desde el detalle de la tarea


def _dias_habiles_despues(dia: date, dias: int) -> date:
    while dias:
        dia += timedelta(days=1)
        if dia.weekday() < 5 and dia not in FERIADOS:
            dias -= 1
    return dia


def horario_a_ofrecer(libres: list[datetime], ahora: datetime) -> datetime:
    """De los horarios libres (en hora de Buenos Aires, hasta la fecha límite), el que se ofrece por teléfono."""
    desde = _dias_habiles_despues(ahora.astimezone(ZONA).date(), DIAS_HABILES_DE_ANTICIPACION)
    return next((h for h in libres if h.date() >= desde and h.time() >= DESDE_LAS), libres[0])


def se_puede_llamar(estado: str, telefono: str | None) -> bool:
    return config.twilio_configurado and estado == "esperando_proveedor" and bool(telefono)


def de_la_tarea(tarea_id: int, estado: str, telefono: str | None, ahora: datetime) -> dict:
    """Lo que muestra el detalle de la tarea. `estado`: el de la última llamada de los últimos minutos ("llamando", "en
    curso" o "terminada"), o None. `boton`: si va "Llamar al proveedor"; no va mientras hay una llamada en curso."""
    crear_tablas()
    with Session(engine()) as s:
        ultima = s.scalars(select(LlamadaProveedor).where(LlamadaProveedor.tarea_id == tarea_id,
                                                          LlamadaProveedor.creado_en > ahora - EN_CURSO)
                           .order_by(LlamadaProveedor.id.desc()).limit(1)).first()
    if ultima is None:
        visible = None
    else:
        visible = "terminada" if ultima.estado != "iniciada" else "en curso" if ultima.atendida_en else "llamando"
    return {"estado": visible, "boton": se_puede_llamar(estado, telefono) and visible not in ("llamando", "en curso")}


def iniciar(identidad: Identidad, tarea_id: int, ahora: datetime) -> int:
    """Elige el horario (`horario_a_ofrecer`, con la duración de la tarea), lo deja en la conversación y pide la llamada.
    Devuelve el id de la llamada."""
    token = secrets.token_urlsafe(32)
    crear_tablas()
    with Session(engine()) as s, s.begin():
        tarea = _tarea_de(s, identidad, tarea_id)
        telefono = s.get(Proveedor, tarea.proveedor_id).telefono
        if not se_puede_llamar(tarea.estado, telefono):
            raise DatosInvalidos("Solo se llama a un proveedor con teléfono, con la tarea esperando su respuesta.")
        if s.scalar(select(LlamadaProveedor.id).where(LlamadaProveedor.tarea_id == tarea.id, LlamadaProveedor.estado == "iniciada",
                                                      LlamadaProveedor.creado_en > ahora - EN_CURSO).limit(1)):
            raise DatosInvalidos("Ya hay una llamada en curso para esta tarea.")
        libres = agenda.horarios_libres(s, tarea.consorcio_id, tarea.id, ahora)
        if not libres:
            raise DatosInvalidos("No hay horarios libres para ofrecer.")
        ofrecido = horario_a_ofrecer(libres, ahora)
        llamada = LlamadaProveedor(consorcio_id=tarea.consorcio_id, tarea_id=tarea.id, inicio_ofrecido=ofrecido,
                                   token_hash=hash_token(token), creado_en=ahora)
        s.add(llamada)
        s.flush()
        _evento(s, tarea, "llamada", "sistema", OFRECIDO.format(fecha=fecha_texto(ofrecido)), ahora,
                final={"llamada_id": llamada.id, "resultado": "ofrecida"})
        llamada_id = llamada.id
    try:
        # Solo estos cuatro: una cuenta de prueba rechaza otros parámetros ("trial accounts have limited parameter access").
        # Por defecto, Twilio pide la URL y avisa el estado final con POST
        sid = _cliente().calls.create(to=telefono, from_=config.twilio_numero, url=url(token, "voz"),
                                      status_callback=url(token, "estado")).sid
    except Exception as e:
        log.warning("no se pudo llamar al proveedor (tarea %s): %s", tarea_id, _error_twilio(e))
        with Session(engine()) as s, s.begin():
            llamada = s.get(LlamadaProveedor, llamada_id)
            llamada.estado = "fallida"
            _evento(s, s.get(Tarea, tarea_id), "llamada", "sistema", NO_SE_PUDO_LLAMAR, ahora,
                    final={"llamada_id": llamada_id, "resultado": "fallida"})
        raise DatosInvalidos(ERRORES_TWILIO.get(getattr(e, "code", None), "No se pudo hacer la llamada. Probá de nuevo más tarde.")) from e
    with Session(engine()) as s, s.begin():
        s.get(LlamadaProveedor, llamada_id).sid = sid
    return llamada_id


# ------------------------------------------------------------------ lo que pide Twilio


def _llamada(s: Session, token: str) -> LlamadaProveedor:
    llamada = s.scalars(select(LlamadaProveedor).where(LlamadaProveedor.token_hash == hash_token(token))
                        .with_for_update()).first()
    if llamada is None:
        raise LlamadaNoEncontrada
    return llamada


def es_de_la_llamada(token: str, cuenta: str, llamada_sid: str) -> bool:
    """Para los pedidos que Twilio manda sin firma (`web/twilio.py`): el token tiene que ser de una llamada, y el AccountSid
    y el CallSid, los de esa llamada."""
    if not (cuenta and llamada_sid) or cuenta != config.twilio_account_sid:
        return False
    crear_tablas()
    with Session(engine()) as s:
        return s.scalar(select(LlamadaProveedor.sid).where(LlamadaProveedor.token_hash == hash_token(token))) == llamada_sid


def voz(token: str) -> str:
    crear_tablas()
    with Session(engine()) as s, s.begin():
        llamada = _llamada(s, token)
        if llamada.estado != "iniciada":
            return _twiml_decir(None)
        llamada.atendida_en = llamada.atendida_en or datetime.now(ZONA)  # Twilio pide la TwiML cuando atiende
        _, plan, _, edificio = _datos(s, llamada)
        return _twiml_pregunta(token, PREGUNTA.format(edificio=edificio, trabajo=_trabajo(plan),
                                                      fecha=fecha_hablada(llamada.inicio_ofrecido)), 1)


def _sin_confirmar(s: Session, llamada: LlamadaProveedor, motivo: str, ahora: datetime) -> tuple[int, str, str]:
    """Deja la llamada cerrada y el evento, y crea el link de la tarea. Devuelve la tarea, a qué teléfono y qué SMS mandar,
    después de la transacción."""
    tarea, plan, proveedor, edificio = _datos(s, llamada)
    llamada.estado = {"rechazada": "rechazada", "no_sirve": "rechazada", "failed": "fallida", "canceled": "fallida"}.get(
        motivo, "sin_respuesta")
    llamada.respondida_en = ahora
    link = _link(s, tarea)
    _evento(s, tarea, "llamada", "sistema", SIN_CONFIRMAR[motivo], ahora,
            final={"llamada_id": llamada.id, "resultado": "no_sirve" if motivo == "no_sirve" else llamada.estado})
    return tarea.id, proveedor.telefono, SMS.format(edificio=edificio, trabajo=_trabajo(plan), link=link)


def _mandar_sms(telefono: str, texto: str) -> bool:
    try:
        _cliente().messages.create(to=telefono, from_=config.twilio_numero, body=texto)
    except Exception as e:  # el link quedó creado y la llamada, registrada: la administración lo ve en la conversación
        log.warning("no se pudo mandar el SMS al proveedor: %s", _error_twilio(e))
        return False
    return True


def _sms(tarea_id: int, telefono: str, texto: str, ahora: datetime, si_sale: str) -> None:
    """El SMS es un intento extra, después de la transacción. Si sale, `si_sale` queda en la conversación. Si Twilio lo
    rechaza (una cuenta de prueba no deja mandar mensajes propios: 572006), quedan una línea en el log y "No se pudo
    mandar el SMS". Nada de eso frena lo demás."""
    enviado = _mandar_sms(telefono, texto)
    try:
        with Session(engine()) as s, s.begin():
            _evento(s, s.get(Tarea, tarea_id), "llamada", "sistema", si_sale if enviado else SMS_NO_SALIO, ahora,
                    final={"resultado": "sms" if enviado else "sms_fallido"})
    except Exception:
        log.exception("no se pudo registrar el SMS de la tarea %s", tarea_id)


def mandar_pedido(tarea_id: int, ahora: datetime) -> None:
    """Recién publicado el pedido, se lo manda por SMS con el link de la tarea, si el proveedor tiene teléfono y Twilio
    está configurado. Va después de la transacción de la publicación; si falla, queda registrado y no frena nada."""
    if not config.twilio_configurado:
        return
    try:
        with Session(engine()) as s, s.begin():
            tarea = s.get(Tarea, tarea_id)
            plan, telefono = s.get(PlanMantenimiento, tarea.plan_id), s.get(Proveedor, tarea.proveedor_id).telefono
            if not telefono:
                return
            limite = agenda.fecha_limite(tarea.vencimiento, plan.dias_tolerancia, ahora.astimezone(ZONA).date())
            texto = PEDIDO_SMS.format(edificio=_edificio(s.get(Consorcio, tarea.consorcio_id).nombre),
                                      trabajo=_trabajo(plan), limite=f"{limite:%d/%m/%Y}", link=_link(s, tarea))
        _sms(tarea_id, telefono, texto, ahora, PEDIDO_ENVIADO)
    except Exception:
        log.exception("no se pudo mandar por SMS el pedido de la tarea %s", tarea_id)


def responder(token: str, digitos: str, habla: str, intento: int, ahora: datetime) -> str:
    """Lo que marcó o dijo el proveedor. Devuelve la TwiML."""
    crear_tablas()
    sms = None
    with Session(engine()) as s, s.begin():
        llamada = _llamada(s, token)
        if llamada.estado != "iniciada":
            return _twiml_decir(None)
        respuesta = _respuesta(digitos, habla)
        if respuesta is None and intento < 2:
            _, plan, _, edificio = _datos(s, llamada)
            return _twiml_pregunta(token, PREGUNTA.format(edificio=edificio, trabajo=_trabajo(plan),
                                                          fecha=fecha_hablada(llamada.inicio_ofrecido)), intento + 1)
        if respuesta == "si":
            tarea = _datos(s, llamada)[0]
            h = None
            if tarea.estado == "esperando_proveedor":  # si no, se confirmó o cambió por otro lado
                h = Herramientas(contexto_de_tarea(s, tarea, ahora), AlmacenBase(s, tarea, ahora))
                h.confirmar_visita(f"{llamada.inicio_ofrecido.astimezone(ZONA):%Y-%m-%d %H:%M}")
            if h and h.guardado:
                llamada.estado, llamada.respondida_en = "aceptada", ahora
                _evento(s, tarea, "llamada", "sistema", ACEPTO, ahora, final={"llamada_id": llamada.id, "resultado": "aceptada"})
                fecha = fecha_hablada(llamada.inicio_ofrecido)
                return _twiml_decir((PROPUESTA if h.guardado[1] else CONFIRMADA).format(fecha=fecha))
            sms, dicho = _sin_confirmar(s, llamada, "no_sirve", ahora), f"{NO_SIRVE} {AL_PORTAL}"
        else:
            motivo = "rechazada" if respuesta == "no" else "sin_respuesta"
            sms, dicho = _sin_confirmar(s, llamada, motivo, ahora), f"{NO_HAY_PROBLEMA} {AL_PORTAL}"
    _sms(*sms, ahora, SMS_ENVIADO)
    return _twiml_decir(dicho)


def estado(token: str, estado_llamada: str, ahora: datetime) -> None:
    """El statusCallback, al terminar la llamada. Si nadie la respondió (no atendió, ocupado, falló o cortó antes), se
    intenta el SMS."""
    crear_tablas()
    with Session(engine()) as s, s.begin():
        llamada = _llamada(s, token)
        if llamada.estado != "iniciada":
            return
        sms = _sin_confirmar(s, llamada, estado_llamada if estado_llamada in SIN_CONFIRMAR else "sin_respuesta", ahora)
    _sms(*sms, ahora, SMS_ENVIADO)
