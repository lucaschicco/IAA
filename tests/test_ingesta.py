"""Tests del pipeline de ingesta. Corren sin claves (LLM_PROVIDER=fake) y sin bases
de datos (sin_persistir=True). Los que necesitan Postgres se saltean si no
hay conexión."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ["LLM_PROVIDER"] = "fake"  # los tests nunca llaman a un modelo real
os.environ["MLFLOW_TRACKING_URI"] = ""

from consorcio.config import RAIZ_REPO
from consorcio.ingesta import esquemas
from consorcio.ingesta.clasificador import clasificar_pdf
from consorcio.ingesta.estructurar import fusionar
from consorcio.ingesta.grafo import construir_grafo, ingestar_pdf
from consorcio.ingesta.skill import cargar_skill

DOCS = RAIZ_REPO / "datos" / "documentos"
PDF_TEXTO = DOCS / "REGLAMENTO COCHERAS MERCEDES_12-05-2026_18_59_13 (1).pdf"
PDF_ESCANEADO = DOCS / "ACTA_MERCEDES_25-7-2024.pdf"

requiere_datos = pytest.mark.skipif(not PDF_TEXTO.exists(), reason="faltan los PDF de datos/")


def test_skill_tiene_las_tres_secciones():
    for s in ("transcripcion", "metadatos", "estructurar"):
        assert len(cargar_skill(s)) > 100


def test_grafo_se_compila_y_tiene_los_nodos():
    nodos = set(construir_grafo().get_graph().nodes)
    assert {"clasificar", "extraer_texto", "extraer_tesseract", "extraer_vision", "estructurar", "persistir"} <= nodos


@requiere_datos
def test_clasificador_detecta_capa_de_texto():
    c = clasificar_pdf(str(PDF_TEXTO))
    assert c.metodo == "texto"
    assert c.confianza == 1.0
    assert all(p.metodo == "texto" for p in c.paginas)


@requiere_datos
def test_clasificador_detecta_escaneado():
    c = clasificar_pdf(str(PDF_ESCANEADO))
    assert c.metodo in ("tesseract", "vision")
    assert any(p.chars_texto == 0 for p in c.paginas)


@requiere_datos
def test_metodo_forzado_se_respeta():
    c = clasificar_pdf(str(PDF_TEXTO), metodo_forzado="vision")
    assert c.metodo == "vision"


def test_fusionar_deduplica_y_completa():
    meta = esquemas.MetadatosDocumento(titulo="t", resumen="r")
    a = esquemas.ExtraccionParcial(personas=[esquemas.Persona(nombre="Norah Korovsky", rol="fiduciario")])
    b = esquemas.ExtraccionParcial(personas=[
        esquemas.Persona(nombre="NORAH KOROVSKY", nacionalidad="argentina",
                         datos_sensibles=[esquemas.DatoSensible(tipo="dni", valor="XX.XXX.XXX")])
    ])
    doc = fusionar(meta, [a, b])
    assert len(doc.personas) == 1
    p = doc.personas[0]
    assert p.rol == "fiduciario" and p.nacionalidad == "argentina"
    assert p.datos_sensibles[0].tipo == "dni"


@requiere_datos
def test_ingesta_completa_con_modelo_fake(tmp_path, monkeypatch):
    from consorcio import config as cfg

    monkeypatch.setattr(cfg.config, "dir_procesados", tmp_path)
    final = ingestar_pdf(str(PDF_TEXTO), sin_persistir=True, consorcio_id="prueba")
    assert final["clasificacion"]["metodo"] == "texto"
    assert len(final["paginas"]) == final["clasificacion"]["total_paginas"]
    assert final["costo"]["llamadas"] >= 1
    carpeta = Path(final["persistido"]["carpeta"])
    assert (carpeta / "texto.md").exists() and (carpeta / "extraccion.json").exists()


def test_enums_toleran_valores_inventados():
    p = esquemas.Persona(nombre="x", rol="Comprador", datos_sensibles=[esquemas.DatoSensible(tipo="pasaporte", valor="1")])
    assert p.rol == "otro" and p.datos_sensibles[0].tipo == "otro"
    assert esquemas.Persona(nombre="x", rol="Propietario").rol == "propietario"
    assert esquemas.Evento(fecha="2024-01-01", tipo="firma", descripcion="d").tipo == "otro"
    assert esquemas.MetadatosDocumento(tipo_documento="escritura", titulo="t", resumen="r").tipo_documento == "otro"
    parcial = esquemas.ExtraccionParcial.model_validate(
        {"eventos": [{"fecha": None, "descripcion": "sin fecha"}, {"fecha": "2024", "descripcion": "ok"}]}
    )
    assert [e.descripcion for e in parcial.eventos] == ["ok"]


def test_texto_degenerado_detecta_bucles():
    from consorcio.ingesta.extractores import texto_degenerado

    assert texto_degenerado("ARTICULO 1. " + "l l " * 300)
    assert texto_degenerado("[ilegible] " * 2000)
    assert texto_degenerado("x" * 20_000)
    normal = "ARTÍCULO QUINTO: Los copropietarios deberán abonar las expensas comunes dentro de los diez días. " * 20
    assert not texto_degenerado(normal)
    assert not texto_degenerado("")


def _espiar_vision(monkeypatch) -> list[tuple[int, int]]:
    """Reemplaza el envío al modelo: anota el tamaño de cada imagen y devuelve un texto por llamada."""
    from consorcio.ingesta import extractores

    tamanos: list[tuple[int, int]] = []

    def bloque(imagen):
        tamanos.append(imagen.size)
        return {"type": "text", "text": "imagen"}

    monkeypatch.setattr(extractores, "imagen_a_bloque", bloque)
    monkeypatch.setattr(extractores, "invocar_texto", lambda *a, **k: f"parte {len(tamanos)}")
    return tamanos


def test_pagina_alta_se_corta_en_la_franja_blanca_entre_fotos(monkeypatch):
    """Dos fotos apiladas como el acta del 3/12/2025 (1667×3945, hueco blanco al 42 % del alto):
    se corta en el medio del hueco, cada foto queda entera y la página da un solo texto."""
    from PIL import Image, ImageDraw

    from consorcio.ingesta import extractores

    ancho, alto = 1000, 2400  # proporción 2,4
    imagen = Image.new("RGB", (ancho, alto), "white")
    dibujo = ImageDraw.Draw(imagen)
    # papel fotografiado (gris 200) con un borde blanco a los costados, como en el escaneo real
    dibujo.rectangle((40, 0, 959, 989), fill=(200, 200, 200))  # foto 1: filas 0–989
    dibujo.rectangle((40, 1010, 959, alto - 1), fill=(200, 200, 200))  # foto 2: filas 1010–2399
    dibujo.rectangle((100, 1015, 900, 1035), fill="black")  # primer renglón de la foto 2, pegado al hueco
    # una fila blanca suelta fuera del 25–75 % no cuenta, aunque sea más larga que el hueco
    dibujo.rectangle((0, 200, ancho, 260), fill="white")
    tamanos = _espiar_vision(monkeypatch)

    assert extractores.franja_blanca(imagen) == (990, 1010)
    texto = extractores.vision_pagina(imagen, 1, contador=None, modelo="m")

    assert texto == "parte 1\n\nparte 2"
    assert tamanos == [(ancho, 1000), (ancho, alto - 1000)]
    arriba, abajo = extractores.partir_si_alta(imagen)
    assert sum(arriba.convert("L").histogram()[:128]) == 0
    assert sum(abajo.convert("L").histogram()[:128]) == 801 * 21  # el renglón entero, en la parte de abajo
    assert all(p.size[1] / p.size[0] <= extractores.PROPORCION_MAX_VISION for p in (arriba, abajo))


def test_pagina_alta_sin_franja_blanca_se_corta_al_medio_con_solapamiento(monkeypatch):
    from PIL import Image, ImageDraw

    from consorcio.ingesta import extractores

    ancho, alto = 1000, 2400
    imagen = Image.new("RGB", (ancho, alto), (200, 200, 200))  # una sola foto, sin hueco
    # un renglón justo sobre el corte: tiene que quedar entero en las dos mitades
    ImageDraw.Draw(imagen).rectangle((100, alto // 2 - 20, 900, alto // 2 + 20), fill="black")
    tamanos = _espiar_vision(monkeypatch)

    assert extractores.franja_blanca(imagen) is None
    assert extractores.vision_pagina(imagen, 1, contador=None, modelo="m") == "parte 1\n\nparte 2"
    margen = round(alto * extractores.SOLAPAMIENTO_MITADES / 2)
    assert tamanos == [(ancho, alto // 2 + margen), (ancho, alto - (alto // 2 - margen))]
    for mitad in extractores.partir_si_alta(imagen):
        assert sum(mitad.convert("L").histogram()[:128]) == 801 * 41


def test_pagina_normal_no_se_parte(monkeypatch):
    from PIL import Image

    from consorcio.ingesta import extractores

    tamanos = _espiar_vision(monkeypatch)
    a4 = Image.new("RGB", (1654, 2339), "white")  # A4 a 200 dpi, proporción 1,41
    assert extractores.vision_pagina(a4, 3, contador=None, modelo="m") == "parte 1"
    assert tamanos == [(1654, 2339)]
    limite = Image.new("RGB", (1000, 1800), "white")  # justo en el tope: tampoco se parte
    assert extractores.partir_si_alta(limite) == [limite]
