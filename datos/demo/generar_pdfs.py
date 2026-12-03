"""PDFs sintéticos del Edificio Las Palmeras (demo-palmeras) para la demo de la POC.

Todo es inventado y coherente con la semilla (agente/semilla.py): UF 1-A a 3-A, "Administración Demo" y los
proveedores "(demo)". Sin teléfonos, DNI ni direcciones reales.

    docker run --rm -v "$PWD/datos/demo:/d" -w /d python:3.12-slim \
        sh -c "pip install -q fpdf2==2.8.3 && python generar_pdfs.py"
"""
from pathlib import Path

from fpdf import FPDF

EDIFICIO = "Edificio Las Palmeras"
ADMIN = "Administración Demo"


def pdf(nombre: str, titulo: str, bloques: list[tuple[str, str]]) -> None:
    doc = FPDF()
    doc.set_auto_page_break(True, margin=18)
    doc.add_page()
    doc.set_font("Helvetica", "B", 15)
    doc.multi_cell(0, 8, titulo, align="C", new_x="LMARGIN", new_y="NEXT")
    doc.ln(2)
    doc.set_font("Helvetica", "", 10)
    doc.multi_cell(0, 6, f"{EDIFICIO} (consorcio de propiedad horizontal, datos ficticios de demostración)", align="C", new_x="LMARGIN", new_y="NEXT")
    doc.ln(4)
    for encabezado, texto in bloques:
        if encabezado:
            doc.set_font("Helvetica", "B", 11)
            doc.multi_cell(0, 7, encabezado, new_x="LMARGIN", new_y="NEXT")
        doc.set_font("Helvetica", "", 11)
        doc.multi_cell(0, 6, texto, new_x="LMARGIN", new_y="NEXT")
        doc.ln(2)
    doc.output(str(Path(__file__).with_name(nombre)))


pdf("reglamento-copropiedad-las-palmeras.pdf", "Reglamento de copropiedad y administración", [
    ("Artículo 1. Objeto", f"Este reglamento rige el {EDIFICIO}, compuesto por cinco unidades funcionales: 1-A, 1-B, "
     "2-A, 2-B y 3-A, más los espacios comunes: palier, escaleras, ascensor, terraza, salón de usos múltiples (SUM) "
     "y tanque de agua."),
    ("Artículo 2. Administración", f"La administración está a cargo de {ADMIN}, designada por la asamblea. Lleva los "
     "libros del consorcio, liquida las expensas mensuales, contrata a los proveedores de mantenimiento y responde "
     "las consultas y reclamos de los propietarios."),
    ("Artículo 3. Expensas", "Cada unidad paga las expensas según su porcentual. Vencen el día 10 de cada mes. "
     "Pasado el vencimiento se aplica un interés punitorio del 3 % mensual."),
    ("Artículo 4. Mascotas", "Se permite la tenencia de mascotas pequeñas en las unidades, siempre que no molesten a "
     "los vecinos y circulen con correa por los espacios comunes. Los dueños limpian lo que ensucien sus mascotas. "
     "Las mascotas no pueden permanecer en la terraza ni en el SUM."),
    ("Artículo 5. Ruidos", "Entre las 22 y las 8 horas no se pueden hacer ruidos molestos ni obras en las unidades. "
     "Los fines de semana el horario de descanso se extiende hasta las 10 horas."),
    ("Artículo 6. Obras en las unidades", "Las obras se hacen de lunes a viernes de 9 a 18 horas. El propietario avisa "
     "a la administración por escrito con 48 horas de anticipación. No se pueden modificar la fachada, los muros "
     "estructurales ni las instalaciones comunes sin aprobación de la asamblea. Los escombros se retiran en bolsas "
     "y nunca se dejan en el palier."),
    ("Artículo 7. Terraza", "La terraza es de uso común. Se puede usar de 9 a 22 horas. Está prohibido hacer fuego "
     "fuera de la parrilla y tender ropa. Para reuniones de más de 10 personas se reserva como el SUM."),
    ("Artículo 8. Salón de usos múltiples (SUM)", "El SUM se usa con reserva previa según su reglamento interno. "
     "Cada unidad puede reservarlo hasta dos veces por mes."),
    ("Artículo 9. Asamblea ordinaria", "La asamblea ordinaria se reúne una vez por año, en el mes de abril, para "
     "aprobar la rendición de cuentas y el presupuesto. La convoca la administración con 10 días de anticipación, "
     "por escrito y con el orden del día."),
    ("Artículo 10. Asamblea extraordinaria", "La asamblea extraordinaria la convoca la administración cuando lo "
     "considere necesario o cuando lo pidan propietarios que representen al menos el 20 % de los porcentuales."),
    ("Artículo 11. Mayorías", "Las decisiones se toman por mayoría absoluta de los porcentuales presentes. Para "
     "modificar este reglamento hacen falta dos tercios de la totalidad de los porcentuales."),
    ("Artículo 12. Fondo de reserva", "El consorcio mantiene un fondo de reserva para gastos imprevistos. Su monto "
     "mensual lo fija la asamblea y se cobra junto con las expensas."),
])

