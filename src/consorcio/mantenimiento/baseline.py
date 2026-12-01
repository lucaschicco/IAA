"""Baseline sin modelo: interpreta los mensajes con expresiones regulares y palabras clave. Devuelve lo mismo que el
agente (`interpretacion.py`). Se ajusta solo mirando dev; con los casos de test escritos, queda congelado.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime, time, timedelta

from .interpretacion import InterpretacionCierre, InterpretacionProveedor

# ---- Proveedor. Sin tildes y en minúscula, como queda el mensaje al compararlo
CANCELA = ("cancel", "suspend", "no llego", "no puedo ir", "no voy a poder", "no vamos a poder", "no voy a llegar",
           "se me complico", "reprogram", "posterg", "imposible")
RECHAZA = ("no hacemos", "no hago", "no trabajamos", "no trabajo", "no estamos haciendo", "no estoy haciendo", "ya no ",
           "dejamos de", "deje de", "busquen otro", "busquen a otro", "busca otro", "busca a otro", "no nos interesa",
           "no me interesa", "no nos conviene", "no me conviene", "no tomamos", "no tomo", "lo dejamos pasar", "otro proveedor")
ACEPTA = ("dale", "perfecto", "ok", "joya", "listo", "buenisimo", "genial", "confirmo", "confirmado", "me viene bien", "de una",
          "me sirve", "agenda", "ahi estoy", "si ")
PREGUNTA = ("cuant", "cual", "donde", "quien", "como ", "hay que", "hay q ", "hay lugar", "tengo que", "tengo q ", "se puede",
            "tienen", "necesito saber", "queria saber", "consulta")
# Lo que sigue o rodea a una hora y la vuelve imprecisa
IMPRECISA = re.compile(r"y pico|\btipo\b|mas o menos|masomenos|\ba eso de\b|\bentre\b|despues de las|a partir de|antes de las"
                       r"|\bcerca de\b|\balrededor\b|\bmas tarde\b")
ORDINALES = {"primer": 0, "segund": 1, "tercer": 2, "ultim": -1}

DIAS = ("lun", "mar", "mi", "jue", "vie", "sab", "dom")
MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre")
DIA_SEMANA = re.compile(r"\b(lun(?:es)?|mar(?:tes)?|mie(?:r(?:coles)?)?|jue(?:ve[sz])?|vie(?:r(?:nes)?)?|sab(?:ado)?|dom(?:ingo)?)\b")
DIA_MES = re.compile(r"\b(\d{1,2})[/-](\d{1,2})\b(?:[/-]\d{2,4})?")
DIA_DE_MES = re.compile(rf"\b(\d{{1,2}}) de ({'|'.join(MESES)})\b")
DIA_SUELTO = re.compile(rf"(?:\bel|{DIA_SEMANA.pattern}) (\d{{1,2}})\b(?!\s*(?:hs?\b|horas|[:.]\d|y media|y cuarto))")
PASADO_MANIANA = re.compile(r"\bpasado(?: manana)?\b")
MANIANA = re.compile(r"(?<!a la )(?<!por la )(?<!de la )(?<!la )\bmanana\b")
MISMO_DIA = re.compile(r"\b(?:mismo|ese) dia\b")

HORA_MINUTOS = re.compile(r"\b(\d{1,2})[:.](\d{2})\b")
HORA = re.compile(r"(?:\ba las?|\btipo)\s+(\d{1,2})\b|\b(\d{1,2})\s*(?:hs?\b|horas)|\b(\d{1,2})\s+y\s+(?:media|cuarto|pico)")
MEDIODIA = re.compile(r"\bmediodia\b|\bmedio dia\b")
DE_LA_MANIANA = re.compile(r"\b(?:de|por|a) la manana\b|\bam\b")
OFRECIDO = re.compile(r"(\d{1,2})/(\d{1,2}) a las (\d{1,2}):(\d{2})")

# ---- Cierre, en el orden en que se prueban
NO_VINO = ("no vino", "no vinieron", "nunca vino", "nunca vinieron", "no aparec", "no se present", "plantad", "planton",
           "no llegaba", "no llego nadie", "no llegaron", "no venia", "no venian", "no viene")
NO_PUDO_ENTRAR = ("no pudo entrar", "no pudieron entrar", "no pudo pasar", "no pudieron pasar", "no habia nadie", "no le abri",
                  "no les abri", "sin llave", "no tenia la llave", "no tenia llave", "no tuvo acceso", "no pudo acceder",
                  "estaba cerrad")
PARCIAL = ("a medias", "la mitad", "no termin", "una parte", "uno solo", "una sola", "solo hizo", "solo hicieron", "ni lo toc",
           "ni la toc", "sin repuesto", "quedo pendiente", "para la prox", "falto", "no llego a", "no llegaron a")
REQUIERE_SEGUIMIENTO = ("hay que volver", "tiene que volver", "tienen que volver", "vuelve", "vuelven", "presupuest", "conviene",
                        "recomiend", "recomend", "hay que cambiar", "gastad", "detect", "encontr", "pero avis", "habria que")
REALIZADA = ("hizo", "hicieron", "listo", "termin", "todo ok", "todo bien", "sin problema", "quedo", "cambi", "limpi", "recarg")


def _plano(texto: str) -> str:
    """Minúscula y sin tildes. Conserva los signos: hacen falta para las fechas y las preguntas."""
    sin_tildes = "".join(c for c in unicodedata.normalize("NFD", texto.lower()) if unicodedata.category(c) != "Mn")
    return " ".join(sin_tildes.split())


def _tiene(texto: str, palabras: tuple[str, ...]) -> bool:
    return any(p in texto for p in palabras)


# ------------------------------------------------------------------ fechas


def _proxima(dia: int, mes: int, hoy: date) -> date | None:
    for anio in (hoy.year, hoy.year + 1):
        try:
            fecha = date(anio, mes, dia)
        except ValueError:
            continue
        if fecha >= hoy:
            return fecha
    return None


def _dia(texto: str, hoy: date) -> tuple[date | None, str]:
    """El día que nombra el texto, y el texto sin esa parte: así un día no se confunde con una hora."""
    if m := DIA_MES.search(texto):
        return _proxima(int(m[1]), int(m[2]), hoy), texto.replace(m[0], " ")
    if m := DIA_DE_MES.search(texto):
        return _proxima(int(m[1]), MESES.index(m[2]) + 1, hoy), texto.replace(m[0], " ")
    if m := DIA_SUELTO.search(texto):
        numero = int(m[m.lastindex])
        este_mes = _proxima(numero, hoy.month, hoy)
        if este_mes and este_mes.year == hoy.year:
            return este_mes, texto.replace(m[0], " ")
        return _proxima(numero, hoy.month % 12 + 1, hoy), texto.replace(m[0], " ")
    if m := PASADO_MANIANA.search(texto):
        return hoy + timedelta(days=2), texto.replace(m[0], " ")
    if m := MANIANA.search(texto):
        return hoy + timedelta(days=1), texto.replace(m[0], " ", 1)
    if m := DIA_SEMANA.search(texto):
        numero = next(i for i, prefijo in enumerate(DIAS) if m[1].startswith(prefijo))
        return hoy + timedelta(days=(numero - hoy.weekday() - 1) % 7 + 1), texto.replace(m[0], " ")
    return None, texto


def _hora(texto: str) -> time | None:
    """La última que nombra el texto: si nombra dos, la primera suele ser la que no le sirve."""
    if IMPRECISA.search(texto):
        return None
    if MEDIODIA.search(texto):
        return time(12)
    horas = [(m.start(), int(m[1]), int(m[2])) for m in HORA_MINUTOS.finditer(texto)]
    for m in HORA.finditer(texto):
        resto = texto[m.start():]
        minutos = 30 if re.match(r"\D*\d{1,2}\s*(?:hs?)?\s*y media", resto) else 15 if re.match(
            r"\D*\d{1,2}\s*(?:hs?)?\s*y cuarto", resto) else 0
        if not HORA_MINUTOS.match(texto, m.start(m.lastindex)):
            horas.append((m.start(), int(m[m.lastindex]), minutos))
    if not horas:
        return None
    _, hora, minutos = max(horas)
    if 1 <= hora <= 7 and not DE_LA_MANIANA.search(texto):
        hora += 12
    return time(hora, minutos) if hora < 24 and minutos < 60 else None


def _ofrecidos(mensaje_previo: str, hoy: date) -> list[datetime]:
    ofrecidos = []
    for dia, mes, hora, minutos in OFRECIDO.findall(mensaje_previo):
        if fecha := _proxima(int(dia), int(mes), hoy):
            ofrecidos.append(datetime.combine(fecha, time(int(hora), int(minutos))))
    return ofrecidos


def _elegido(texto: str, dia: date | None, hora: time | None, ofrecidos: list[datetime]) -> datetime | None:
    """El ofrecido que el mensaje identifica: por el día, por la hora, por la posición o porque había uno solo."""
    candidatos = [o for o in ofrecidos if (dia is None or o.date() == dia) and (hora is None or o.time() == hora)]
    if len(candidatos) == 1 and (dia or hora or _tiene(texto, ACEPTA)):
        return candidatos[0]
    for ordinal, posicion in ORDINALES.items():
        if ordinal in texto and ofrecidos and not dia and not hora:
            return ofrecidos[posicion] if posicion < len(ofrecidos) else None
    return None


# ------------------------------------------------------------------ interpretación


def interpretar_proveedor(mensaje: str, mensaje_previo: str, ahora: datetime) -> InterpretacionProveedor:
    texto, hoy = _plano(mensaje), ahora.date()
    previo = _plano(mensaje_previo)
    if "confirmad" in previo and _tiene(texto, CANCELA):
        return InterpretacionProveedor(intencion="cancela")
    if _tiene(texto, RECHAZA):
        return InterpretacionProveedor(intencion="rechaza")
    ofrecidos = _ofrecidos(previo, hoy)
    dia, resto = _dia(texto, hoy)
    hora = _hora(resto)
    if dia is None and MISMO_DIA.search(texto) and len({o.date() for o in ofrecidos}) == 1:
        dia = ofrecidos[0].date()
    if not IMPRECISA.search(resto) and (elegido := _elegido(texto, dia, hora, ofrecidos)):
        return InterpretacionProveedor(intencion="acepta", inicio=elegido)
    if dia and hora:
        return InterpretacionProveedor(intencion="propone", inicio=datetime.combine(dia, hora))
    if not dia and not hora and ("?" in texto or _tiene(texto, PREGUNTA)):
        return InterpretacionProveedor(intencion="pregunta")
    return InterpretacionProveedor(intencion="ambigua")


def interpretar_cierre(mensaje: str) -> InterpretacionCierre:
    texto = _plano(mensaje)
    resultado = next((r for r, palabras in (("no_vino", NO_VINO), ("no_pudo_entrar", NO_PUDO_ENTRAR), ("parcial", PARCIAL),
                                            ("requiere_seguimiento", REQUIERE_SEGUIMIENTO), ("realizada", REALIZADA))
                      if _tiene(texto, palabras)), "requiere_seguimiento")  # si no se entiende, lo mira una persona
    return InterpretacionCierre(resultado=resultado, observacion=mensaje[:200])
