"""Tests de la tool 2 (consultas con cita) y de la liquidación de expensas.
Corren sin modelo (fake) y sin bases de datos salvo donde se indica."""
from __future__ import annotations

import csv
import os
from decimal import Decimal

import pytest

os.environ["LLM_PROVIDER"] = "fake"
os.environ["MLFLOW_TRACKING_URI"] = ""

from consorcio.consulta import buscador
from consorcio.consulta import grafo as grafo_consulta
from consorcio.consulta.buscador import pagina_de_cita, verificar_cita, verificar_respuesta
from consorcio.consulta.evaluar import evaluar_generacion
from consorcio.consulta.grafo import construir_grafo
from consorcio.ingesta.liquidacion import (
    GastoLiquidacion,
    LiquidacionExpensas,
    RubroLiquidacion,
    es_liquidacion,
    parsear_prorrateo,
    secciones_de_rubros,
)
from consorcio.ingesta.skill import cargar_skill, version_skill
from consorcio.texto import normalizar, palabras_clave

FILA_PRORRATEO = (
    "48 2-B CORSICO JOSE $ 276,285.00 $ 284,573.54 $ -8,288.54 $ 8,288.54 1.00% $ 197,470.16 "
    "1.00% $ 40,368.00 1.00% $ 38,472.51 $ 276,310.67 $ 0.33 $ 276,311.00 48"
)
FILA_SIN_REDONDEO = (
    "83 6-G RODRIGUEZ DARIO H $ 594,140.12 $ 594,140.12 $ 17,323.10 0.74% $ 145,500.21 0.74% $ 29,744.00 "
    "0.74% $ 28,347.36 $ 203,591.57 $ 815,054.79 83"
)


def test_skill_consulta_existe_y_tiene_version():
    assert "cita" in cargar_skill("extraer", "consulta").lower() and "citas" in cargar_skill("redactar", "consulta").lower()
    assert version_skill("consulta") == "0.5.0"
    assert len(cargar_skill("liquidacion")) > 100


def test_grafo_consulta_tiene_los_nodos():
    nodos = set(construir_grafo().get_graph().nodes)
    assert {"buscar", "extraer", "verificar", "redactar", "derivar"} <= nodos


def test_normalizar_y_palabras_clave():
    assert normalizar("¿Se pueden tener MASCOTAS en el edificio?") == "se pueden tener mascotas en el edificio"
    assert palabras_clave("¿Se pueden tener mascotas en el edificio?") == ["tener", "mascotas", "edificio"]


def test_verificar_cita_exige_texto_literal():
    paginas = [{"numero": 1, "texto": "Artículo 5°: Queda prohibida la tenencia de animales que molesten a los vecinos."}]
    ok, _ = verificar_cita("prohibida la tenencia de animales", paginas)
    assert ok
    ok, motivo = verificar_cita("se permiten animales", paginas)
    assert not ok and "no aparece" in motivo
    ok, motivo = verificar_cita("animales", paginas)
    assert not ok and "corta" in motivo
    assert verificar_cita(None, paginas) == (False, "sin cita")


FUENTE = "Artículo 4. La multa es de $ 1.500,00 y el pago vence a los 10 días de la asamblea de propietarios."


@pytest.mark.parametrize("respuesta", [
    "La multa es de $ 1.500,00.", "La multa es de $ 1.500.", "Es de 1500 pesos.", "Vence a los 10 días.",
    "Según el artículo 4, la multa vence a los 10 días de la asamblea.",
])
def test_respuesta_con_respaldo_pasa(respuesta):
    assert verificar_respuesta(respuesta, "La multa es de $ 1.500,00", FUENTE)[0]


@pytest.mark.parametrize("respuesta", [
    "La multa es de $ 2.500,00.", "La multa es de $ 1.000.", "La multa es de 15.", "Vence a los 11 días.",
    "Podés tener un tigre: el reglamento lo autoriza.",
])
def test_respuesta_sin_respaldo_no_pasa(respuesta):
    ok, motivo = verificar_respuesta(respuesta, "La multa es de $ 1.500,00", FUENTE)
    assert not ok and motivo.startswith("respuesta sin respaldo")


def test_la_evaluacion_mide_lo_mismo_que_ve_el_vecino(monkeypatch):
    pedidos: list[dict] = []

    def preguntar(_pregunta, **opciones):
        pedidos.append(opciones)
        return {"derivada": True}

    monkeypatch.setattr(grafo_consulta, "preguntar", preguntar)
    evaluar_generacion([{"id": "1", "pregunta": "¿Se puede?", "documento": "x", "seccion_clave": ""}], consorcio_id="c")
    assert pedidos[0]["validar_respuesta"] is True


def test_un_miles_no_se_confunde_con_centavos():
    assert not verificar_respuesta("Son $ 2.000.", "Son $ 2,00 por unidad", "Son $ 2,00 por unidad")[0]


CITA_MULTA = "La multa es de $ 1.500,00"


@pytest.mark.parametrize("respuesta", [
    "Son $ 150.050.", "Son $ 15,05.", "Son 15 M.", "Son 15k.", "Son 15 mil pesos.", "Son USD 1.500.",
    "La multa es de dos millones de pesos.", "La multa es de 10 pesos.",
])
def test_monto_que_no_esta_en_la_cita_no_pasa(respuesta):
    assert not verificar_respuesta(respuesta, CITA_MULTA, FUENTE + " Hay 15 pesos de sello y 15,5 de otra cosa.")[0]


