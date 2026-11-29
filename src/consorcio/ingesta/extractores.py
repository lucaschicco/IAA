"""Las tres formas de sacar texto de una página de PDF.

- capa de texto (pdfplumber): gratis, exacta, solo si el PDF la tiene.
- Tesseract (pytesseract, idioma spa): gratis, devuelve confianza por palabra.
- visión del modelo: rasteriza la página y pide la transcripción; cuesta tokens.

Ninguna función de acá decide cuál usar: eso lo hace `clasificador.py`.
"""
from __future__ import annotations

import logging
import shutil
import time
from functools import lru_cache
from pathlib import Path

import pdfplumber
import pypdfium2 as pdfium
from PIL import Image

from ..config import config
from ..llm import Contador, PresupuestoExcedido, imagen_a_bloque, invocar_texto
from .skill import cargar_skill

log = logging.getLogger("consorcio.extractores")
REINTENTOS_VISION = 3
ESPERA_REINTENTO = 20  # segundos; se multiplica por el número de intento
MAX_CHARS_PAGINA = 15_000  # una página A4 densa tiene ~4.000 caracteres
# Una página mucho más alta que una hoja (A4 = 1,41; oficio = 1,65) suele ser dos fotos apiladas.
# El proveedor achica cada imagen hasta que el lado largo entra en su tope, así que una página de
# 1667×3945 le llega con menos de la mitad del ancho y la letra manuscrita de abajo no se lee
# (acta del 3/12/2025: la hoja 196 no se transcribió). Esas páginas se mandan en dos partes,
# cortadas en la franja blanca entre las fotos: cortar por la mitad partía la segunda foto y el
# modelo se salteaba renglones cerca del corte.
PROPORCION_MAX_VISION = 1.8
UMBRAL_BLANCO = 240  # gris 0-255: el papel fotografiado queda por debajo; el fondo del PDF, en 255
FRACCION_FILA_BLANCA = 0.99  # una fila es "casi blanca" si al menos este tanto de sus píxeles lo es
SOLAPAMIENTO_MITADES = 0.04  # respaldo sin franja blanca: fracción del alto que repiten las dos mitades


class TranscripcionDegenerada(ValueError):
    """El modelo entró en un bucle de repetición en vez de transcribir."""


def texto_degenerado(texto: str) -> bool:
    """Detecta el bucle de repetición de un modelo de visión: miles de 'l l l l' o de
    '[ilegible]' (gemma4 lo hizo en 2 de 60 páginas del reglamento, 261.000 tokens cada una).
    Criterio: demasiado largo para una página, o la cola repite 3 palabras o menos."""
    if len(texto) > MAX_CHARS_PAGINA:
        return True
    cola = texto[-400:].split()
    return len(cola) >= 40 and len(set(cola)) <= 3


@lru_cache(maxsize=1)
def tesseract_disponible() -> bool:
    return shutil.which("tesseract") is not None


def texto_capa(ruta_pdf: str, numero: int) -> str:
    with pdfplumber.open(ruta_pdf) as pdf:
        return (pdf.pages[numero - 1].extract_text() or "").strip()


def renderizar_pagina(ruta_pdf: str, numero: int, dpi: int = 200) -> Image.Image:
    doc = pdfium.PdfDocument(ruta_pdf)
    try:
        pagina = doc[numero - 1]
        bitmap = pagina.render(scale=dpi / 72)
        return bitmap.to_pil().convert("RGB")
    finally:
        doc.close()


def tesseract_pagina(imagen: Image.Image, idioma: str = "spa") -> tuple[str, float]:
    """Devuelve (texto, confianza media 0-100 de las palabras reconocidas)."""
    import pytesseract

    datos = pytesseract.image_to_data(imagen, lang=idioma, output_type=pytesseract.Output.DICT)
    confs = [float(c) for c, t in zip(datos["conf"], datos["text"], strict=True) if t.strip() and float(c) >= 0]
    texto = pytesseract.image_to_string(imagen, lang=idioma)
    media = sum(confs) / len(confs) if confs else 0.0
    return texto.strip(), media


