"""Tapar datos personales en un texto antes de mandarlo a MLflow (opción B de docs/observabilidad.md;
spec en docs/desarrollo/2026-11-27-spec-privacidad-trazas.md).

Por patrón: mails, CUIT y CUIL, teléfonos, DNI, direcciones (después de "calle", "av.", "domicilio
en"…) y nombres (después de "Sra.", "vecino", "propietaria"…). Además, los nombres y direcciones
conocidos: los que el sistema ya guardó en Postgres (`cargar_conocidos`). Un nombre que no está en la
base y no tiene una de esas palabras delante no se detecta. No tapa importes, períodos, fechas ni
unidades: tienen que seguir legibles para depurar. Lo que queda afuera está en docs/observabilidad.md.

No toca Postgres ni la web, donde el texto sigue completo detrás del login.
"""
from __future__ import annotations

import logging
import re
import threading
import time
import unicodedata
from collections.abc import Iterable
from typing import Any

log = logging.getLogger("consorcio")

_LETRA = "A-Za-zÁÉÍÓÚÜÑáéíóúüñ"
_MAYUSCULA = "A-ZÁÉÍÓÚÜÑ"

_MAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_CUIT = re.compile(r"(?<![\d.,-])(?:20|23|24|27|30|33|34)-?\d{8}-?\d(?![\d])")
_TELEFONO = re.compile(
    r"(?<![\d.,$])"
    r"(?:"
    r"(?:\+?54[\s-]?)?(?:9[\s-]?)?(?:\(?0?\d{2,4}\)?[\s-]?)?(?:15[\s-]?)?\d{3,4}[\s-]\d{4}"
    r"|\d{10}"  # celular sin separadores: código de área y número
    r"|\+549?\d{10}"  # E.164, como guarda el mantenimiento el teléfono del proveedor (02/12)
    r")(?![\d]|[.,]\d)"
)
# 7 u 8 dígitos, con o sin puntos. No es un importe si va después de "$" o sigue con decimales
_DNI = re.compile(r"(?<![\d.,$/-])(?<!\$ )\d{1,2}\.?\d{3}\.?\d{3}(?![\d]|[.,]\d)")

_PALABRA = rf"[{_LETRA}][{_LETRA}0-9.'°-]*"
# "calle", "av."… son parte de la dirección; "domicilio en" queda y se tapa lo que sigue
_DIRECCION = re.compile(
    rf"(?i:\b(?:calle|avenida|avda\.|av\.|pasaje|pje\.|diagonal)\s+)(?:{_PALABRA}\s+){{1,4}}?\d{{1,5}}\b"
)
_DOMICILIO = re.compile(
    rf"(?P<antes>(?i:\b(?:domicilio|domiciliad[oa])\s+en\s+))(?:{_PALABRA}\s+){{1,4}}?\d{{1,5}}\b"
)
# La palabra de antes queda y se tapan hasta cuatro palabras con mayúscula, con "de", "del" o "de la"
# entre ellas ("María del Carmen Pérez"). Después de "de" la palabra tiene que tener 3 letras o más, para
# no llevarse una unidad: en "Pérez de la UF 3" el nombre es solo "Pérez"
_NOMBRE = re.compile(
    r"(?P<antes>(?i:(?:\bsrta\.|\bsra\.|\bsr\.|\bdra\.|\bdr\.|\bseñora\b|\bseñor\b|\bdoña\b|\bdon\b"
    r"|\bvecin[oa]\b|\bpropietari[oa]\b|\binquilin[oa]\b))\s+)"
    rf"[{_MAYUSCULA}][{_LETRA}'-]+"
    rf"(?:\s+(?:de las|de los|de la|del|de)\s+[{_MAYUSCULA}][{_LETRA}'-]{{2,}}|\s+[{_MAYUSCULA}][{_LETRA}'-]+){{0,3}}"
)

# Conocidos: sin distinguir mayúsculas ni tildes ("PEREZ" tapa "Pérez") y solo palabras enteras
_MINIMO_LETRAS = 5
_VARIANTES = {"a": "aáàâä", "e": "eéèêë", "i": "iíìîï", "o": "oóòôö", "u": "uúùûü", "n": "nñ"}


def _normalizar(valor: str) -> str:
    """Minúsculas, sin tildes, sin lo que va entre paréntesis (`(demo)`) ni la puntuación de los
    bordes, y con un solo espacio entre palabras."""
    sin_parentesis = re.sub(r"\([^)]*\)", " ", valor)
    sin_tildes = "".join(c for c in unicodedata.normalize("NFD", sin_parentesis) if not unicodedata.combining(c))
    return " ".join(sin_tildes.lower().split()).strip(" .,;:-")


def _patron(normalizado: str) -> str:
    """Cada vocal (y la n) acepta sus variantes con tilde; los espacios, cualquier separación."""
    partes = []
    for palabra in normalizado.split(" "):
        partes.append("".join(f"[{_VARIANTES[c]}]" if c in _VARIANTES else re.escape(c) for c in palabra))
    return r"\s+".join(partes)


def _limpiar(valores: Iterable[str | None]) -> tuple[str, ...]:
    """Normalizados, sin repetidos, solo los de 5 letras o más y del más largo al más corto, para que
    "Juan Carlos Pérez" se tape entero antes que "Juan Carlos"."""
    vistos = {_normalizar(v) for v in valores if v}
    utiles = {v for v in vistos if sum(c.isalpha() for c in v) >= _MINIMO_LETRAS}
    return tuple(sorted(utiles, key=lambda v: (-len(v), v)))