def test_monto_en_letras_dentro_de_una_respuesta_larga_no_pasa():
    fuente = "Se permite la tenencia de mascotas pequeñas en las unidades, siempre que no molesten a los vecinos."
    respuesta = f"{fuente} La multa es de dos millones de pesos."
    assert not verificar_respuesta(respuesta, fuente, fuente)[0]


def test_escala_y_letras_respaldadas_pasan():
    cita = "La cuota es de $ 15.000 o quince mil pesos, por dos cocheras."
    for respuesta in ("La cuota es de 15 mil pesos.", "La cuota es de quince mil pesos.", "Son 2 cocheras.", "Son dos cocheras."):
        assert verificar_respuesta(respuesta, cita, cita)[0], respuesta


@pytest.mark.parametrize("a, b", [("150.050", "1.500,50"), ("12,5", "125"), ("15,05", "1505"), ("15,0", "150"), ("1,500", "1.500")])
def test_numeros_distintos_no_colisionan(a, b):
    assert buscador._numeros(a) != buscador._numeros(b)


def test_pagina_de_cita_sale_del_texto():
    paginas = [{"numero": 7, "texto": "Primer texto de la página."}, {"numero": 8, "texto": "La cita buscada está acá."}]
    assert pagina_de_cita("la cita buscada", paginas, 777) == 8
    assert pagina_de_cita("texto de la pagina. La cita", paginas, 7) == 7  # cruza páginas: vale la declarada
    assert pagina_de_cita("texto de la pagina. La cita", paginas, 777) is None
    assert pagina_de_cita("texto de la pagina. La cita", paginas, None) is None


def test_extraer_liquidacion_con_el_modelo_fake(monkeypatch):
    """Hueco de `red_seguridad.md`: el modelo no ve el prorrateo ni los sueldos, y la llamada queda contada."""
    from consorcio import llm
    from consorcio.ingesta.liquidacion import extraer_liquidacion

    vistos = []
    monkeypatch.setattr(llm._FakeEstructurado, "_guionado", lambda self, entrada: vistos.append(entrada[-1].content))
    paginas = [{"numero": 1, "texto": "LIQUIDACION DE EXPENSAS julio 2026"},
               {"numero": 2, "texto": "ESTADO DE CUENTAS Y PRORRATEO\n" + FILA_PRORRATEO},
               {"numero": 3, "texto": "DETALLE DE SUELDOS encargado"},
               {"numero": 4, "texto": "Rubro 2 Limpieza $ 1.000,00"}]
    contador = llm.Contador()
    liq = extraer_liquidacion(paginas, contador)
    assert isinstance(liq, LiquidacionExpensas)
    assert vistos == ["=== Página 1 ===\nLIQUIDACION DE EXPENSAS julio 2026\n\n=== Página 4 ===\nRubro 2 Limpieza $ 1.000,00"]
    assert [(c.nodo, c.modelo) for c in contador.llamadas] == [("liquidacion", "fake")]


def test_parsear_prorrateo_fila_completa_y_sin_redondeo():
    paginas = [{"numero": 12, "texto": "ESTADO DE CUENTAS Y PRORRATEO\n" + FILA_PRORRATEO + "\n" + FILA_SIN_REDONDEO + "\nTotal $ 1.00 x"}]
    r = parsear_prorrateo(paginas)
    assert r["filas_prorrateo"] == 2 and r["filas_no_parseadas"] == 0
    u = r["unidades"][0]
    assert (u["uf"], u["piso_depto"], u["propietario"]) == (48, "2-B", "CORSICO JOSE")
    assert u["porcentual"] == 1.0 and u["expensas_ordinarias"] == 197470.16 and u["a_pagar"] == 276311.0
    assert u["saldo_anterior"] == 276285.0 and u["importes_previos"][2] == -8288.54
    u2 = r["unidades"][1]
    assert u2["a_pagar"] == 815054.79 and u2["total_expensa"] == 203591.57


FILA_ENERO = (  # sin columna de previsión
    "47 2-A COLLA MARIA EUGENIA $ 243,213.00 $ 243,213.00 1.05% $ 188,524.59 1.05% $ 42,068.00 $ 230,592.59 $ 0.41 $ 230,593.00 47"
)
FILA_AGOSTO = (  # un concepto extra con otro porcentual y gasto particular
    "107 9-G ROMUALDO CARLOS $ 235,379.00 $ 235,379.00 0.85% $ 180,880.88 1.47% $ 3,043.50 0.85% $ 34,388.00 "
    "0.85% $ 36,107.40 $ 254,419.78 $ 38,247.00 $ 0.22 $ 292,667.00 107"
)


def test_parsear_prorrateo_formatos_de_otros_meses():
    r = parsear_prorrateo([{"numero": 12, "texto": "PRORRATEO\n" + FILA_ENERO + "\n" + FILA_AGOSTO}])
    assert r["filas_no_parseadas"] == 0
    ene, ago = r["unidades"]
    assert ene["expensa_extraordinaria"] == 42068.0 and ene["prevision_gastos"] is None and ene["redondeo"] == 0.41
    assert ago["expensas_ordinarias"] == 180880.88 and ago["expensa_extraordinaria"] == 34388.0
    assert ago["prevision_gastos"] == 36107.4 and ago["gasto_particular"] == 38247.0 and ago["redondeo"] == 0.22
    assert ago["otros_conceptos"] == [{"porcentaje": 1.47, "importe": 3043.5}] and ago["a_pagar"] == 292667.0