def franja_blanca(imagen: Image.Image) -> tuple[int, int] | None:
    """La racha más larga de filas casi blancas entre el 25 % y el 75 % del alto, como (desde, hasta)
    con `hasta` exclusivo; ante un empate, la más cercana al medio. None si no hay ninguna fila."""
    ancho, alto = imagen.size
    blancos = imagen.convert("L").point(lambda p: 255 if p >= UMBRAL_BLANCO else 0)
    # Achicar a 1 px de ancho con BOX promedia cada fila: queda la fracción de píxeles blancos × 255
    filas = blancos.resize((1, alto), Image.Resampling.BOX).tobytes()
    minimo = 255 * FRACCION_FILA_BLANCA
    medio = alto / 2
    mejor: tuple[int, int] | None = None
    inicio: int | None = None
    for y in range(alto // 4, (3 * alto) // 4 + 1):
        if y < (3 * alto) // 4 and filas[y] >= minimo:
            inicio = y if inicio is None else inicio
            continue
        if inicio is not None:
            racha = (inicio, y)
            if mejor is None or (y - inicio, -abs((inicio + y) / 2 - medio)) > (
                mejor[1] - mejor[0], -abs(sum(mejor) / 2 - medio)
            ):
                mejor = racha
            inicio = None
    return mejor


def partir_si_alta(imagen: Image.Image) -> list[Image.Image]:
    """La imagen entera si tiene proporción de hoja. Si es más alta, dos partes cortadas en el medio
    de la franja casi blanca más larga entre el 25 % y el 75 % del alto (dos fotos apiladas); si no
    hay franja, la mitad de arriba y la de abajo, compartiendo `SOLAPAMIENTO_MITADES` del alto."""
    ancho, alto = imagen.size
    if alto / ancho <= PROPORCION_MAX_VISION:
        return [imagen]
    franja = franja_blanca(imagen)
    if franja is not None:
        corte = sum(franja) // 2
        return [imagen.crop((0, 0, ancho, corte)), imagen.crop((0, corte, ancho, alto))]
    medio = alto // 2
    margen = round(alto * SOLAPAMIENTO_MITADES / 2)
    return [imagen.crop((0, 0, ancho, medio + margen)), imagen.crop((0, medio - margen, ancho, alto))]


def vision_pagina(imagen: Image.Image, numero: int, contador: Contador, modelo: str) -> str:
    """Pide al modelo multimodal que transcriba la página. El prompt vive en
    skills/ingesta/SKILL.md para poder iterarlo sin tocar código. Una página muy alta se
    transcribe en dos mitades y se devuelve un solo texto: la página citada sigue siendo `numero`."""
    # Cada parte va con el mismo pedido que una página entera. Decirle "parte inferior; la otra se
    # transcribe aparte" hacía que Haiku 5.5 diera por transcripto el comienzo y lo salteara: la hoja
    # 196 del acta del 3/12/2025 salió en 0 de 2 corridas así y en 2 de 2 con el pedido de página.
    pedido = f"Transcribí la página {numero} del documento escaneado."
    partes = partir_si_alta(imagen)
    if len(partes) > 1:
        log.info("visión página %s: %sx%s es muy alta, se transcribe en dos partes (%s y %s px de alto)",
                 numero, *imagen.size, partes[0].size[1], partes[1].size[1])
    return "\n\n".join(_vision_imagen(parte, numero, contador, modelo, pedido).strip() for parte in partes)


def _vision_imagen(imagen: Image.Image, numero: int, contador: Contador, modelo: str, pedido: str) -> str:
    skill = cargar_skill("transcripcion")
    bloques = [
        {"type": "text", "text": pedido},
        imagen_a_bloque(imagen),
    ]
    ultimo: Exception | None = None
    for intento in range(REINTENTOS_VISION):
        try:
            texto = invocar_texto(
                contador, "extraer_vision", skill, bloques, modelo=modelo, max_tokens=config.max_tokens_vision
            )
            if texto_degenerado(texto):
                # No se reintenta: el bucle se repitió idéntico 3 veces (261.563 tokens, 20 min cada
                # una) y Ollama cloud ignora `max_tokens`, así que la única salida barata es Tesseract.
                ultimo = TranscripcionDegenerada(f"{len(texto)} caracteres, cola: {texto[-60:]!r}")
                log.warning("visión página %s: transcripción degenerada (%s)", numero, str(ultimo)[:120])
                break
            return texto
        except PresupuestoExcedido:
            raise
        except Exception as e:  # cortes de conexión, 429, timeouts del proveedor
            ultimo = e
            log.warning("visión página %s, intento %s falló: %s", numero, intento + 1, str(e)[:120])
            time.sleep(ESPERA_REINTENTO * (intento + 1))
    # Respaldo: Tesseract si está, para no perder el documento entero por una página
    if tesseract_disponible():
        texto, conf = tesseract_pagina(imagen)
        log.warning("página %s: visión falló (%s), se usa Tesseract (confianza %.0f)", numero, type(ultimo).__name__, conf)
        return f"[visión no disponible: {type(ultimo).__name__}; transcripción Tesseract, confianza {conf:.0f}]\n{texto}"
    raise ultimo  # type: ignore[misc]


def guardar_png(imagen: Image.Image, carpeta: Path, numero: int) -> Path:
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / f"pagina_{numero:03d}.png"
    imagen.save(ruta)
    return ruta
