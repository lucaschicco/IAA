"""Tapar datos personales antes de que lleguen a MLflow (docs/desarrollo/2026-11-27-spec-privacidad-trazas.md,
opción B). Los patrones y los conocidos armados a mano no necesitan base de datos ni MLflow; leer los
conocidos de Postgres sí (caso 6), y ese test borra la base de prueba."""
import pytest

from consorcio import datos_personales
from consorcio.datos_personales import Conocidos, cargar_conocidos, tapar, tapar_valor

# Caso 1: mails, CUIT, DNI y teléfonos, con el texto de alrededor intacto
TAPA = [
    ("Escribime a ana.perez@ejemplo.com mañana", "Escribime a [MAIL] mañana"),
    ("CUIT 20-12345678-3 del proveedor", "CUIT [CUIT] del proveedor"),
    ("cuit 20123456783", "cuit [CUIT]"),
    ("DNI 12.345.678, piso 2", "DNI [DNI], piso 2"),
    ("documento 12345678", "documento [DNI]"),
    ("llamame al 11 4567-8901", "llamame al [TELEFONO]"),
    ("llamame al +54 9 11 4567-8901 hoy", "llamame al [TELEFONO] hoy"),
    ("celular 15-4567-8901", "celular [TELEFONO]"),
    ("fijo 4567-8901", "fijo [TELEFONO]"),
    ("whatsapp 1145678901", "whatsapp [TELEFONO]"),
    # 02/12: el teléfono del proveedor se guarda en E.164, todo junto con el +54 (mantenimiento)
    ("mi número es +5491145678901", "mi número es [TELEFONO]"),
    ("fijo +541145678901.", "fijo [TELEFONO]."),
]

# Caso 2: importes, períodos, fechas y unidades no son datos personales y tienen que seguir legibles
NO_TAPA = [
    "Te corresponde pagar $ 110.000,00 en agosto",
    "El total fue 1.100.000,00",
    "Se juntaron $ 1.100.000 para la bomba",
    "Período 2026-08",
    "La cuota vence 2026-08-10",
    "La UF 3 es el 2-A",
    "Silencio de 22 a 8",
    "El porcentual es 4,5 %",
    "Hola, ¿cómo pago las expensas?",
]

# Caso 3: direcciones y nombres por patrón
PATRONES = [
    ("Vivo en Av. Rivadavia 1234, 3° B", "Vivo en [DIRECCION], 3° B"),
    ("la calle Mercedes 274 está cortada", "la [DIRECCION] está cortada"),
    ("constituye domicilio en Mercedes 274, CABA", "constituye domicilio en [DIRECCION], CABA"),
    ("Lo firmó la Sra. Ana Pérez ayer", "Lo firmó la Sra. [NOMBRE] ayer"),
    ("la propietaria PEREZ JUANA pidió la palabra", "la propietaria [NOMBRE] pidió la palabra"),
    ("el vecino del 3B hace ruido", "el vecino del 3B hace ruido"),
    # Nombres con "de", "del" o "de la" en el medio, y de cuatro palabras: antes quedaba a la vista el final
    ("la Sra. María del Carmen Pérez firmó", "la Sra. [NOMBRE] firmó"),
    ("el Sr. Juan de la Cruz llamó", "el Sr. [NOMBRE] llamó"),
    ("la propietaria MARIA DEL CARMEN PEREZ pidió la palabra", "la propietaria [NOMBRE] pidió la palabra"),
    # La unidad que sigue al nombre no es parte del nombre
    ("la Sra. Pérez de la UF 3 reclamó", "la Sra. [NOMBRE] de la UF 3 reclamó"),
]


