"""Llamada al proveedor con Twilio (demo): una conversación por voz con el mismo agente del chat. La llamada se presenta y
ofrece un horario libre con anticipación (`horario_a_ofrecer`); después, cada cosa que dice el proveedor se procesa como un
mensaje del portal (`conversacion.procesar_mensaje`, con el canal teléfono): el mismo agente, las mismas herramientas y
validaciones, los mismos estados, escalados, avisos, interruptor y tope de gasto. La respuesta del agente se dice por voz
y se escucha otra vez, hasta que:
- se guardó una fecha: se dice la respuesta, con la fecha hablada, y corta;
- escaló o quedó una pregunta para la administración: se dice la respuesta del agente (la que queda en el chat; si vino
  vacía, la fija `coordinador.ESCALADA_POR_TELEFONO`) y corta;
- el agente dio por terminada la conversación (`cortar_llamada`: el proveedor se despidió y no queda nada pendiente): se
  dice su respuesta y corta;
- calló dos veces seguidas, se llegó a `MAX_TURNOS` o el agente falló o no respondió a tiempo: se le pide que siga por el
  link (`AL_PORTAL`).
Lo que dijo el proveedor (marcado "por teléfono") y lo que le contestó el agente quedan en la conversación de la tarea. Si
no se acordó una fecha, además se intenta un SMS con el link al chat de esa tarea (`portal.link_de_tarea`; el permanente
no cambia), que puede no salir (`_sms`). Al publicarse un pedido, también se intenta por SMS (`mandar_pedido`).

Twilio llama a las URLs de `web/twilio.py` (públicas, con la firma validada), que traen el token propio de la llamada:
- `iniciar`: elige el horario, guarda la llamada y le pide a Twilio que llame.
- `voz`: la presentación. `responder`: lo que dijo. El turno corre aparte: Twilio corta cada pedido a los pocos segundos
  (en la prueba real, a los 5 o 6) y el agente tarda más, así que cada pedido espera `ESPERA_POR_PEDIDO` y, si el turno
  no terminó, contesta con un `Redirect` a la misma URL para que Twilio vuelva a preguntar. Si el turno pasa de
  `ESPERA_TURNO`, la llamada termina con el link y el `estado` cierra lo que falte.
- `estado`: el statusCallback; si no atendió, estuvo ocupado, falló o cortó sin acordar, también se intenta el SMS.
La respuesta de un turno no espera ni el SMS ni el texto del aviso a los vecinos de una visita confirmada: van en segundo
plano (`_en_segundo_plano`, `avisos.redactar_despues`).
Una llamada que ya no está `iniciada` no se procesa de nuevo. Cada paso, y cada SMS, queda en la conversación de la tarea
(evento `llamada`), que ven la administración, el proveedor y el agente. Las llamadas a Twilio van fuera de la transacción.
"""
from __future__ import annotations

