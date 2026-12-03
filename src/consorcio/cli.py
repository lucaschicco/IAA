"""Línea de comandos: `consorcio <subcomando>`.

  consorcio ingestar <pdf> [--metodo auto|texto|tesseract|vision] [--paginas 1-3] [--sin-persistir] [--reusar-texto] [--forzar]
                           [--proveedor google_genai --modelo gemini-2.5-flash --modelo-vision ...]
  consorcio clasificar <pdf>            # solo la decisión del clasificador, sin modelo
  consorcio evaluar-ocr <pdf> <ref.md>  # compara la transcripción contra una referencia
  consorcio preguntar "¿...?" [--k 3] [--busqueda tsvector|palabras] [--sin-persistir] [--json]
  consorcio calentar ["¿...?"]          # antes de la demo: verifica ONNX y Ollama y carga Qwen con una pregunta
  consorcio expensas [resumen|rubros|gastos|unidades] [--periodo 2026-07] [--unidad 5-D] [--texto limpieza]
  consorcio evaluar-consultas <preguntas.csv> [--particion dev|test|todas] [--k 3] [--con-modelo]
                           (con modelo real sobre test, guarda docs/evaluaciones/<fecha>-consultas-test.json para el CRM)
  consorcio evaluar-agente <mensajes_agente.csv> [--particion dev|test] [--router modelo|palabras|ambos] [--test-final]
                           (sobre los datos de sembrar-demo; test pide --test-final; con modelo real guarda el JSON)
  consorcio evaluar-mantenimiento [--metodo baseline|agente] [--particion dev|test] [--confirmar-test]
                           (el set de datos/mantenimiento/casos.csv; guarda el JSON en docs/evaluaciones)
  consorcio evaluar-mantenimiento --conversaciones [--repeticiones N]
                           (los guiones de datos/mantenimiento/conversaciones.json, sobre la base de tests)
  consorcio documentos [--desactivar X | --activar X]   # lista lo que hay en Postgres; X: id o parte del nombre
  consorcio consorcios [--asignar-chat ID --a CONSORCIO] [--crear ID --nombre "..."]   # bases y chats
  consorcio administraciones [--crear "NOMBRE"] [--asignar CONSORCIO --a ID] [--quitar CONSORCIO]   # empresas y sus consorcios
  consorcio consultas [--consorcio ID] [--origen telegram|cli|evaluacion|web] [--ultimas 20]   # qué se preguntó y qué se contestó
  consorcio gasto                       # gasto del mes en modelos contra TOPE_USD_MENSUAL
  consorcio sembrar-demo                # consorcios y usuarios inventados para probar la web; sin modelo ni bucket
  consorcio revisar-mantenimiento [--fecha AAAA-MM-DD]   # tarea diaria del mantenimiento; con --fecha, simulada
  consorcio reiniciar-demo-mantenimiento   # borra las tareas de la demo y vuelve sus vencimientos a los de la siembra
  consorcio migrar                      # migra una base anterior al 26/10 (ids sin consorcio)
  consorcio actualizar-base             # lleva la base a la última revisión de Alembic, venga de donde venga
  (ingestar, preguntar, expensas y evaluar-consultas aceptan --consorcio ID; por defecto CONSORCIO_POR_DEFECTO.
   documentos y consultas sin --consorcio listan todos; --activar/--desactivar usan CONSORCIO_POR_DEFECTO)
  consorcio dibujar-grafo [ingesta|consulta|agente]   # imprime el grafo de LangGraph en Mermaid
  consorcio bot                         # bot de Telegram (long polling); necesita TELEGRAM_BOT_TOKEN
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import UTC, date, datetime, time

from .observabilidad import configurar_logging


def main(argv: list[str] | None = None) -> int:
    configurar_logging()
    parser = argparse.ArgumentParser(prog="consorcio", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("ingestar", help="procesa un PDF de punta a punta")
    p.add_argument("pdf")
    p.add_argument("--metodo", choices=["auto", "texto", "tesseract", "vision"], default="auto")
    p.add_argument("--paginas", help="rango de páginas a procesar, p. ej. 1-3,7 (por defecto todas)")
    p.add_argument("--sin-persistir", action="store_true", help="no escribe en Postgres")
    p.add_argument("--reusar-texto", action="store_true",
                   help="reutiliza las páginas OCR/visión guardadas de una corrida anterior del mismo archivo")
    p.add_argument("--forzar", action="store_true",
                   help="reprocesa un PDF ya cargado y reemplaza la liquidación del mismo período en otro PDF")
    _arg_consorcio(p)
    _args_modelo(p)

    p = sub.add_parser("clasificar", help="muestra la decisión del clasificador de calidad")
    p.add_argument("pdf")

    p = sub.add_parser("evaluar-ocr", help="mide la transcripción contra un .md de referencia")
    p.add_argument("pdf")
    p.add_argument("referencia")
    p.add_argument("--metodo", choices=["auto", "texto", "tesseract", "vision"], default="auto")
    p.add_argument("--paginas", help="rango de páginas, p. ej. 1-3")
    p.add_argument("--sin-transcripcion", action="store_true", help="no imprime el texto transcripto")
    _args_modelo(p)

    p = sub.add_parser("preguntar", help="responde una consulta con cita verificada (tool 2)")
    p.add_argument("pregunta")
    p.add_argument("--k", type=_positivo, default=3, help="secciones a recuperar")
    p.add_argument("--busqueda", choices=["tsvector", "palabras"], default="tsvector")
    p.add_argument("--sin-persistir", action="store_true", help="no guarda la consulta en Postgres")
    p.add_argument("--json", action="store_true", help="imprime el estado completo en JSON")
    _arg_consorcio(p)
    _args_modelo(p)

    p = sub.add_parser("calentar", help="verifica el ONNX y Ollama de la POC y manda una pregunta sin guardarla")
    p.add_argument("pregunta", nargs="?", default="¿Se pueden tener mascotas en el edificio?")
    _arg_consorcio(p)

    p = sub.add_parser("expensas", help="consulta las liquidaciones por SQL, sin modelo")
    p.add_argument("que", nargs="?", choices=["resumen", "rubros", "gastos", "unidades"], default="resumen")
    p.add_argument("--periodo", type=_periodo, help="AAAA-MM")
    p.add_argument("--unidad", help="piso-depto (5-D, COCH-16) o número de UF")
    p.add_argument("--texto", help="filtra gastos por rubro, proveedor o concepto")
    _arg_consorcio(p)

    p = sub.add_parser("evaluar-consultas", help="recall@k del buscador y, opcionalmente, calidad de las respuestas")
    p.add_argument("csv")
    p.add_argument("--particion", choices=["dev", "test", "todas"], default="dev")
    p.add_argument("--k", type=_positivo, default=3)
    p.add_argument("--con-modelo", action="store_true", help="también responde cada pregunta (gasta tokens)")
    p.add_argument("--sin-detalle", action="store_true")
    _arg_consorcio(p)
    _args_modelo(p)

    p = sub.add_parser("evaluar-agente", help="el set de mensajes por el agente, con el router del modelo y el de palabras clave")
    p.add_argument("csv")
    p.add_argument("--particion", choices=["dev", "test"], default="dev")
    p.add_argument("--router", choices=["modelo", "palabras", "ambos"], default="ambos")
    p.add_argument("--test-final", action="store_true", help="necesario para correr test: se corre una vez y a propósito")
    p.add_argument("--pausa", type=float, default=0.0, metavar="SEGUNDOS",
                   help="espera entre mensajes, para no pasar el límite por minuto del proveedor (Gemini gratis: 15)")
    p.add_argument("--sin-detalle", action="store_true")
    _args_modelo(p)

    p = sub.add_parser("evaluar-mantenimiento", help="el set de mensajes de mantenimiento por un método de interpretación")
    p.add_argument("--metodo", default="baseline")
    p.add_argument("--particion", choices=["dev", "test"], default="dev")
    p.add_argument("--confirmar-test", action="store_true", help="necesario para correr test: se corre una vez y a propósito")
    p.add_argument("--conversaciones", action="store_true",
                   help="los guiones de conversaciones completas, con el agente real y sobre la base de tests")
    p.add_argument("--repeticiones", type=int, default=1, metavar="N", help="con --conversaciones: cada guion N veces")

    p = sub.add_parser("diagnosticar-agente", help="la causa de cada falla de una corrida de evaluar-agente en dev, sin modelo")
    p.add_argument("archivo", nargs="?", help="JSON de la corrida; por defecto la última de dev en docs/evaluaciones")
    p.add_argument("--router", choices=["modelo", "palabras"], default="modelo")
    p.add_argument("--comparar", metavar="ANTERIOR", help="compara la corrida con ANTERIOR fila por fila (umbral del ciclo)")

    p = sub.add_parser("documentos", help="lista los documentos guardados en Postgres")
    p.add_argument("--desactivar", metavar="ID_O_NOMBRE", help="el buscador deja de usar ese documento (no se borra)")
    p.add_argument("--activar", metavar="ID_O_NOMBRE", help="vuelve a incluirlo en el buscador")
    p.add_argument("--consorcio", help="solo ese consorcio; al listar, por defecto todos; con --activar/--desactivar, por defecto CONSORCIO_POR_DEFECTO")
    p = sub.add_parser("consorcios", help="lista las bases (consorcios) y qué chats usa cada una")
    p.add_argument("--asignar-chat", type=int, metavar="CHAT_ID", help="hace que ese chat de Telegram use --a")
    p.add_argument("--a", metavar="CONSORCIO", help="consorcio destino de --asignar-chat")
    p.add_argument("--crear", metavar="CONSORCIO", help="crea un consorcio (slug: letras, números y guiones)")
    p.add_argument("--nombre", help="nombre legible para --crear o --a")
    p = sub.add_parser("administraciones", help="lista las Administraciones y sus consorcios; crea y asigna")
    p.add_argument("--crear", metavar="NOMBRE", help="crea una Administración e imprime su id")
    p.add_argument("--asignar", metavar="CONSORCIO", help="pone ese consorcio en la Administración --a")
    p.add_argument("--a", type=_positivo, metavar="ID", help="id de la Administración destino de --asignar")
    p.add_argument("--quitar", metavar="CONSORCIO", help="deja ese consorcio sin Administración")
    sub.add_parser("migrar", help="migra una base anterior al 26/10/2026 al esquema con consorcios")
    sub.add_parser("actualizar-base", help="lleva la base a la última revisión de Alembic (respaldar antes)")
    p = sub.add_parser("consultas", help="últimas consultas registradas (pregunta, respuesta, cita, canal)")
    p.add_argument("--consorcio", help="solo esa base (por defecto, todas)")
    p.add_argument("--origen", choices=["telegram", "cli", "evaluacion", "web"])
    p.add_argument("--ultimas", type=_positivo, default=20)
    sub.add_parser("gasto", help="gasto del mes en modelos contra el tope")
    p = sub.add_parser("borrar-trazas", help="trazas de MLflow anteriores a una fecha: sin --confirmar solo las cuenta")
    p.add_argument("--hasta", type=_fecha, required=True, metavar="AAAA-MM-DD",
                   help="se borran las anteriores a ese día, a las 00:00 UTC")
    p.add_argument("--confirmar", action="store_true", help="las borra; sin esto solo dice cuántas son")
    sub.add_parser("sembrar-demo", help="carga consorcios y usuarios inventados para probar la web")
    p = sub.add_parser("revisar-mantenimiento", help="tarea diaria del mantenimiento: vencimientos, recordatorios y "
                                                     "escalados, sin modelo")
    p.add_argument("--fecha", type=_fecha, metavar="AAAA-MM-DD",
                   help="fecha simulada: ese día a las 08:00 de Buenos Aires (por defecto, ahora)")
    sub.add_parser("reiniciar-demo-mantenimiento", help="borra las tareas de los consorcios de la demo y vuelve sus "
                                                         "vencimientos a los de la siembra (solo con WEB_SELECTOR_USUARIOS)")
    p = sub.add_parser("dibujar-grafo", help="grafo de LangGraph en Mermaid")
    p.add_argument("cual", nargs="?", choices=["ingesta", "consulta", "agente"], default="ingesta")
    p = sub.add_parser("bot", help="bot de Telegram: recibe PDFs y preguntas por chat")
    _args_modelo(p)

    args = parser.parse_args(argv)
    _aplicar_modelo(args)
    _resolver_consorcio(args)
    if args.cmd not in SIN_BASE:
        from .almacen.postgres import crear_tablas

        crear_tablas()  # una vez por proceso: las funciones de datos ya no la llaman
    if args.cmd in CON_CONSORCIO_EXISTENTE and getattr(args, "consorcio", None):
        from .almacen.postgres import existe_consorcio

        if not existe_consorcio(args.consorcio):  # un typo no se confunde con "sin datos"
            parser.exit(1, f"consorcio: error: no existe el consorcio {args.consorcio!r} "
                           "(ver `consorcio consorcios`)\n")

    if args.cmd == "ingestar":
        from .ingesta.grafo import ingestar_pdf

        metodo = None if args.metodo == "auto" else args.metodo
        final = ingestar_pdf(args.pdf, metodo=metodo, sin_persistir=args.sin_persistir, paginas=args.paginas,
                             reusar_texto=args.reusar_texto, consorcio_id=args.consorcio, forzar=args.forzar)
        _imprimir_resumen(final)
        return 1 if final.get("errores") or final.get("estado") in ("en_proceso", "periodo_duplicado", "tope_excedido") else 0

    if args.cmd == "clasificar":
        from .ingesta.clasificador import clasificar_pdf, herramientas_disponibles

        c = clasificar_pdf(args.pdf)
        print(json.dumps({"herramientas": herramientas_disponibles(), **c.como_dict()}, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "evaluar-ocr":
        from .ingesta.evaluar import evaluar_transcripcion

        metodo = None if args.metodo == "auto" else args.metodo
        res = evaluar_transcripcion(args.pdf, args.referencia, metodo, args.paginas)
        if args.sin_transcripcion:
            res.pop("transcripcion", None)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "preguntar":
        from .consulta.grafo import preguntar

        final = preguntar(args.pregunta, k=args.k, metodo_busqueda=args.busqueda, sin_persistir=args.sin_persistir,
                          consorcio_id=args.consorcio)
        if args.json:
            print(json.dumps({k: v for k, v in final.items() if not k.startswith("_")}, ensure_ascii=False, indent=2))
        else:
            print(final.get("mensaje", ""))
            print()
            print(f"[{'derivada' if final.get('derivada') else 'respondida'} · {final.get('motivo')} · "
                  f"{len(final.get('resultados', []))} secciones recuperadas · "
                  f"{json.dumps(final.get('costo'), ensure_ascii=False)} · {final.get('segundos')} s]")
        return 0

    if args.cmd == "calentar":
        from .consulta.grafo import preguntar
        from .llm import verificar_modelos_locales

        verificar_modelos_locales()
        final = preguntar(args.pregunta, sin_persistir=True, consorcio_id=args.consorcio)
        print(f"[{'derivada' if final.get('derivada') else 'respondida'} · {final.get('motivo')} · "
              f"{(final.get('costo') or {}).get('llamadas', 0)} llamadas al modelo · {final.get('segundos')} s]")
        return 0

    if args.cmd == "expensas":
        from .almacen.postgres import consultar_expensas

        for fila in consultar_expensas(args.que, args.periodo, args.unidad, args.texto, consorcio_id=args.consorcio):
            print(json.dumps(fila, ensure_ascii=False))
        return 0

    if args.cmd == "evaluar-consultas":
        from .consulta.evaluar import (
            evaluar_consultas,
            guardar_correccion,
            guardar_evaluacion,
            tabla_retrieval,
        )

        res = evaluar_consultas(args.csv, args.particion, args.k, args.con_modelo, consorcio_id=args.consorcio)
        ruta = guardar_evaluacion(res)
        if ruta:
            print(f"guardada para el CRM: {ruta}", file=sys.stderr)  # stdout queda como JSON puro
        print(tabla_retrieval(res["retrieval"]), file=sys.stderr)
        correccion = guardar_correccion(res, args.csv)
        if correccion:
            print(f"para corregir a mano: {correccion}", file=sys.stderr)
        if args.sin_detalle:
            res["retrieval"].pop("detalle", None)
            if "generacion" in res:
                res["generacion"].pop("detalle", None)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "evaluar-agente":
        from .agente.evaluar import EvaluacionNoPermitida, evaluar_agente, guardar_evaluacion_agente

        try:
            res = evaluar_agente(args.csv, args.particion, args.router, args.test_final, pausa=args.pausa)
        except EvaluacionNoPermitida as e:
            print(str(e), file=sys.stderr)
            return 2
        ruta = guardar_evaluacion_agente(res)
        if ruta:
            print(f"guardada: {ruta}", file=sys.stderr)  # stdout queda como JSON puro
        if args.sin_detalle:
            for resumen in res["routers"].values():
                resumen.pop("detalle", None)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "evaluar-mantenimiento":
        from .mantenimiento import evaluar, guiones

        try:
            if args.conversaciones:
                res = guiones.evaluar_conversaciones(repeticiones=args.repeticiones)
                print(guiones.texto_resumen(res))
                print(f"guardada: {guiones.guardar(res)}")
                return 0
            res = evaluar.evaluar_mantenimiento(args.metodo, args.particion, args.confirmar_test)
        except evaluar.EvaluacionNoPermitida as e:
            print(str(e), file=sys.stderr)
            return 2
        print(evaluar.texto_resumen(res))
        print(f"guardada: {evaluar.guardar_evaluacion(res)}")
        return 0

    if args.cmd == "diagnosticar-agente":
        from .agente.diagnostico import (
            DiagnosticoNoPermitido,
            comparar,
            corrida_mas_reciente,
            diagnosticar,
            guardar_informe,
            leer_corrida,
        )

        try:
            if args.comparar:
                res = comparar(leer_corrida(args.comparar), leer_corrida(args.archivo or corrida_mas_reciente()), args.router)
                print(json.dumps(res, ensure_ascii=False, indent=2))
                return 0 if res["pasa"] else 1
            diag = diagnosticar(leer_corrida(args.archivo or corrida_mas_reciente()), args.router)
        except DiagnosticoNoPermitido as e:
            print(str(e), file=sys.stderr)
            return 2
        print(f"informe: {guardar_informe(diag)}", file=sys.stderr)  # stdout queda como JSON puro
        print(json.dumps({k: v for k, v in diag.items() if k != "filas"}
                         | {"filas": [{"id": f["id"], "categoria": f["categoria"]} for f in diag["filas"]]},
                         ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "documentos":
        from .almacen.postgres import (
            activar_documento,
            listar_documentos,
            listar_documentos_de_todos_los_consorcios,
        )

        if args.desactivar or args.activar:
            cambiados = activar_documento(args.desactivar or args.activar, activo=bool(args.activar),
                                          consorcio_id=args.consorcio)
            print(f"{'activados' if args.activar else 'desactivados'}: {cambiados}")
            return 0 if cambiados else 1
        filas = listar_documentos(args.consorcio) if args.consorcio else listar_documentos_de_todos_los_consorcios()
        for d in filas:
            print(json.dumps(d, ensure_ascii=False))
        return 0

    if args.cmd == "consorcios":
        from .almacen.postgres import asegurar_consorcio, asignar_chat, listar_consorcios

        if args.crear:
            asegurar_consorcio(args.crear, args.nombre)
        if args.asignar_chat is not None:
            if not args.a:
                parser.error("--asignar-chat necesita --a CONSORCIO")
            asignar_chat(args.asignar_chat, args.a, args.nombre)
        for c in listar_consorcios():
            print(json.dumps(c, ensure_ascii=False))
        return 0

    if args.cmd == "administraciones":
        return _administraciones(parser, args)

    if args.cmd == "consultas":
        from .almacen.postgres import listar_consultas, listar_consultas_de_todos_los_consorcios

        if args.consorcio:
            filas = listar_consultas(args.consorcio, args.origen, args.ultimas)
        else:
            filas = listar_consultas_de_todos_los_consorcios(args.origen, args.ultimas)
        for c in reversed(filas):
            print(json.dumps(c, ensure_ascii=False))
        return 0

    if args.cmd == "gasto":
        from .tope import estado_tope

        print(json.dumps(estado_tope(), ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "borrar-trazas":
        from .observabilidad import borrar_trazas

        try:
            res = borrar_trazas(args.hasta, confirmar=args.confirmar)
        except RuntimeError as e:
            parser.exit(1, f"consorcio: error: {e}\n")
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "sembrar-demo":
        from .agente.semilla import sembrar_demo

        print(json.dumps(sembrar_demo(), ensure_ascii=False))
        return 0

    if args.cmd == "reiniciar-demo-mantenimiento":
        from .mantenimiento import demo

        try:
            resumen = demo.reiniciar()
        except demo.DemoNoDisponible as e:
            print(str(e), file=sys.stderr)
            return 2
        print(f"Tareas borradas: {resumen['tareas']}, eventos: {resumen['eventos']}, avisos: {resumen['avisos']}")
        return 0

    if args.cmd == "revisar-mantenimiento":
        from .mantenimiento.revision_diaria import ZONA, revisar

        ahora = datetime.combine(args.fecha, time(8), ZONA) if args.fecha else datetime.now(UTC)
        resumen = revisar(ahora)
        escalados = ", ".join(f"{motivo}: {n}" for motivo, n in resumen["escalados"].items()) or "ninguno"
        print(f"Tareas creadas: {resumen['tareas_creadas']}")
        print(f"Pedidos publicados: {resumen['pedidos_publicados']}")
        print(f"Recordatorios: {resumen['recordatorios']}")
        print(f"Avisos publicados: {resumen['avisos_publicados']}")
        print(f"Escalados: {escalados}")
        print(f"Planes salteados: {len(resumen['planes_salteados'])}")
        for p in resumen["planes_salteados"]:
            print(f"  {p['consorcio']}: plan {p['plan_id']}, {p['plan']}")
        print(f"Tareas salteadas: {len(resumen['tareas_salteadas'])}")
        for t in resumen["tareas_salteadas"]:
            print(f"  {t['consorcio']}: tarea {t['tarea_id']}, {t['tarea']}")
        print(f"Consorcios con error: {', '.join(resumen['consorcios_con_error']) or 'ninguno'}")
        return 0

    if args.cmd == "migrar":
        from .almacen import postgres

        cambios = postgres.migrar_consorcios(_cfg().consorcio_por_defecto)
        print(json.dumps({"documentos_migrados": len(cambios), "cambios": cambios},
                         ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "actualizar-base":
        from .almacen import postgres

        marca = postgres.actualizar_esquema()
        print(json.dumps({"marcada_en": marca, "revision": postgres._revision_head()}, ensure_ascii=False))
        return 0

    if args.cmd == "bot":
        from .canales.telegram import correr_bot

        return correr_bot()

    if args.cmd == "dibujar-grafo":
        if args.cual == "consulta":
            from .consulta.grafo import construir_grafo
        elif args.cual == "agente":
            from .agente.grafo import construir_grafo
        else:
            from .ingesta.grafo import construir_grafo

        print(construir_grafo().get_graph().draw_mermaid())
        return 0

    parser.print_help()
    return 2


# No tocan la base, o la llevan a head ellos mismos (`actualizar-base`)
SIN_BASE = {"clasificar", "evaluar-ocr", "dibujar-grafo", "actualizar-base"}

# Los que leen o cambian datos de un consorcio que ya tiene que existir. `ingestar` no: crea la base si es nueva;
# `evaluar-consultas` queda como estaba (la auditoría no la marcó y su corrida se reemplaza entera en los tests).
CON_CONSORCIO_EXISTENTE = {"preguntar", "calentar", "expensas", "documentos", "consultas"}


def _fecha(valor: str) -> date:
    try:
        return date.fromisoformat(valor)
    except ValueError:
        raise argparse.ArgumentTypeError(f"tiene que ser una fecha AAAA-MM-DD: {valor!r}") from None


def _positivo(valor: str) -> int:
    try:
        numero = int(valor)
    except ValueError:
        numero = 0
    if not 0 < numero <= 2**31 - 1:  # más grande, el LIMIT de Postgres revienta
        raise argparse.ArgumentTypeError(f"tiene que ser un entero entre 1 y 2147483647: {valor!r}")
    return numero


def _periodo(valor: str) -> str:
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", valor):
        raise argparse.ArgumentTypeError(f"el período va como AAAA-MM (p. ej. 2026-07): {valor!r}")
    return valor


def _arg_consorcio(p) -> None:
    p.add_argument("--consorcio", metavar="ID", help="base (consorcio) sobre la que opera; por defecto CONSORCIO_POR_DEFECTO")


def _resolver_consorcio(args) -> None:
    """El único lugar de la CLI que aplica `CONSORCIO_POR_DEFECTO`. Listar documentos o consultas sin
    --consorcio no pasa por acá: usa las funciones que listan todos los consorcios."""
    from .config import config

    cambia_documento = args.cmd == "documentos" and (args.desactivar or args.activar)
    if args.cmd in ("ingestar", "preguntar", "calentar", "expensas", "evaluar-consultas") or cambia_documento:
        args.consorcio = args.consorcio or config.consorcio_por_defecto


def _args_modelo(p) -> None:
    p.add_argument("--proveedor", choices=["google_genai", "anthropic", "openai", "openrouter", "ollama", "fake"],
                   help="pisa LLM_PROVIDER para esta corrida")
    p.add_argument("--modelo", help="pisa LLM_MODEL para esta corrida")
    p.add_argument("--modelo-vision", help="pisa LLM_MODEL_VISION para esta corrida")


def _aplicar_modelo(args) -> None:
    from .config import config

    if getattr(args, "proveedor", None):
        config.llm_provider = args.proveedor
        if not getattr(args, "modelo", None):
            config.llm_model = ""  # usar el default del nuevo proveedor
    if getattr(args, "modelo", None):
        config.llm_model = args.modelo
    if getattr(args, "modelo_vision", None):
        config.llm_model_vision = args.modelo_vision


def _imprimir_resumen(final: dict) -> None:
    ext = final.get("extraccion", {})
    meta = ext.get("metadatos", {})
    liq = final.get("liquidacion")
    resumen = {
        "estado": final.get("estado"),
        "documento_existente": final.get("documento_existente"),
        "documento_id": final.get("documento_id"),
        "archivo": final.get("nombre_archivo"),
        "clasificacion": {k: v for k, v in final.get("clasificacion", {}).items() if k != "paginas"},
        "proveedor_modelo": f"{_cfg().llm_provider}:{_cfg().modelo}",
        "tipo_documento": meta.get("tipo_documento"),
        "titulo": meta.get("titulo"),
        "fecha_documento": meta.get("fecha_documento"),
        "entidades": {k: len(ext.get(k, [])) for k in
                      ("personas", "organizaciones", "direcciones", "eventos", "unidades", "montos", "secciones")},
        "liquidacion": (
            {"periodo": liq.get("periodo"), "vencimientos": [liq.get("primer_vencimiento"), liq.get("segundo_vencimiento")],
             "rubros": len(liq.get("rubros", [])), "gastos": len(liq.get("gastos", [])),
             "unidades": liq.get("filas_prorrateo"), "filas_no_parseadas": liq.get("filas_no_parseadas")}
            if liq else None
        ),
        "costo": final.get("costo"),
        "segundos_total": final.get("segundos_total"),
        "persistido": final.get("persistido"),
        "errores": final.get("errores", []),
    }
    print(json.dumps(resumen, ensure_ascii=False, indent=2))


def _administraciones(parser: argparse.ArgumentParser, args) -> int:
    """Sin backfill automático: la base real se asigna a mano con esto. Los errores salen con rc=1 y un mensaje,
    sin traceback, y antes de tocar la base si son de argumentos."""
    from .almacen import postgres

    if args.asignar is None and args.a is not None:
        parser.error("--a va con --asignar CONSORCIO")
    if args.asignar is not None and args.a is None:
        parser.error("--asignar necesita --a ID (ver los ids con `consorcio administraciones`)")
    if args.asignar is not None and args.quitar is not None:
        parser.error("--asignar y --quitar no van juntos")
    if args.crear is not None and not 1 <= len(" ".join(args.crear.split())) <= 120:
        parser.error("--crear necesita un nombre de 1 a 120 caracteres")
    try:
        if args.crear is not None:
            print(json.dumps({"creada": postgres.crear_administracion(args.crear)}, ensure_ascii=False))
        if args.asignar is not None:
            postgres.asignar_administracion(args.asignar, args.a)
        if args.quitar is not None:
            postgres.asignar_administracion(args.quitar, None)
    except postgres.ConsorcioNoEncontrado as e:
        parser.exit(1, f"consorcio: error: no existe el consorcio {e.args[0]!r} (ver `consorcio consorcios`)\n")
    except postgres.AdministracionNoEncontrada as e:
        parser.exit(1, f"consorcio: error: no existe la Administración {e.args[0]} "
                       "(ver `consorcio administraciones`)\n")
    for fila in postgres.listar_administraciones():
        print(json.dumps(fila, ensure_ascii=False))
    return 0


def _cfg():
    from .config import config

    return config


if __name__ == "__main__":
    sys.exit(main())