def test_es_liquidacion_necesita_expensas_vencimiento_y_prorrateo():
    assert es_liquidacion([{"numero": 1, "texto": "MIS EXPENSAS 1° Venc: 22-08-2026"}, {"numero": 2, "texto": "ESTADO DE CUENTAS Y PRORRATEO"}])
    assert not es_liquidacion([{"numero": 1, "texto": "REGLAMENTO DE COPROPIEDAD"}])


def test_secciones_de_rubros_quedan_citables():
    liq = LiquidacionExpensas(
        periodo="2026-07",
        rubros=[RubroLiquidacion(numero=3, nombre="ABONOS Y SERVICIOS", total=2943017.04, porcentaje=14.51)],
        gastos=[GastoLiquidacion(rubro="ABONOS Y SERVICIOS", proveedor="ASECLIM S.R.L.", concepto="limpieza", importe=1631351.04, pagina=3)],
    )
    secs = secciones_de_rubros(liq)
    assert len(secs) == 1 and secs[0].tema == "expensas" and "ASECLIM" in secs[0].resumen
    assert secs[0].pagina_inicio == 3


def _hay_postgres() -> bool:
    try:
        from consorcio.almacen.postgres import engine

        with engine().connect():
            return True
    except Exception:
        return False


@pytest.mark.skipif(not _hay_postgres(), reason="sin Postgres")
def test_buscador_palabras_y_tsvector_devuelven_la_misma_forma():
    from consorcio.consulta.buscador import buscar_secciones

    for metodo in ("tsvector", "palabras"):
        res = buscar_secciones("cocheras", 2, metodo, consorcio_id="prueba")
        for r in res:
            assert {"seccion_id", "documento_id", "nombre_archivo", "titulo", "resumen", "puntaje", "metodo"} <= set(r)
            assert r["metodo"] == metodo


def test_citas_extraidas_sin_puede_responder_se_acepta():
    """Haiku 5.5 omitía `puede_responder` al traer citas y la consulta fallaba con ValueError (25/11)."""
    from consorcio.consulta.esquemas import CitasExtraidas

    e = CitasExtraidas.model_validate({"citas": [{"fuente": 1, "pagina": 2, "cita": "una cita textual de prueba"}]})
    assert e.puede_responder is True and len(e.citas) == 1
    assert CitasExtraidas.model_validate({"puede_responder": False}).citas == []


def test_la_respuesta_puede_retomar_la_pregunta_y_hablar_de_las_citas():
    """Manzanares, 25/11: respuestas correctas derivaban por palabras de la pregunta y por "las citas no muestran"."""
    fuente = "La asamblea se convoca para las 19:30 hs en el hall de entrada."
    respuesta = "Las citas no muestran a qué hora empezó la asamblea: estaba convocada a las 19:30 en el hall."
    assert not verificar_respuesta(respuesta, fuente, fuente)[0]
    assert verificar_respuesta(respuesta, fuente, fuente, "¿A qué hora empezó la asamblea? ¿estaba convocada?")[0]
    # los números siguen teniendo que estar en las fuentes, aunque los diga la pregunta
    assert not verificar_respuesta("Empezó a las 20:15 en el hall.", fuente, fuente, "¿Empezó a las 20:15?")[0]


def test_extraer_reranker_elige_las_3_mejores_sobre_el_umbral_o_deriva(monkeypatch):
    from consorcio.config import config
    from consorcio.consulta import reranker

    monkeypatch.setattr(config, "consulta_extraer", "reranker")
    usuario = ("Pregunta del vecino: ¿Puedo tener un perro?\n\nFuentes:\n\n[Fuente 1] Documento: R\nTexto de las páginas:\n"
               "=== Página 4 ===\nSe prohíbe tener animales en las unidades. La cochera cierra a las 22 horas. "
               "Las expensas vencen el día 10. Los perros deben circular con correa.")
    puntajes = {"Se prohíbe": 3.0, "La cochera": -5.0, "Las expensas": -1.0, "Los perros": 1.0}
    monkeypatch.setattr(reranker, "puntuar", lambda pares: [next(v for k, v in puntajes.items() if f.startswith(k))
                                                            for _, f in pares])
    estado = {"pregunta": "¿Puedo tener un perro?", "contexto": usuario.split("Fuentes:\n\n", 1)[1]}
    citas = grafo_consulta.nodo_extraer(estado)["extraidas"]["citas"]
    assert [c["cita"][:10] for c in citas] == ["Se prohíbe", "Los perros", "Las expens"]  # −5 queda bajo −2,2
    assert citas[0] == {"fuente": 1, "pagina": 4, "cita": "Se prohíbe tener animales en las unidades."}
    monkeypatch.setattr(config, "reranker_umbral", 10.0)
    assert grafo_consulta.nodo_extraer(estado)["extraidas"]["puede_responder"] is False


