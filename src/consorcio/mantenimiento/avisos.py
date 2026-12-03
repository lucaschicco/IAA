"""Avisos de las visitas a los vecinos y al consejo (docs/mantenimiento.md §3, §5 y §7).

- Nace uno cuando una visita queda confirmada (`al_confirmar`), con sus destinatarios: los decide el código según el
  mantenimiento programado. Propietarios e inquilinos (solo los de las unidades afectadas, si hay) y el consejo; nunca la
  administración. Cada destinatario es una fila de `avisos_lecturas`.
- El texto lo redacta el modelo (skill `redactar_aviso`), sin fechas ni nombres, y el código le agrega un bloque fijo con
  el trabajo, el día, el horario y quién da el acceso. Si el modelo falla, el tope está excedido o escribe un número o un
  día que no está en los datos, va la plantilla.
- Se publica cuando faltan `plazo_aviso_horas` para la visita, desde la revisión diaria, o en el momento si ya falta
  menos. Con el interruptor prendido nace en `borrador` y espera a la administración; apagado, nace `aprobado`.
- Si la visita cambia o se cancela, un aviso sin publicar se actualiza o se retira. Uno publicado lleva a los mismos
  destinatarios un aviso de reprogramación o de cancelación, con texto fijo, que sale en el momento.

El aviso vigente de una tarea es el último, si es de visita o de reprogramación y no está retirado. Las funciones que
reciben la sesión corren en la transacción de quien llama.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.orm import Session

from ..almacen.postgres import (
    ROLES_CON_UNIDAD,
    Aviso,
    AvisoLectura,
    Membresia,
    PlanMantenimiento,
    PlanUnidad,
    Tarea,
    TareaEvento,
    UnidadFuncional,
    Usuario,
    crear_tablas,
    engine,
)
from ..config import config
from ..identidad import Identidad
from ..ingesta.skill import cargar_skill
from ..llm import Contador, invocar_texto
from . import coordinador
from .agenda import DIAS
from .configuracion import DatosInvalidos
from .tareas import ZONA, aprueba_fechas
from .trazas import trazar_paso

log = logging.getLogger("consorcio.mantenimiento")

MAX_TEXTO = 1000  # caracteres del texto que edita la administración
MAX_REDACTADO = 500  # caracteres del texto del modelo
MAX_TOKENS = 300
DIAS_PROXIMOS = 7  # el recuadro del chat

PLANTILLA = "Va a venir un proveedor a hacer {trabajo} ({equipo}). Gracias por tu colaboración."
REPROGRAMACION = "Cambió la fecha de la visita de {trabajo} ({equipo}). Estos son los datos nuevos."
CANCELACION = "Se canceló la visita de {trabajo} ({equipo}). Si hay una fecha nueva, te llega otro aviso."
ROTULOS_TIPO = {"visita": "Visita", "reprogramacion": "Reprogramación", "cancelacion": "Cancelación"}
ROTULOS_ESTADO = {"borrador": "Borrador: falta aprobarlo", "aprobado": "Aprobado: sale cuando le toque",
                  "publicado": "Publicado", "retirado": "Retirado"}
PUBLICADO = {"visita": "Aviso publicado", "reprogramacion": "Aviso de reprogramación publicado",
             "cancelacion": "Aviso de cancelación publicado"}
ACCESO = {"encargado": "lo da el encargado", "administracion": "lo da la administración"}


class AvisoNoDisponible(LookupError):
    """El aviso no existe, es de otra tarea o de otro consorcio."""


# ------------------------------------------------------------------ destinatarios, texto y bloque


def destinatarios(s: Session, plan: PlanMantenimiento) -> list[int]:
    """Usuarios activos con membresía activa. Quien es administración del consorcio no recibe avisos, aunque además sea
    vecino."""
    condiciones = []
    if plan.avisar_vecinos:
        unidades = select(PlanUnidad.unidad_id).where(PlanUnidad.plan_id == plan.id)
        vecinos = Membresia.rol.in_(ROLES_CON_UNIDAD)
        condiciones.append(and_(vecinos, Membresia.unidad_id.in_(unidades))
                           if s.scalar(unidades.limit(1)) is not None else vecinos)
    if plan.avisar_consejo:
        condiciones.append(Membresia.rol == "consejo")
    if not condiciones:
        return []
    administracion = select(Membresia.usuario_id).where(
        Membresia.consorcio_id == plan.consorcio_id, Membresia.rol == "administracion", Membresia.activo)
    return sorted(set(s.scalars(
        select(Membresia.usuario_id).join(Usuario, Usuario.id == Membresia.usuario_id)
        .where(Membresia.consorcio_id == plan.consorcio_id, Membresia.activo, Usuario.activo, or_(*condiciones),
               Membresia.usuario_id.not_in(administracion)))))


def redactar(plan: PlanMantenimiento, contador: Contador) -> str | None:
    """El texto del modelo, o None si falló o escribió un número o un día que no está en los datos."""
    datos = f"Trabajo: {plan.tipo}\nEquipo o sector: {plan.equipo}"
    try:
        coordinador._exigir_tope()
        with trazar_paso("aviso", plan.consorcio_id, contador=contador, etiquetas={"plan_id": plan.id}):
            texto = invocar_texto(contador, "mantenimiento_aviso", cargar_skill("redactar_aviso", "mantenimiento"),
                                  coordinador._bloque("datos", datos), modelo=config.modelo_mantenimiento,
                                  max_tokens=MAX_TOKENS, proveedor=config.proveedor_mantenimiento).strip()
    except Exception as e:
        log.warning("no se pudo redactar el aviso: %s", type(e).__name__)
        return None
    ok = 0 < len(texto) <= MAX_REDACTADO and coordinador._numeros_y_dias(texto) <= coordinador._numeros_y_dias(datos)
    return texto if ok else None


def plantilla(plan: PlanMantenimiento) -> str:
    return PLANTILLA.format(trabajo=plan.tipo.lower(), equipo=plan.equipo)


def bloque(s: Session, plan: PlanMantenimiento, tarea: Tarea, inicio: datetime) -> str:
    """Lo que no escribe el modelo: el trabajo, el día, el horario (el fin, según la duración) y quién da el acceso."""
    inicio = inicio.astimezone(ZONA)
    fin = inicio + timedelta(minutes=tarea.duracion_minutos or plan.duracion_minutos)
    lineas = [f"Trabajo: {plan.tipo} ({plan.equipo})", f"Día: {DIAS[inicio.weekday()].lower()} {inicio:%d/%m/%Y}",
              f"Horario: de {inicio:%H:%M} a {fin:%H:%M}"]
    if plan.acceso_lo_da == "unidad":
        unidad = s.get(UnidadFuncional, plan.acceso_unidad_id)
        lineas.append(f"Acceso: lo da la unidad {unidad.piso}-{unidad.depto}")
    elif plan.acceso_lo_da:
        lineas.append(f"Acceso: {ACCESO[plan.acceso_lo_da]}")
    return "\n".join(lineas)


# ------------------------------------------------------------------ ciclo de vida


def vigente(s: Session, tarea_id: int) -> Aviso | None:
    ultimo = s.scalars(select(Aviso).where(Aviso.tarea_id == tarea_id).order_by(Aviso.id.desc()).limit(1)
                       .with_for_update()).first()
    return ultimo if ultimo and ultimo.tipo != "cancelacion" and ultimo.estado != "retirado" else None


def publicar(s: Session, aviso: Aviso, ahora: datetime) -> None:
    """`texto_final` queda con lo que se publicó. El evento es lo que ven las novedades y el historial de la tarea."""
    aviso.estado, aviso.publicado_en = "publicado", ahora
    aviso.texto_final = aviso.texto_final or aviso.texto
    n = s.scalar(select(func.count()).select_from(AvisoLectura).where(AvisoLectura.aviso_id == aviso.id))
    s.add(TareaEvento(consorcio_id=aviso.consorcio_id, tarea_id=aviso.tarea_id, tipo="aviso_publicado", actor="sistema",
                      texto=f"{PUBLICADO[aviso.tipo]} a {n} persona{'s' if n != 1 else ''}",
                      final={"aviso_id": aviso.id, "destinatarios": n}, creado_en=ahora))
    s.flush()


def le_toca(aviso: Aviso, plazo_horas: int, ahora: datetime) -> bool:
    """Ya faltan las horas del plazo para la visita, y la visita no pasó."""
    return aviso.inicio - timedelta(hours=plazo_horas) <= ahora < aviso.inicio


def _publicar_si_toca(s: Session, aviso: Aviso, plan: PlanMantenimiento, ahora: datetime) -> None:
    if aviso.estado == "aprobado" and le_toca(aviso, plan.plazo_aviso_horas, ahora):
        publicar(s, aviso, ahora)


def _otro(s: Session, previo: Aviso, plan: PlanMantenimiento, tipo: str, inicio: datetime, datos: str,
          ahora: datetime) -> None:
    """Reprogramación o cancelación de un aviso publicado: a los mismos destinatarios, sin leer, y sale en el momento."""
    texto = (REPROGRAMACION if tipo == "reprogramacion" else CANCELACION).format(trabajo=plan.tipo.lower(), equipo=plan.equipo)
    aviso = Aviso(consorcio_id=previo.consorcio_id, tarea_id=previo.tarea_id, tipo=tipo, estado="aprobado", texto=texto,
                  inicio=inicio, bloque=datos, creado_en=ahora)
    s.add(aviso)
    s.flush()
    usuarios = s.scalars(select(AvisoLectura.usuario_id).where(AvisoLectura.aviso_id == previo.id)).all()
    s.add_all(AvisoLectura(aviso_id=aviso.id, usuario_id=u, consorcio_id=aviso.consorcio_id) for u in usuarios)
    s.flush()
    publicar(s, aviso, ahora)


def al_confirmar(s: Session, tarea_id: int, inicio: datetime, ahora: datetime, con_el_modelo: bool = True) -> None:
    """La visita de la tarea quedó confirmada para `inicio`. Sin aviso vigente, nace uno; si ya había uno, con otra fecha,
    se actualiza el que no salió o se publica una reprogramación del que ya salió. El texto lo redacta el modelo acá
    mismo, en la transacción de quien confirma. Sin `con_el_modelo` (por teléfono, donde el proveedor espera la
    respuesta), el aviso nuevo nace con la plantilla y sin publicar: lo termina `redactar_despues`."""
    tarea = s.get(Tarea, tarea_id)
    plan = s.get(PlanMantenimiento, tarea.plan_id)
    if not (plan.avisar_vecinos or plan.avisar_consejo):
        return
    actual, datos = vigente(s, tarea_id), bloque(s, plan, tarea, inicio)
    if actual is None:
        # Con el modelo simulado (la demo sin clave) va la plantilla, como en el pedido
        propuesto = None if config.proveedor_mantenimiento == "fake" or not con_el_modelo else redactar(
            plan, Contador(consorcio_id=tarea.consorcio_id))
        aviso = Aviso(consorcio_id=tarea.consorcio_id, tarea_id=tarea_id, tipo="visita",
                      estado="borrador" if aprueba_fechas(s, tarea.consorcio_id) else "aprobado",
                      texto=propuesto or plantilla(plan), inicio=inicio, bloque=datos, creado_en=ahora)
        s.add(aviso)
        s.flush()
        s.add_all(AvisoLectura(aviso_id=aviso.id, usuario_id=u, consorcio_id=tarea.consorcio_id)
                  for u in destinatarios(s, plan))
        s.flush()
        if con_el_modelo:
            _publicar_si_toca(s, aviso, plan, ahora)
    elif actual.estado != "publicado":
        actual.inicio, actual.bloque = inicio, datos
        s.flush()
        _publicar_si_toca(s, actual, plan, ahora)
    elif actual.inicio != inicio:
        _otro(s, actual, plan, "reprogramacion", inicio, datos, ahora)


def redactar_despues(tarea_id: int, ahora: datetime) -> None:
    """Lo que `al_confirmar` dejó para después de contestarle al proveedor por teléfono: el texto del modelo para el aviso
    que nació con la plantilla (si falla, queda la plantilla, como siempre) y la publicación, si ya le toca. Corre aparte:
    si mientras tanto la administración editó el texto, se retiró o salió, no lo toca."""
    try:
        with Session(engine()) as s:
            aviso, tarea = vigente(s, tarea_id), s.get(Tarea, tarea_id)
            plan = s.get(PlanMantenimiento, tarea.plan_id)
            if aviso is None or aviso.estado == "publicado" or aviso.texto != plantilla(plan):
                return
        propuesto = None if config.proveedor_mantenimiento == "fake" else redactar(plan, Contador(consorcio_id=tarea.consorcio_id))
        with Session(engine()) as s, s.begin():
            aviso, plan = vigente(s, tarea_id), s.get(PlanMantenimiento, plan.id)
            if aviso is None or aviso.estado == "publicado":
                return
            if propuesto and aviso.texto == plantilla(plan):
                aviso.texto = propuesto
            _publicar_si_toca(s, aviso, plan, ahora)
    except Exception:
        log.exception("no se pudo terminar el aviso de la tarea %s", tarea_id)


def al_cancelar(s: Session, tarea_id: int, ahora: datetime) -> None:
    """La visita se canceló, o se canceló la tarea. Un aviso sin publicar se retira; uno publicado lleva un aviso de
    cancelación, salvo que la visita ya haya pasado."""
    actual = vigente(s, tarea_id)
    if actual is None:
        return
    if actual.estado != "publicado":
        actual.estado = "retirado"
        s.flush()
    elif actual.inicio > ahora:
        plan = s.get(PlanMantenimiento, s.get(Tarea, tarea_id).plan_id)
        _otro(s, actual, plan, "cancelacion", actual.inicio, actual.bloque, ahora)


# ------------------------------------------------------------------ administración, en el detalle de la tarea


def de_tarea(s: Session, tarea_id: int) -> list[dict]:
    """Los avisos de la tarea, el más nuevo primero, con a cuántos llegó (o va a llegar) y cuántos lo leyeron."""
    filas = s.execute(
        select(Aviso, func.count(AvisoLectura.usuario_id), func.count(AvisoLectura.leido_en))
        .outerjoin(AvisoLectura, AvisoLectura.aviso_id == Aviso.id).where(Aviso.tarea_id == tarea_id)
        .group_by(Aviso.id).order_by(Aviso.id.desc())).all()
    return [{"id": a.id, "tipo": ROTULOS_TIPO[a.tipo], "estado": a.estado, "rotulo_estado": ROTULOS_ESTADO[a.estado],
             "texto": a.texto_final or a.texto, "bloque": a.bloque.splitlines(), "destinatarios": n, "leidos": leidos,
             "publicado_en": a.publicado_en and a.publicado_en.astimezone(ZONA)} for a, n, leidos in filas]


def _aviso_de(s: Session, identidad: Identidad, tarea_id: int, aviso_id: int) -> Aviso:
    aviso = s.scalars(select(Aviso).where(Aviso.id == aviso_id, Aviso.tarea_id == tarea_id,
                                          Aviso.consorcio_id == identidad.consorcio_id).with_for_update()).first()
    if aviso is None:
        raise AvisoNoDisponible(aviso_id)
    return aviso


def aprobar(identidad: Identidad, tarea_id: int, aviso_id: int, texto: str, ahora: datetime) -> None:
    """Guarda el texto editado (si cambió) y deja el aviso aprobado. Si ya le tocaba publicarse, sale en el momento."""
    texto = texto.strip()
    if not texto:
        raise DatosInvalidos("Escribí el texto del aviso.")
    if len(texto) > MAX_TEXTO:
        raise DatosInvalidos(f"El aviso no puede tener más de {MAX_TEXTO} caracteres.")
    crear_tablas()
    with Session(engine()) as s, s.begin():
        aviso = _aviso_de(s, identidad, tarea_id, aviso_id)
        if aviso.estado not in ("borrador", "aprobado"):
            raise DatosInvalidos("Este aviso ya no se puede editar.")
        aviso.texto_final = texto if texto != aviso.texto else None
        aviso.estado = "aprobado"
        _publicar_si_toca(s, aviso, s.get(PlanMantenimiento, s.get(Tarea, tarea_id).plan_id), ahora)


def retirar(identidad: Identidad, tarea_id: int, aviso_id: int) -> None:
    """Un aviso publicado deja de verse para los vecinos."""
    crear_tablas()
    with Session(engine()) as s, s.begin():
        aviso = _aviso_de(s, identidad, tarea_id, aviso_id)
        if aviso.estado != "publicado":
            raise DatosInvalidos("Solo se retira un aviso publicado.")
        aviso.estado = "retirado"


# ------------------------------------------------------------------ vecinos y consejo


def _mios(identidad: Identidad):
    """Los avisos publicados de los que la persona es destinataria, en el consorcio elegido."""
    return (select(Aviso, AvisoLectura.leido_en, PlanMantenimiento.equipo)
            .join(AvisoLectura, AvisoLectura.aviso_id == Aviso.id)
            .join(Tarea, Tarea.id == Aviso.tarea_id).join(PlanMantenimiento, PlanMantenimiento.id == Tarea.plan_id)
            .where(AvisoLectura.usuario_id == identidad.usuario_id, AvisoLectura.consorcio_id == identidad.consorcio_id,
                   Aviso.consorcio_id == identidad.consorcio_id, Aviso.estado == "publicado"))


def _fila(aviso: Aviso, leido_en: datetime | None, equipo: str) -> dict:
    return {"tipo": aviso.tipo, "rotulo": ROTULOS_TIPO[aviso.tipo], "equipo": equipo, "texto": aviso.texto_final or aviso.texto,
            "bloque": aviso.bloque.splitlines(), "inicio": aviso.inicio.astimezone(ZONA),
            "publicado_en": aviso.publicado_en.astimezone(ZONA), "nuevo": leido_en is None}


def sin_leer(identidad: Identidad) -> int:
    crear_tablas()
    with Session(engine()) as s:
        return s.scalar(select(func.count()).select_from(_mios(identidad).where(AvisoLectura.leido_en.is_(None)).subquery()))


def del_vecino(identidad: Identidad, ahora: datetime) -> list[dict]:
    """Todos, lo más nuevo primero. Los que no había leído quedan leídos al verlos (en la lista siguen marcados nuevos)."""
    crear_tablas()
    with Session(engine()) as s, s.begin():
        filas = s.execute(_mios(identidad).order_by(Aviso.publicado_en.desc(), Aviso.id.desc())).all()
        nuevos = [a.id for a, leido_en, _ in filas if leido_en is None]
        if nuevos:
            s.execute(update(AvisoLectura).where(AvisoLectura.usuario_id == identidad.usuario_id,
                                                 AvisoLectura.aviso_id.in_(nuevos)).values(leido_en=ahora))
        return [_fila(*f) for f in filas]


def proximos(identidad: Identidad, ahora: datetime | None = None) -> list[dict]:
    """Para el recuadro del chat: de cada visita de los próximos `DIAS_PROXIMOS` días, el último aviso publicado (si se
    reprogramó o se canceló, se ve eso). No los marca leídos."""
    ahora = ahora or datetime.now(UTC)
    ultimos = select(func.max(Aviso.id).label("id")).where(
        Aviso.consorcio_id == identidad.consorcio_id, Aviso.estado == "publicado").group_by(Aviso.tarea_id).subquery()
    crear_tablas()
    with Session(engine()) as s:
        filas = s.execute(_mios(identidad).join(ultimos, ultimos.c.id == Aviso.id)
                          .where(Aviso.inicio >= ahora, Aviso.inicio < ahora + timedelta(days=DIAS_PROXIMOS))
                          .order_by(Aviso.inicio)).all()
        return [_fila(*f) for f in filas]