def _alternativa(valores: tuple[str, ...]) -> re.Pattern | None:
    if not valores:
        return None
    return re.compile(r"(?<!\w)(?:" + "|".join(_patron(v) for v in valores) + r")(?!\w)", re.IGNORECASE)


class Conocidos:
    """Nombres y direcciones que ya están en la base. Se buscan como palabras enteras, sin distinguir
    mayúsculas ni tildes, y solo los de 5 letras o más: "Ana" sola taparía cada "Ana" del texto."""

    def __init__(self, nombres: Iterable[str | None] = (), direcciones: Iterable[str | None] = ()):
        self.nombres = _limpiar(nombres)
        self.direcciones = _limpiar(direcciones)
        self._nombres = _alternativa(self.nombres)
        self._direcciones = _alternativa(self.direcciones)

    def tapar(self, texto: str) -> str:
        if self._direcciones:
            texto = self._direcciones.sub("[DIRECCION]", texto)
        if self._nombres:
            texto = self._nombres.sub("[NOMBRE]", texto)
        return texto


def tapar(texto: str, conocidos: Conocidos | None = None) -> str:
    """Reemplaza los datos personales por [MAIL], [CUIT], [TELEFONO], [DNI], [DIRECCION] o [NOMBRE]. El
    orden importa: el CUIT antes que el DNI que lleva adentro, y los conocidos antes que los patrones de
    direcciones y nombres, que solo agregan lo que la base no sabe."""
    texto = _MAIL.sub("[MAIL]", texto)
    texto = _CUIT.sub("[CUIT]", texto)
    texto = _TELEFONO.sub("[TELEFONO]", texto)
    texto = _DNI.sub("[DNI]", texto)
    if conocidos is not None:
        texto = conocidos.tapar(texto)
    texto = _DIRECCION.sub("[DIRECCION]", texto)
    texto = _DOMICILIO.sub(r"\g<antes>[DIRECCION]", texto)
    return _NOMBRE.sub(r"\g<antes>[NOMBRE]", texto)


def tapar_valor(valor: Any, conocidos: Conocidos | None = None) -> Any:
    """Tapa cada texto dentro de diccionarios, listas y tuplas, como la entrada o la salida de un span.
    Las claves, los números y lo demás quedan igual."""
    if isinstance(valor, str):
        return tapar(valor, conocidos)
    if isinstance(valor, dict):
        return {clave: tapar_valor(v, conocidos) for clave, v in valor.items()}
    if isinstance(valor, list):
        return [tapar_valor(v, conocidos) for v in valor]
    if isinstance(valor, tuple):
        return tuple(tapar_valor(v, conocidos) for v in valor)
    return valor


def cargar_conocidos() -> Conocidos:
    """Los nombres y direcciones de todos los consorcios: personas y domicilios de los documentos,
    direcciones (el texto completo y calle con número), la dirección de cada consorcio, los propietarios
    de las liquidaciones, los nombres de los usuarios y el nombre y el contacto de los proveedores de
    mantenimiento (sus llamadas al modelo llevan el texto del proveedor a las trazas)."""
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from .almacen.postgres import (
        Consorcio,
        Direccion,
        LiquidacionUnidad,
        Persona,
        Proveedor,
        Usuario,
        engine,
    )

    with Session(engine()) as s:
        nombres = [
            *s.scalars(select(Persona.nombre).distinct()),
            *s.scalars(select(LiquidacionUnidad.propietario).distinct()),
            *s.scalars(select(Usuario.nombre).distinct()),
            *s.scalars(select(Proveedor.nombre).distinct()),
            *s.scalars(select(Proveedor.contacto).distinct()),
        ]
        direcciones = [
            *s.scalars(select(Persona.domicilio).distinct()),
            *s.scalars(select(Direccion.texto).distinct()),
            *(f"{calle} {numero}" for calle, numero in s.execute(select(Direccion.calle, Direccion.numero).distinct())
              if calle and numero),
            *s.scalars(select(Consorcio.direccion).distinct()),
        ]
    return Conocidos(nombres=nombres, direcciones=direcciones)


# Lo que usan las trazas: se lee de Postgres cada 5 minutos, no en cada span
_VIGENCIA = 300.0  # segundos
_cache: tuple[float, Conocidos] | None = None
_candado = threading.Lock()


def conocidos_vigentes() -> Conocidos:
    """La última lista leída de Postgres, si tiene menos de 5 minutos. Si Postgres no contesta, sigue con
    la anterior (o con ninguna) y no vuelve a intentar hasta que pasen otros 5 minutos: una base caída
    no puede demorar cada span."""
    global _cache
    if _cache is not None and time.monotonic() - _cache[0] < _VIGENCIA:
        return _cache[1]
    with _candado:
        if _cache is not None and time.monotonic() - _cache[0] < _VIGENCIA:
            return _cache[1]
        anterior = _cache[1] if _cache is not None else Conocidos()
        try:
            lista = cargar_conocidos()
        except Exception as e:
            log.warning("no se pudieron leer los nombres conocidos (%s); se tapa con la lista anterior y los "
                        "patrones", type(e).__name__)
            lista = anterior
        _cache = (time.monotonic(), lista)
        return lista