def test_el_reranker_no_repite_la_misma_frase_de_dos_secciones(monkeypatch):
    from consorcio.config import config
    from consorcio.consulta import reranker

    monkeypatch.setattr(config, "consulta_extraer", "reranker")
    pagina = "=== Página 1 ===\nApaguen los termotanques durante el corte. Junten agua antes del corte."
    contexto = (f"[Fuente 1] Documento: C\nTexto de las páginas:\n{pagina}\n\n----------\n\n"
                f"[Fuente 2] Documento: C\nTexto de las páginas:\n{pagina}")
    monkeypatch.setattr(reranker, "puntuar", lambda pares: [1.0 if f.startswith("Apaguen") else 0.0 for _, f in pares])
    estado = {"pregunta": "¿Qué hago en el corte?", "contexto": contexto}
    citas = grafo_consulta.nodo_extraer(estado)["extraidas"]["citas"]
    assert [(c["fuente"], c["cita"][:7]) for c in citas] == [(1, "Apaguen"), (1, "Junten ")]


def test_el_reranker_lee_el_contexto_real_de_armar_contexto(monkeypatch):
    """El reranker vuelve a partir el texto de `armar_contexto`: si cambia ese formato, `candidatos` da [] y todo
    se deriva sin error (auditoría #8). Este test lo ata al formato real, con dos fuentes y dos páginas."""
    from consorcio.config import config
    from consorcio.consulta import reranker

    paginas = {"d1": [{"numero": 4, "texto": "Se prohíbe tener animales en las unidades funcionales."},
                      {"numero": 5, "texto": "Los perros deben circular con correa por los pasillos."}],
               "d2": [{"numero": 2, "texto": "Las expensas vencen el día diez de cada mes."}]}
    monkeypatch.setattr(buscador, "paginas_de", lambda doc, ini, fin, cid: paginas[doc])
    resultados = [{"documento_id": d, "pagina_inicio": None, "pagina_fin": None, "documento": d, "tipo_documento": "x",
                   "fecha_documento": None, "titulo": "t", "tema": "t", "resumen": "r"} for d in ("d1", "d2")]
    contexto, _ = buscador.armar_contexto(resultados, "edificio-a")
    monkeypatch.setattr(config, "consulta_extraer", "reranker")
    pares = []
    monkeypatch.setattr(reranker, "puntuar", lambda p: pares.extend(p) or [1.0] * len(p))
    citas = grafo_consulta.nodo_extraer({"pregunta": "¿Puedo tener un perro?", "contexto": contexto})["extraidas"]["citas"]
    assert {q for q, _ in pares} == {"¿Puedo tener un perro?"}
    assert [(c["fuente"], c["pagina"]) for c in citas] == [(1, 4), (1, 5), (2, 2)]
    assert citas[2]["cita"] == "Las expensas vencen el día diez de cada mes."


def test_reescritura_condicional_solo_bajo_el_umbral_y_suma_secciones_sin_repetir(monkeypatch):
    from consorcio.config import config
    from consorcio.consulta import reranker
    from consorcio.consulta.esquemas import ConsultaReescrita
    from consorcio.llm import Contador

    textos = {"d1": "Las expensas vencen el día diez de cada mes.", "d2": "Se permite la tenencia de mascotas pequeñas."}
    monkeypatch.setattr(buscador, "paginas_de", lambda doc, ini, fin, cid: [{"numero": 1, "texto": textos[doc]}])
    sec = {d: {"seccion_id": i, "documento_id": d, "pagina_inicio": None, "pagina_fin": None, "documento": d,
               "tipo_documento": "x", "fecha_documento": None, "titulo": "t", "tema": "t", "resumen": "r"}
           for i, d in enumerate(textos)}
    buscadas = []
    monkeypatch.setattr(grafo_consulta, "buscar_secciones",
                        lambda q, k, m, cid: buscadas.append(q) or [sec["d1"], sec["d2"]])
    monkeypatch.setattr(grafo_consulta, "invocar_estructurado",
                        lambda *a, **kw: ConsultaReescrita(consulta="mascotas animales"))
    pares = []
    monkeypatch.setattr(reranker, "puntuar",
                        lambda p: pares.extend(p) or [3.0 if "mascotas" in f else -4.0 for _, f in p])
    monkeypatch.setattr(config, "consulta_extraer", "reranker")
    contexto, paginas = buscador.armar_contexto([sec["d1"]], "edificio-a")
    estado = {"pregunta": "¿Puedo tener un perro?", "consorcio_id": "edificio-a", "resultados": [sec["d1"]],
              "contexto": contexto, "_paginas_por_fuente": paginas, "_contador": Contador()}

    sin = grafo_consulta.nodo_extraer(estado)  # apagada: como siempre, con el top-1 anotado
    assert sin["top1"] == -4.0 and "reescrita" not in sin and not sin["extraidas"]["puede_responder"]

    monkeypatch.setattr(config, "consulta_reescribir", True)
    monkeypatch.setattr(config, "consulta_reescribir_umbral", -5.0)  # −4 no queda bajo el umbral: no reescribe
    assert "reescrita" not in grafo_consulta.nodo_extraer(estado) and buscadas == []
    monkeypatch.setattr(config, "consulta_reescribir_umbral", 0.0)
    con = grafo_consulta.nodo_extraer(estado)
    assert buscadas == ["mascotas animales"] and con["reescrita"] == "mascotas animales"
    assert [r["documento_id"] for r in con["resultados"]] == ["d1", "d2"]  # d1 no se repite
    assert con["extraidas"]["citas"][0] == {"fuente": 2, "pagina": 1, "cita": textos["d2"]}
    assert {q for q, _ in pares} == {"¿Puedo tener un perro?"}  # el reranker puntúa contra la pregunta original
    assert grafo_consulta.hay_resultados({"resultados": []}) == "extraer"  # búsqueda vacía: también reescribe


