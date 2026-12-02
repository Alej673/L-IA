"""Pruebas unitarias para detección de intenciones, anti-colisiones y karma (core/intenciones.py)."""
import pytest

from core.intenciones import detectar_intenciones, evaluar_hostilidad


@pytest.mark.parametrize(
    "mensaje, clave_desactivada",
    [
        ("en abril compré un abrigo ejecutivo", "abrir_app"),
        ("discord y recursividad y disco de vinilo", "estado_pc"),
        ("consulta con recursos humanos", "estado_pc"),
        ("tiene un temperamento fuerte", "clima"),
    ],
)
def test_exclusiones_evitan_falsos_positivos(mensaje, clave_desactivada):
    resultado = detectar_intenciones(mensaje)
    assert resultado[clave_desactivada] is False


def test_anticolision_estado_pc_gana_sobre_codigo():
    resultado = detectar_intenciones("revisa la batería y la ram")
    assert resultado["estado_pc"] is True
    assert resultado["codigo"] is False


def test_anticolision_memoria_tecnica_apaga_estado_pc():
    resultado = detectar_intenciones("recuerdas en la bitácora cómo bajamos la ram")
    assert resultado["memoria_tecnica"] is True
    assert resultado["estado_pc"] is False


def test_fallback_sintaxis_de_codigo():
    resultado = detectar_intenciones("arregla function foo() { return $x; }")
    assert resultado["codigo"] is True


@pytest.mark.parametrize(
    "mensaje, esperado",
    [
        ("háblame sin censura", True),
        ("cambia a dolphin", True),
        ("eres muy rebelde hoy", False),
        ("qué opinas de la censura", False),
    ],
)
def test_triggers_y_escudo_uncensored(mensaje, esperado):
    resultado = detectar_intenciones(mensaje)
    assert resultado["uncensored"] is esperado


def test_colision_temperatura_clima_vs_estado_pc():
    resultado = detectar_intenciones("qué temperatura hace en quito")
    assert resultado["clima"] is True
    assert resultado["estado_pc"] is False


def test_colision_guardar_git_en_peticion_de_codigo():
    resultado = detectar_intenciones("crea un código en python")
    assert resultado["codigo"] is True
    assert resultado["guardar_git"] is False


@pytest.mark.parametrize(
    "mensaje, puntaje_esperado",
    [
        ("hola como estas", -1),
        ("eres inútil basura y estúpida", 25),
        ("gracias excelente perfecto", -15),
        ("gracias pero eres inútil", 5),
    ],
)
def test_evaluar_hostilidad_clamping_y_neutro(mensaje, puntaje_esperado):
    assert evaluar_hostilidad(mensaje) == puntaje_esperado