# Caso 4: los nombres y direcciones que ya están en la base, aunque no tengan "Sra." o "calle" delante
CONOCIDOS = Conocidos(
    nombres=["JUAN CARLOS PEREZ", "Ana", "Ana Administradora (demo)"], direcciones=["Mercedes 274"]
)
CON_CONOCIDOS = [
    ("Hablé con Juan Carlos Pérez ayer", "Hablé con [NOMBRE] ayer"),
    ("hablé con JUAN CARLOS PÉREZ", "hablé con [NOMBRE]"),
    ("Vivo en Mercedes 274, 3° B", "Vivo en [DIRECCION], 3° B"),
    ("vivo en MERCEDES 274", "vivo en [DIRECCION]"),
    ("Me atendió Ana Administradora", "Me atendió [NOMBRE]"),  # lo que va entre paréntesis no cuenta
    # Ni los de menos de 5 letras ni una parte de otra palabra
    ("Ana preguntó por la bomba", "Ana preguntó por la bomba"),
    ("Mercedes 2745 es otro edificio", "Mercedes 2745 es otro edificio"),
    ("Juan Carlos Pereyra no es él", "Juan Carlos Pereyra no es él"),
]


@pytest.fixture(scope="module")
def base_demo():
    """Borra la base de prueba y carga `sembrar-demo` (solo contra una base descartable)."""
    from apoyo_web import vaciar_y_sembrar

    vaciar_y_sembrar()


@pytest.mark.parametrize(("texto", "esperado"), TAPA)
def test_tapa_mails_cuit_dni_y_telefonos(texto, esperado):
    assert tapar(texto) == esperado


@pytest.mark.parametrize("texto", NO_TAPA)
def test_no_tapa_importes_periodos_ni_unidades(texto):
    assert tapar(texto) == texto


@pytest.mark.parametrize(("texto", "esperado"), PATRONES)
def test_tapa_direcciones_y_nombres_por_patron(texto, esperado):
    assert tapar(texto) == esperado


def test_tapar_valor_recorre_estructuras_y_deja_claves_y_numeros():
    """Caso 5: la entrada de un span es un diccionario con listas adentro."""
    valor = {
        "entrada": "mi mail es ana.perez@ejemplo.com",
        "historial": [{"texto": "DNI 12345678", "uf": 3}, ("llamame al 4567-8901",)],
        "uf": 3,
        "ok": True,
        "nada": None,
    }
    assert tapar_valor(valor) == {
        "entrada": "mi mail es [MAIL]",
        "historial": [{"texto": "DNI [DNI]", "uf": 3}, ("llamame al [TELEFONO]",)],
        "uf": 3,
        "ok": True,
        "nada": None,
    }


@pytest.mark.parametrize(("texto", "esperado"), CON_CONOCIDOS)
def test_tapa_los_nombres_y_direcciones_conocidos(texto, esperado):
    assert tapar(texto, CONOCIDOS) == esperado


def test_tapar_valor_usa_los_conocidos():
    assert tapar_valor({"entrada": ["Soy Juan Carlos Pérez"]}, CONOCIDOS) == {"entrada": ["Soy [NOMBRE]"]}


def test_cargar_conocidos_trae_los_nombres_de_la_base(base_demo):
    """Caso 6: los usuarios de la demo y los propietarios de sus liquidaciones."""
    conocidos = cargar_conocidos()
    assert {"ana administradora", "pablo propietario", "persona inventada 1"} <= set(conocidos.nombres)
    assert tapar("Me atendió Pablo Propietario", conocidos) == "Me atendió [NOMBRE]"


def test_si_la_base_no_contesta_sigue_con_la_ultima_lista(monkeypatch):
    """Postgres caído no deja de tapar: sigue con la última lista leída y con los patrones."""
    lista = Conocidos(nombres=["Juan Carlos Pérez"])
    monkeypatch.setattr(datos_personales, "_cache", None)
    monkeypatch.setattr(datos_personales, "cargar_conocidos", lambda: lista)
    assert datos_personales.conocidos_vigentes() is lista

    def sin_base():
        raise OSError("Postgres no contesta")

    monkeypatch.setattr(datos_personales, "cargar_conocidos", sin_base)
    monkeypatch.setattr(datos_personales, "_VIGENCIA", 0.0)  # la lista ya venció: vuelve a leer y falla
    assert datos_personales.conocidos_vigentes() is lista
    monkeypatch.setattr(datos_personales, "_cache", None)  # sin una lista anterior quedan los patrones
    assert datos_personales.conocidos_vigentes().nombres == ()