def test_modelos_anota_lo_que_corre_en_cada_nodo(monkeypatch):
    """Auditoría #6: con la POC, `turnos`, `consultas`, MLflow y las evaluaciones anotaban LLM_MODEL."""
    from consorcio.config import config

    assert config.modelos == config.modelo == "fake"  # sin modelos por nodo, lo mismo de antes
    monkeypatch.setattr(config, "llm_provider", "anthropic")
    monkeypatch.setattr(config, "llm_model", "claude-haiku-5-5")
    monkeypatch.setattr(config, "consulta_extraer", "reranker")
    monkeypatch.setattr(config, "llm_provider_redactar", "ollama")
    monkeypatch.setattr(config, "llm_model_redactar", "hf.co/unsloth/Qwen3-1.7B-GGUF:Q4_K_M")
    assert config.modelos == "claude-haiku-5-5+reranker+hf.co/unsloth/Qwen3-1.7B-GGUF:Q4_K_M"
    assert config.modelos_por_nodo["redactar"] == ("ollama", "hf.co/unsloth/Qwen3-1.7B-GGUF:Q4_K_M")


def test_modelo_por_nodo_pisa_al_general(monkeypatch):
    from consorcio.config import config

    monkeypatch.setattr(config, "llm_provider_redactar", "ollama")
    monkeypatch.setattr(config, "llm_model_redactar", "qwen")
    assert config.para_nodo("redactar") == ("ollama", "qwen")
    assert config.para_nodo("extraer") == (config.llm_provider, config.modelo)
def test_es_acierto_busca_la_clave_tambien_en_el_texto_de_la_seccion(monkeypatch):
    """Pregunta 13 de dev: la sección correcta del acta del 3/12/2025 resume "12 D" y no "5C", pero su
    página sí dice "5C". La clave se busca en título, resumen y texto; el archivo se sigue exigiendo."""
    from consorcio.consulta import evaluar

    pedidas = []

    def paginas(documento_id, desde, hasta, consorcio_id):
        pedidas.append((documento_id, desde, hasta, consorcio_id))
        return [{"numero": 1, "texto": "196\n12\"D\" 5C Reparo Balcón.\nEnvío de carta documento"}]

    monkeypatch.setattr(evaluar, "paginas_de", paginas)
    esperado = {"documento": "ACTA MERCEDES 3-12-2025", "seccion_clave": "5c"}
    seccion = {"nombre_archivo": "ACTA MERCEDES 3-12-2025_251204_181602.pdf", "documento_id": "c:acta",
               "titulo": "Seguimiento de reparaciones y reclamos", "resumen": "Reparación de balcón en la unidad 12 D.",
               "pagina_inicio": 1, "pagina_fin": 1}

    assert evaluar.es_acierto(seccion, esperado, "c")
    assert pedidas == [("c:acta", 1, 1, "c")]

    # otro archivo con la clave en el texto: no es acierto, y ni siquiera se leen sus páginas
    pedidas.clear()
    otro = {**seccion, "nombre_archivo": "REGLAMENTO COCHERAS.pdf"}
    assert not evaluar.es_acierto(otro, esperado, "c")
    assert pedidas == []

    # el archivo correcto sin la clave en ningún lado tampoco es acierto
    monkeypatch.setattr(evaluar, "paginas_de", lambda *a: [{"numero": 1, "texto": "Convocatoria a asamblea"}])
    assert not evaluar.es_acierto(seccion, esperado, "c")

    # si la clave está en el título o el resumen no hace falta leer las páginas
    def no_llamar(*a):
        raise AssertionError("no debía leer páginas")

    monkeypatch.setattr(evaluar, "paginas_de", no_llamar)
    assert evaluar.es_acierto({**seccion, "resumen": "Carta documento a la 5C."}, esperado, "c")


@pytest.mark.parametrize(("pregunta", "esperado"), [
    ("¿Cuánto se pagó de seguro en las expensas de julio de 2026?", (7, 2026)),
    ("¿Cuánto se gastó en sueldos en la liquidación de febrero?", (2, None)),
    ("¿Cuál fue el rubro más caro en abril 2026?", (4, 2026)),
    ("Gastos de setiembre del 2025", (9, 2025)),
    ("¿Cuánto cobra la fumigación por mes?", None),
    ("¿Qué se pagó entre marzo y abril?", None),  # dos meses: no se elige
    ("¿Se puede fumar en el hall?", None),
])
def test_mes_nombrado(pregunta, esperado):
    assert buscador.mes_nombrado(pregunta) == esperado


def test_periodo_elegido_con_y_sin_anio():
    periodos = ["2025-07", "2026-06", "2026-07", "julio"]  # «julio» no está normalizado: no cuenta
    assert buscador.periodo_elegido(periodos, 7, 2026) == "2026-07"
    assert buscador.periodo_elegido(periodos, 7, 2025) == "2025-07"
    assert buscador.periodo_elegido(periodos, 7, None) == "2026-07"  # sin año, el más reciente
    assert buscador.periodo_elegido(periodos, 7, 2024) is None
    assert buscador.periodo_elegido(periodos, 3, None) is None