pdf("reglamento-sum-y-terraza-las-palmeras.pdf", "Reglamento interno del SUM y la terraza", [
    ("1. Horarios", "El SUM se puede usar de domingo a jueves de 10 a 23 horas, y viernes, sábados y vísperas de "
     "feriado de 10 a 2 horas. La terraza cierra a las 22 horas todos los días."),
    ("2. Reservas", "Las reservas se piden a la administración con al menos 72 horas de anticipación. Cada unidad "
     "puede reservar el SUM hasta dos veces por mes. Si dos unidades piden la misma fecha, tiene prioridad la que "
     "pidió primero. La reserva se cancela sin cargo hasta 24 horas antes."),
    ("3. Depósito", "Al reservar se deja un depósito de garantía de $ 30.000. La administración lo devuelve dentro de "
     "los 5 días hábiles si el SUM se entrega limpio y sin daños. Si hay roturas, el costo se descuenta del depósito "
     "y la diferencia se carga en las expensas de la unidad."),
    ("4. Capacidad", "La capacidad máxima del SUM es de 30 personas y la de la terraza, de 20 personas."),
    ("5. Limpieza", "Quien reservó deja el SUM y la terraza limpios y con la basura embolsada antes de las 12 horas "
     "del día siguiente."),
    ("6. Música", "Después de las 22 horas la música se mantiene a volumen bajo y con las ventanas cerradas."),
    ("7. Parrilla", "La parrilla de la terraza se reserva junto con el SUM o por separado, con las mismas reglas. "
     "El carbón y la limpieza corren por cuenta de quien la usa."),
])

pdf("acta-asamblea-2026-11-las-palmeras.pdf", "Acta de asamblea extraordinaria del 18 de noviembre de 2026", [
    ("", "En la Ciudad de Buenos Aires, a los 18 días de noviembre de 2026, a las 19 horas, se reúnen en el SUM los "
     f"propietarios del {EDIFICIO}, convocados por {ADMIN}. Están presentes las unidades 1-A, 1-B, 2-A y 3-A, que "
     "suman el 80 % de los porcentuales. Preside la reunión la administración."),
    ("Punto 1. Pintura del palier", "La asamblea aprueba por mayoría pintar el palier y las escaleras de todos los "
     "pisos en marzo de 2027, con un presupuesto de $ 1.200.000, que se paga con el fondo de reserva. Se posterga "
     "así la pintura que se había previsto para septiembre. Los trabajos se harán de lunes a viernes de 9 a 17 horas."),
    ("Punto 2. Cambio de proveedor de ascensores", "Por las demoras en las reparaciones de los últimos meses, la "
     "asamblea aprueba por unanimidad cambiar el proveedor de mantenimiento del ascensor a partir del 1 de enero de "
     "2027. La administración pedirá tres presupuestos y elegirá el más conveniente; mientras tanto sigue "
     "Ascensores Inventados (demo) con la revisión mensual."),
    ("Punto 3. Aumento del fondo de reserva", "La asamblea aprueba aumentar el fondo de reserva de $ 15.000 a "
     "$ 25.000 por unidad por mes, a partir de las expensas de diciembre de 2026, para cubrir la pintura y el cambio "
     "de bomba de agua previsto para 2027."),
    ("Punto 4. Uso de la terraza", "Se recuerda que la terraza cierra a las 22 horas y que las mascotas no pueden "
     "permanecer en ella."),
    ("", "Sin más temas que tratar, se levanta la sesión a las 20:30 horas."),
])

pdf("circular-corte-de-agua-las-palmeras.pdf", "Circular de la administración: corte de agua programado", [
    ("", f"A los propietarios e inquilinos del {EDIFICIO}:"),
    ("Qué pasa", "Por la limpieza y desinfección del tanque de agua, que hace Higiene Inventada (demo), se cortará el "
     "suministro de agua en todo el edificio."),
    ("Cuándo", "El martes 15 de diciembre de 2026, de 9 a 13 horas. Si el trabajo termina antes, el agua vuelve antes."),
    ("Qué hacer durante el corte de agua", "Durante el corte de agua, junten agua en recipientes para usar durante la "
     "mañana. Durante el corte de agua, apaguen los termotanques y calefones. Durante el corte de agua, no dejen "
     "canillas abiertas. Cuando vuelva el agua, déjenla correr unos minutos antes de usarla, porque puede salir "
     "turbia."),
    ("Consultas", f"Ante cualquier duda, escriban a {ADMIN} por el asistente o por la web del consorcio."),
])