import logging
import re
import secrets
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as SinRespuestaATiempo
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..almacen.postgres import (
    ESTADOS_TAREA_ABIERTA,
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
from . import agenda, avisos, conversacion, portal
from .agenda import FERIADOS
from .configuracion import DatosInvalidos
from .conversacion import _evento, _tarea_de
from .herramientas import fecha_hablada, fecha_texto
from .tareas import ZONA

log = logging.getLogger("consorcio.mantenimiento")

EN_CURSO = timedelta(minutes=5)  # mientras tanto no se puede llamar de nuevo
# El horario que se ofrece: el primero libre desde el segundo día hábil después de hoy (sin sábados, domingos ni feriados)
# y desde las 10, siempre antes de la fecha límite. Si no hay ninguno así, el primero libre
DIAS_HABILES_DE_ANTICIPACION = 2
DESDE_LAS = time(10)
ESPERA_SEGUNDOS = 8  # lo que se espera a que empiece a hablar
ESPERA_POR_PEDIDO = 3.5  # segundos que espera cada pedido de Twilio por el turno: Twilio corta la conexión a los ~5
ESPERA_TURNO = 12  # segundos de un turno, sumando las vueltas; después, la llamada termina con el link
MAX_TURNOS = 6  # cosas que dice el proveedor en una llamada; después sigue por el link
SILENCIOS = 2  # seguidos, cortan la llamada
IDIOMA_RECONOCIMIENTO = "es-AR"  # lo que dice el proveedor; la voz que habla es es-US (Polly.Lupe)
PISTAS = ("sí, no, me sirve, lunes, martes, miércoles, jueves, viernes, sábado, mañana, pasado mañana, a la mañana, "
          "a la tarde, al mediodía, a las nueve, a las diez, a las once, a las doce, a la una, a las dos, a las tres, "
          "a las cuatro, a las cinco, y media")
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

PREGUNTA = ("Hola, te llamamos de la administración del {edificio} por {trabajo}. Tenemos lugar {fecha}. ¿Te sirve, o qué "
            "día y hora te queda bien?")
NO_TE_ESCUCHE = "No te escuché. ¿Qué día y hora te queda bien?"
UN_SEGUNDO = "Dame un segundo."  # mientras el agente piensa, antes del primer Redirect del turno
AL_PORTAL = "Entrá al link que te compartió la administración: ahí podés elegir otro horario o escribirnos. ¡Gracias!"
SMS = "Hola, te escribimos de la administración del {edificio} por {trabajo}. Coordiná el día y la hora por acá: {link}"
PEDIDO_SMS = ("Hola, te escribimos de la administración del {edificio} por {trabajo}. Se puede hacer hasta el {limite}. "
              "Coordiná el día y la hora por acá: {link}")

OFRECIDO = "Llamada: se ofreció el {fecha}"
PEDIDO_ENVIADO = "Pedido enviado por SMS"
SMS_ENVIADO = "Se le mandó un SMS con el link al chat de este pedido"
POR_EL_PORTAL = "se le pidió que coordine por el portal"
# Lo que queda en la conversación cuando no se acuerda una fecha: los cinco primeros, por cómo terminó la conversación por
# voz ("administracion": se dijo la respuesta del agente; "derivada": falló y se le dijo `AL_PORTAL`; "despedida": el
# agente cortó con `cortar_llamada`, y en las novedades cuenta como sin acuerdo); el resto, por el statusCallback (no hubo
# con quién hablar, o cortó)
SIN_CONFIRMAR = {"administracion": "La llamada quedó para la administración",
                 "derivada": f"La llamada quedó para la administración: {POR_EL_PORTAL}",
                 "sin_acuerdo": f"Sin acuerdo después de {MAX_TURNOS} respuestas por teléfono: {POR_EL_PORTAL}",
                 "despedida": "Se despidió sin acordar una fecha",
                 "sin_respuesta": f"No respondió: {POR_EL_PORTAL}", "no-answer": "No atendió", "busy": "Estuvo ocupado",
                 "completed": "Cortó sin acordar una fecha", "failed": "La llamada no se pudo hacer",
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

_turnos = ThreadPoolExecutor(max_workers=4, thread_name_prefix="llamada")  # los turnos, aparte del pedido de Twilio
_en_curso: dict[str, Future] = {}  # el turno de cada llamada, por token, mientras Twilio vuelve a preguntar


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


def _twiml_preguntar(token: str, texto: str, turno: int, silencios: int) -> str:
    """Dice `texto` y escucha. Sin respuesta, Twilio igual llama a `respuesta`, con `SpeechResult` vacío."""
    from twilio.twiml.voice_response import VoiceResponse

    r = VoiceResponse()
    escucha = r.gather(input="speech", timeout=ESPERA_SEGUNDOS, speech_timeout="auto", language=IDIOMA_RECONOCIMIENTO,
                       hints=PISTAS, action=f"{url(token, 'respuesta')}?turno={turno}&silencios={silencios}",
                       method="POST", action_on_empty_result=True)
    escucha.say(texto, voice=config.twilio_voz, language="es-US")
    return str(r)


def _twiml_volver(token: str, turno: int, silencios: int, vuelta: int) -> str:
    """Que Twilio vuelva a pedir el resultado del turno. La primera vez del turno dice `UN_SEGUNDO`; después, nada."""
    from twilio.twiml.voice_response import VoiceResponse

    r = VoiceResponse()
    if vuelta == 1:
        r.say(UN_SEGUNDO, voice=config.twilio_voz, language="es-US")
    r.redirect(f"{url(token, 'respuesta')}?turno={turno}&silencios={silencios}&vuelta={vuelta}", method="POST")
    return str(r)


def _twiml_decir(texto: str | None) -> str:
    from twilio.twiml.voice_response import VoiceResponse

    r = VoiceResponse()
    if texto:
        r.say(texto, voice=config.twilio_voz, language="es-US")
    r.hangup()
    return str(r)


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
        return _twiml_preguntar(token, PREGUNTA.format(edificio=edificio, trabajo=_trabajo(plan),
                                                       fecha=fecha_hablada(llamada.inicio_ofrecido)), 1, 0)


def _sin_confirmar(s: Session, llamada: LlamadaProveedor, motivo: str, ahora: datetime) -> tuple[int, str, str] | None:
    """Deja la llamada cerrada y el evento, y crea el link de la tarea. Devuelve la tarea, a qué teléfono y qué SMS mandar,
    después de la transacción. Si la tarea ya tiene una fecha guardada (un turno que se pasó del tiempo y terminó
    guardándola), la llamada queda `aceptada`, sin evento ni SMS, y devuelve None."""
    tarea, plan, proveedor, edificio = _datos(s, llamada)
    llamada.respondida_en = ahora
    if tarea.estado in ("confirmada", "fecha_propuesta"):
        llamada.estado = "aceptada"
        return None
    llamada.estado = "fallida" if motivo in ("failed", "canceled") else "sin_respuesta"
    link = _link(s, tarea)
    _evento(s, tarea, "llamada", "sistema", SIN_CONFIRMAR[motivo], ahora,
            final={"llamada_id": llamada.id,
                   "resultado": "sin_acuerdo" if motivo == "despedida"
                   else motivo if motivo in ("administracion", "derivada", "sin_acuerdo") else llamada.estado})
    return tarea.id, proveedor.telefono, SMS.format(edificio=edificio, trabajo=_trabajo(plan), link=link)


def _mandar_sms(telefono: str, texto: str) -> bool:
    try:
        _cliente().messages.create(to=telefono, from_=config.twilio_numero, body=texto)
    except Exception as e:  # el link quedó creado y la llamada, registrada: el SMS es solo un intento extra
        log.warning("no se pudo mandar el SMS al proveedor: %s", _error_twilio(e))
        return False
    return True


def _sms(tarea_id: int, telefono: str, texto: str, ahora: datetime, si_sale: str) -> None:
    """El SMS es un intento extra, después de la transacción. Si sale, `si_sale` queda en la conversación. Si Twilio lo
    rechaza (una cuenta de prueba no deja mandar mensajes propios: 572006), queda solo la línea del log: la conversación
    la ve el proveedor. Nada de eso frena lo demás."""
    if not _mandar_sms(telefono, texto):
        return
    try:
        with Session(engine()) as s, s.begin():
            _evento(s, s.get(Tarea, tarea_id), "llamada", "sistema", si_sale, ahora, final={"resultado": "sms"})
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


def _en_segundo_plano(funcion, *argumentos) -> None:
    """Lo que la respuesta de la llamada no espera: el SMS y el texto del aviso a los vecinos."""
    _turnos.submit(funcion, *argumentos)


def _cerrar(token: str, motivo: str, ahora: datetime) -> None:
    """`aceptada` si se guardó una fecha; si no, `_sin_confirmar` y el SMS, en segundo plano. Si mientras tanto la cerró
    el statusCallback, no hace nada."""
    sms = None
    with Session(engine()) as s, s.begin():
        llamada = _llamada(s, token)
        if llamada.estado != "iniciada":
            return
        if motivo == "aceptada":
            llamada.estado, llamada.respondida_en = "aceptada", ahora
        else:
            sms = _sin_confirmar(s, llamada, motivo, ahora)
    if sms:
        _en_segundo_plano(_sms, *sms, ahora, SMS_ENVIADO)


def _procesar(tarea_id: int, texto: str, ahora: datetime):
    """Lo que dijo, como un mensaje del portal. None si la tarea ya no está abierta o si algo falló: como en el portal, el
    mensaje queda como pregunta para la administración."""
    try:
        with Session(engine()) as s, s.begin():
            tarea = s.scalars(select(Tarea).where(Tarea.id == tarea_id).with_for_update()).one()
            if tarea.estado not in ESTADOS_TAREA_ABIERTA:
                return None
            return conversacion.procesar_mensaje(s, tarea, texto, ahora, canal="telefono")
    except Exception:
        log.exception("no se pudo procesar lo que dijo el proveedor por teléfono en la tarea %s", tarea_id)
        conversacion.guardar_sin_procesar(tarea_id, texto, ahora, canal="telefono")
        return None


def fin_del_turno(r) -> str | None:
    """Si la llamada termina después de lo que hizo el agente, cómo (para `_cerrar`); None si sigue. También la usan los
    guiones (`guiones.py`)."""
    if r and r.guardado:  # se dice la respuesta, que termina con la línea fija de la fecha, hablada
        return "aceptada"
    if r is None or r.error:  # falló: queda como pregunta para la administración y se le pide que siga por el link
        return "derivada"
    if r.motivo or r.resumen:  # escaló o le pasó algo a la administración: se dice lo que contestó el agente
        return "administracion"
    if r.cortar:  # el agente dio por terminada la conversación: se dice su despedida y corta
        return "despedida"
    return None


def _turno(token: str, habla: str, turno: int, silencios: int, ahora: datetime) -> str:
    crear_tablas()
    with Session(engine()) as s, s.begin():
        llamada = _llamada(s, token)
        if llamada.estado != "iniciada":
            return _twiml_decir(None)
        tarea_id = llamada.tarea_id
    habla = habla.replace("\x00", "").strip()[:conversacion.MAX_MENSAJE]
    if not habla:
        if silencios + 1 < SILENCIOS:
            return _twiml_preguntar(token, NO_TE_ESCUCHE, turno, silencios + 1)
        _cerrar(token, "sin_respuesta", ahora)
        return _twiml_decir(AL_PORTAL)
    r = _procesar(tarea_id, habla, ahora)
    fin = fin_del_turno(r)
    if fin:
        _cerrar(token, fin, ahora)
        if fin == "aceptada":
            _en_segundo_plano(avisos.redactar_despues, tarea_id, ahora)  # el aviso nació con la plantilla, sin publicar
        return _twiml_decir(AL_PORTAL if fin == "derivada" else r.respuesta)
    if turno >= MAX_TURNOS:
        _cerrar(token, "sin_acuerdo", ahora)
        return _twiml_decir(AL_PORTAL)
    return _twiml_preguntar(token, r.respuesta, turno + 1, 0)


def responder(token: str, habla: str, turno: int, silencios: int, vuelta: int, ahora: datetime) -> str:
    """Lo que dijo el proveedor (`habla`, vacío si calló), en el turno `turno` y con `silencios` seguidos antes. Devuelve
    la TwiML. En la vuelta 0, el pedido del `Gather`, el turno arranca aparte; en las siguientes (`_twiml_volver`) solo se
    espera su resultado. Cada pedido espera como mucho `ESPERA_POR_PEDIDO`. Si el turno no termina en `ESPERA_TURNO`,
    la llamada termina con el link y el turno sigue: lo que haga el agente queda en la conversación, y el statusCallback
    cierra la llamada y manda el SMS si no se guardó una fecha."""
    if vuelta == 0:
        _en_curso[token] = _turnos.submit(_turno, token, habla, turno, silencios, ahora)
    pendiente = _en_curso.get(token)
    if pendiente is None:  # no hay un turno en curso (por ejemplo, se reinició la web)
        return _twiml_decir(AL_PORTAL)
    try:
        twiml = pendiente.result(timeout=ESPERA_POR_PEDIDO)
    except SinRespuestaATiempo:
        if (vuelta + 2) * ESPERA_POR_PEDIDO <= ESPERA_TURNO:
            return _twiml_volver(token, turno, silencios, vuelta + 1)
        log.warning("el turno de la llamada no respondió en %s s: se corta con el link", ESPERA_TURNO)
        twiml = _twiml_decir(AL_PORTAL)
    _en_curso.pop(token, None)
    return twiml


def estado(token: str, estado_llamada: str, ahora: datetime) -> None:
    """El statusCallback, al terminar la llamada. Si no se cerró antes (no atendió, ocupado, falló o cortó sin acordar),
    se intenta el SMS, salvo que la tarea ya tenga una fecha guardada (`_sin_confirmar`)."""
    crear_tablas()
    with Session(engine()) as s, s.begin():
        llamada = _llamada(s, token)
        if llamada.estado != "iniciada":
            return
        sms = _sin_confirmar(s, llamada, estado_llamada if estado_llamada in SIN_CONFIRMAR else "sin_respuesta", ahora)
    if sms:
        _sms(*sms, ahora, SMS_ENVIADO)