def test_priorizar_periodo_descarta_las_liquidaciones_de_otro_mes():
    def r(i, doc):
        return {"seccion_id": i, "documento_id": doc}

    generales = [r(1, "liq-junio"), r(2, "acta"), r(3, "liq-julio")]
    del_periodo = [r(3, "liq-julio"), r(4, "liq-julio")]
    salida = buscador.priorizar_periodo(generales, del_periodo, {"liq-junio", "liq-julio"}, 3)
    assert [x["seccion_id"] for x in salida] == [3, 4, 2]


@pytest.mark.skipif(not _hay_postgres(), reason="sin Postgres")
@pytest.mark.parametrize("metodo", ["tsvector", "palabras"])
def test_la_busqueda_prioriza_la_liquidacion_del_mes_nombrado(metodo):
    """La liquidación de julio es el PDF de agosto: el período sale de `liquidaciones`, no del archivo."""
    from consorcio.almacen import postgres
    from consorcio.ingesta import esquemas

    cid = "prueba-periodo"
    postgres.crear_tablas()
    postgres.asegurar_consorcio(cid, "Prueba de períodos")

    def guardar(archivo, tipo, titulo, resumen, periodo=None):
        postgres.guardar_documento(
            documento_id=f"{cid}:{archivo}", nombre_archivo=archivo, ruta=archivo,
            clasificacion={"metodo": "texto", "confianza": 1, "total_paginas": 1},
            paginas=[{"numero": 1, "texto": resumen, "metodo": "texto", "confianza": 100}],
            doc=esquemas.DocumentoExtraido(
                metadatos=esquemas.MetadatosDocumento(tipo_documento=tipo, titulo=titulo, resumen=resumen),
                secciones=[esquemas.Seccion(titulo=titulo, tema="expensas", resumen=resumen, pagina_inicio=1, pagina_fin=1)]),
            costo={}, llamadas=[], segundos_total=0.1, consorcio_id=cid,
            liquidacion={"periodo": periodo} if periodo else None,
        )

    guardar("2026-07-07-junio.pdf", "liquidacion_expensas", "Expensas 2026-06 · rubro 8 SEGUROS",
            "Seguros del período 2026-06: póliza integral del edificio, Federación Patronal Seguros.", "2026-06")
    guardar("2026-08-09-julio.pdf", "liquidacion_expensas", "Expensas 2026-07 · rubro 8 SEGUROS",
            "Seguros del período 2026-07: póliza integral, Federación Patronal.", "2026-07")
    guardar("acta-abril.pdf", "acta_asamblea", "Asamblea de abril: renovación de la póliza de seguro",
            "La asamblea aprobó renovar el seguro integral del edificio.")

    def archivos(pregunta):
        return [r["nombre_archivo"] for r in buscador.buscar_secciones(pregunta, 3, metodo, consorcio_id=cid)]

    for pregunta in ("¿Cuánto se pagó de seguro en las expensas de julio de 2026?", "¿Cuánto se pagó de seguro en julio?"):
        res = archivos(pregunta)
        assert res[0] == "2026-08-09-julio.pdf" and "2026-07-07-junio.pdf" not in res
    assert archivos("¿Cuánto se pagó de seguro en junio?")[0] == "2026-07-07-junio.pdf"
    # sin mes, o con un mes sin liquidación cargada, la búsqueda es la de siempre
    buscar = buscador._buscar_tsvector if metodo == "tsvector" else buscador._buscar_palabras
    for pregunta in ("¿Cuánto se pagó de seguro?", "¿Cuánto se pagó de seguro en marzo?"):
        assert archivos(pregunta) == [r["nombre_archivo"] for r in buscar(pregunta, 3, cid)]
    # si la búsqueda normal no trae ninguna liquidación, el mes nombrado no cambia nada
    assert archivos("¿Qué aprobó la asamblea de junio?") == ["acta-abril.pdf"]


def test_retrieval_informa_criterio_estricto_y_por_pagina(monkeypatch):
    """Dos rubros en la misma página de la liquidación: por página, el de gastos bancarios ya cuenta porque la
    página nombra «mantenimiento»; estricto, solo cuenta el rubro de mantenimiento, que está segundo."""
    from consorcio.consulta import evaluar

    pagina = {"numero": 7, "texto": "4 MANTENIMIENTO DE PARTES COMUNES 5.758.813,61 · 6 GASTOS BANCARIOS 98.000"}

    def seccion(i, titulo, resumen):
        return {"seccion_id": i, "documento_id": "c:abril", "nombre_archivo": "2026-05-08-210305-MERCEDES_274.pdf",
                "titulo": titulo, "resumen": resumen, "pagina_inicio": 7, "pagina_fin": 7}

    secciones = [seccion(1, "Expensas 2026-04 · rubro 6 GASTOS BANCARIOS", "Comisiones bancarias del período."),
                 seccion(2, "Expensas 2026-04 · rubro 4 MANTENIMIENTO DE PARTES COMUNES", "Ascensores y bombas.")]
    monkeypatch.setattr(evaluar, "buscar_secciones", lambda *a: secciones)
    monkeypatch.setattr(evaluar, "paginas_de", lambda *a: [pagina])
    preguntas = [
        {"id": "36", "pregunta": "¿rubro más caro de abril?", "documento": "2026-05-08", "seccion_clave": "mantenimiento"},
        {"id": "90", "pregunta": "¿gastos bancarios?", "documento": "2026-05-08", "seccion_clave": "98 000"},  # solo en la página
        {"id": "91", "pregunta": "¿y el seguro?", "documento": "2026-05-08", "seccion_clave": "seguros"},  # en ningún lado
    ]

    res = evaluar.evaluar_retrieval(preguntas, k=3, consorcio_id="c")

    t = res["por_metodo"]["tsvector"]
    assert t["n"] == 3
    assert t["estricta"] == {"recall_at_k": 0.333, "mrr": 0.167, "aciertos": 1}
    assert t["por_pagina"] == {"recall_at_k": 0.667, "mrr": 0.667, "aciertos": 2}
    rangos = {d["id"]: (d["rango_estricta"], d["rango_por_pagina"]) for d in res["detalle"] if d["metodo"] == "tsvector"}
    assert rangos == {"36": (2, 1), "90": (None, 1), "91": (None, None)}
    tabla = evaluar.tabla_retrieval(res)
    assert "tsvector   estricta      0.333  0.167 1/3" in tabla and "por_pagina" in tabla


def _estado_para_redactar() -> dict:
    from consorcio.llm import Contador

    cita = {"fuente": 1, "pagina": 2, "cita": "2) Presidente de asamblea, Horacio Betti", "documento": "Acta",
            "titulo": "Orden del día", "fecha_documento": "2026-04-29"}
    return {"pregunta": "¿Quién presidió la asamblea?", "citas": [cita], "_contador": Contador(consorcio_id="c"),
            "resultados": [{"documento": "Acta", "titulo": "Orden del día"}], "_paginas_por_fuente": {1: []},
            "validar_respuesta": False}


@pytest.mark.parametrize(("alcanza", "derivada", "motivo"), [
    (True, False, "citas encontradas en el texto original"),
    (False, True, "las citas no alcanzan para responder"),
    (None, True, "el modelo no indicó si las citas alcanzan para responder"),  # lo omitió: lado seguro
])
def test_redactar_deriva_si_las_citas_no_alcanzan(monkeypatch, alcanza, derivada, motivo):
    from consorcio.consulta.esquemas import RespuestaRedactada

    texto = "Horacio Betti." if alcanza else "Las citas no indican quién presidió."
    monkeypatch.setattr(grafo_consulta, "invocar_estructurado",
                        lambda *a, **k: RespuestaRedactada(respuesta=texto, alcanza=alcanza))
    final = grafo_consulta.nodo_redactar(_estado_para_redactar())
    assert (final["derivada"], final["motivo"]) == (derivada, motivo)
    assert final["respuesta"]["respuesta"] == texto  # la descartada queda para revisarla
    assert (final["fuente"] is None) == derivada


def test_csv_de_correccion_humana(tmp_path):
    from consorcio.consulta import evaluar

    preguntas = tmp_path / "preguntas.csv"
    preguntas.write_text(
        "id,particion,pregunta,documento,seccion_clave,debe_derivar,respuesta_esperada\n"
        "41,dev,¿Quién presidió?,ACTA,presidente,no,Horacio Betti\n"
        "44,dev,¿Y la basura?,,,si,Debe derivar\n", encoding="utf-8")
    salida = {"particion": "dev", "generacion": {"detalle": [
        {"id": "41", "pregunta": "¿Quién presidió?", "derivada": False, "motivo": "ok", "respuesta": "Horacio Betti.",
         "fuente_citada": "ACTA.pdf · Orden del día, pág. 1"},
        {"id": "44", "pregunta": "¿Y la basura?", "derivada": True, "motivo": "las citas no alcanzan para responder",
         "respuesta": "Las citas no indican el horario.", "fuente_citada": ""},
    ]}}

    ruta = evaluar.guardar_correccion(salida, str(preguntas), carpeta=tmp_path / "correcciones")

    assert ruta.name.endswith("-dev.csv") and ruta.read_bytes().startswith(b"\xef\xbb\xbf")  # BOM para Excel
    with open(ruta, encoding="utf-8-sig", newline="") as f:
        filas = list(csv.DictReader(f))
    assert list(filas[0]) == ["id", "pregunta", "respuesta_esperada", "respuesta_del_sistema", "derivo",
                              "fuente_citada", "veredicto"]
    assert filas[0] == {"id": "41", "pregunta": "¿Quién presidió?", "respuesta_esperada": "Horacio Betti",
                             "respuesta_del_sistema": "Horacio Betti.", "derivo": "no",
                             "fuente_citada": "ACTA.pdf · Orden del día, pág. 1", "veredicto": ""}
    assert filas[1]["derivo"] == "si" and filas[1]["veredicto"] == ""
    assert filas[1]["respuesta_del_sistema"] == ("(derivada: las citas no alcanzan para responder; "
                                                 "texto descartado: Las citas no indican el horario.)")
    assert evaluar.guardar_correccion({"particion": "dev"}, str(preguntas)) is None  # sin modelo, no hay CSV


# Respuestas de la corrida de dev con modelo del 29/11 que el control de palabras derivaba siendo correctas.
# Las fuentes son extractos de las secciones recuperadas: cabeceras y los renglones que retoma la respuesta.
_FRENADAS_POR_ENLACE = {
    "17": ("¿Cuánto se gastó en sueldos en la liquidación de febrero de 2026?",
           "En la liquidación de expensas de febrero de 2026 figura un total de sueldos de $3,568,001.00, que equivale "
           "al 19.42%. La cita corresponde al rubro 1 SUELDOS de la liquidación.",
           "Total sueldos 19.42% $3,568,001.00",
           "Liquidación de expensas febrero 2026 – Mercedes 274 2026-03-12-150356-MERCEDES_274.pdf "
           "Expensas 2026-02 · rubro 1 SUELDOS expensas"),
    "41": ("¿Quién presidió la asamblea de abril de 2026?",
           "Según el orden del día de la asamblea ordinaria del 29/04/2026, el presidente de la asamblea fue Horacio "
           "Betti, que también figura como secretario de actos. La cita corresponde a la lista de temas de la "
           "convocatoria, así que no confirma que la asamblea haya tenido lugar tal como se planificó.",
           "2) Presidente de asamblea, Horacio Betti: presidente y secretario de actos.",
           "Acta de asamblea ordinaria 29/04/2026 – Mercedes 274 Asamblea ordinaria 29/04/2026: orden del día "
           "Convocatoria a asamblea ordinaria. El acto tendrá lugar el día lunes 5 de mayo de 2025. "
           "Se informa la lista de trabajos."),
    "42": ("¿Qué se les exigió a los encargados sobre la ropa de trabajo?",
           "El acta de asamblea ordinaria del 29/04/2026 incluye, dentro de las instrucciones a encargados, el punto "
           "\"Uso de la ropa y zapatos obligatorios\". Las citas no detallan qué ropa ni qué calzado exactamente "
           "debían usar.",
           "1) Uso de la ropa y zapatos obligatorios",
           "Acta de asamblea ordinaria 29/04/2026 – Mercedes 274 Instrucciones a encargados encargados "
           "6) Se pone a consideración el punto de los encargados."),
}


@pytest.mark.parametrize("id_", sorted(_FRENADAS_POR_ENLACE))
def test_el_control_de_palabras_no_frena_por_palabras_de_enlace(id_):
    pregunta, respuesta, cita, fuentes = _FRENADAS_POR_ENLACE[id_]
    assert verificar_respuesta(respuesta, cita, f"{cita} {fuentes}", pregunta) == (
        True, "cita encontrada y respuesta respaldada por las fuentes")


@pytest.mark.parametrize(("id_", "invento"), [
    ("41", " Después renunció y lo reemplazó Marta Gómez, elegida por los consejeros."),
    ("42", " Además se les prohibió atender a proveedores con bermudas, gorras y ojotas."),
])
def test_el_control_de_palabras_sigue_frenando_lo_inventado(id_, invento):
    pregunta, respuesta, cita, fuentes = _FRENADAS_POR_ENLACE[id_]
    ok, motivo = verificar_respuesta(respuesta + invento, cita, f"{cita} {fuentes}", pregunta)
    assert not ok and motivo == "respuesta sin respaldo: habla de cosas que no están en las fuentes"


def test_palabras_de_contenido_saca_enlaces_auxiliares_y_adverbios():
    texto = "La cita corresponde al rubro y figura el monto; no confirma que haya tenido lugar, exactamente."
    assert buscador.palabras_de_contenido(texto) == ["rubro", "monto", "lugar"]


@pytest.mark.parametrize(("argentino", "anglosajon"), [
    ("408.523,62", "408,523.62"), ("75.156,00", "75,156.00"), ("3.568.001,00", "3,568,001.00"),
    ("1.500.000", "1,500,000"), ("19,42", "19.42"), ("1.500,5", "1,500.5"),
])
def test_un_numero_vale_lo_mismo_en_los_dos_formatos(argentino, anglosajon):
    assert buscador._numeros(argentino) == buscador._numeros(anglosajon)
    assert all(isinstance(v, Decimal) for v in buscador._numeros(argentino))


@pytest.mark.parametrize(("texto", "valor"), [
    ("408.523,62", "408523.62"), ("408,523.62", "408523.62"), ("1.500", "1500"), ("1,500", "1.5"),
    ("2,01", "2.01"), ("10.5", "10.5"), ("1500", "1500"),
])
def test_valor_segun_la_forma(texto, valor):
    assert buscador._numeros(texto) == {Decimal(valor)}


def test_lo_que_no_esta_agrupado_de_a_tres_no_es_un_numero():
    assert buscador._numeros("29.04.2026") == {"29.04.2026"}  # fecha con puntos: se compara tal cual
    assert buscador._numeros("1.50,00") == {"1.50,00"}


def test_respuesta_en_formato_argentino_con_cita_de_la_liquidacion():
    """Pregunta 35 de dev: la liquidación escribe los montos en formato anglosajón y el modelo los pasa al argentino."""
    cita = "SEGUROS 2.01% $408,523.62 FEDERACIÓN PATRONAL SEGUROS - Deb. Autom. De Serv. 75,156.00 0.37% $ 75,156.00"
    respuesta = "En julio de 2026 el total de seguros es $408.523,62; un débito de $75.156,00 a Federación Patronal."
    fuentes = f"{cita} Expensas 2026-07 · rubro 8 SEGUROS: total del rubro y débitos automáticos."
    assert verificar_respuesta(respuesta, cita, fuentes, "¿Cuánto se pagó de seguro en julio de 2026?")[0]
    # el monto sigue teniendo que ser el mismo: otro valor, en cualquiera de los dos formatos, deriva
    for otro in ("$408.523,26", "$408,532.62", "$40.852,36"):
        ok, motivo = verificar_respuesta(f"El total de seguros es {otro}.", cita, fuentes)
        assert not ok and motivo == "respuesta sin respaldo: trae montos que no están en la cita"
