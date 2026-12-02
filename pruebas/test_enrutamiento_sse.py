"""Pruebas unitarias para el semáforo de rutas, estados visuales SSE y generador_sse."""
import json
import queue

import pytest

import api
from core import cerebro, config


def _intenciones(**overrides):
    base = {
        "forzar_pro": False,
        "codigo_pesado": False,
        "codigo_bruto": False,
        "vision": False,
        "web": False,
        "uncensored": False,
        "entorno_iot": False,
        "codigo": False,
        "git": False,
        "guardar_git": False,
        "estado_pc": False,
        "memorizar_documento": False,
        "buscar_archivo": False,
    }
    base.update(overrides)
    return base


@pytest.mark.parametrize(
    "tokens, overrides, esperado",
    [
        (4000, {}, ("Local", None, "conversacion_local")),
        (4001, {}, ("Nube", config.MODELO_NUBE_FLASH, "contexto_medio")),
        (3000, {"codigo": True}, ("Local", None, "conversacion_local")),
        (3001, {"codigo": True}, ("Nube", config.MODELO_NUBE_FLASH, "contexto_medio")),
        (15000, {"codigo_bruto": True}, ("Nube", config.MODELO_NUBE_FLASH, "contexto_medio")),
        (15001, {"codigo_bruto": True}, ("Nube", config.MODELO_NUBE_PRO, "codigo_contexto_grande")),
        (30001, {}, ("Nube", config.MODELO_NUBE_PRO, "contexto_grande")),
        (4000, {"uncensored": True}, ("Dolphin", None, "sin_filtros")),
        (4001, {"uncensored": True}, ("Nube", config.MODELO_NUBE_FLASH, "sin_filtros_no_cabe_en_local")),
        (500, {"forzar_pro": True, "vision": True, "entorno_iot": True}, ("Nube", config.MODELO_NUBE_PRO, "pedido_explicito")),
        (500, {"vision": True, "uncensored": True, "entorno_iot": True}, ("Nube", config.MODELO_NUBE_FLASH, "vision")),
    ],
)
def test_elegir_ruta_umbrales_y_prioridades(tokens, overrides, esperado):
    ruta = cerebro._elegir_ruta(_intenciones(**overrides), "mensaje normal", tokens)
    assert ruta == esperado


def test_describir_ruta_mensajes_espera_pro():
    ficha_codigo = cerebro._describir_ruta("Nube", config.MODELO_NUBE_PRO, "codigo_contexto_grande")
    assert ficha_codigo["perfil"] == "pro"
    assert ficha_codigo["mensaje_espera"] == "Analizando arquitectura..."

    ficha_grande = cerebro._describir_ruta("Nube", config.MODELO_NUBE_PRO, "contexto_grande")
    assert ficha_grande["perfil"] == "pro"
    assert ficha_grande["mensaje_espera"] == "Analizando a fondo..."


@pytest.mark.parametrize(
    "overrides, tipo_principal, hay_doc, esperado",
    [
        ({"git": True, "estado_pc": True, "memorizar_documento": True}, "rag_tecnico", True, "procesando_git"),
        ({"guardar_git": True, "estado_pc": True}, "casual", False, "procesando_git"),
        ({"estado_pc": True, "memorizar_documento": True}, "rag_tecnico", True, "procesando_sistema"),
        ({}, "rag_tecnico", True, "procesando_rag"),
        ({"memorizar_documento": True, "buscar_archivo": True}, "casual", True, "procesando_rag"),
        ({"buscar_archivo": True}, "casual", False, "procesando_doc"),
        ({}, "casual", True, "procesando_doc"),
        ({}, "casual", False, None),
    ],
)
def test_resolver_estado_visual_precedencia(overrides, tipo_principal, hay_doc, esperado):
    estado = cerebro._resolver_estado_visual(_intenciones(**overrides), tipo_principal, hay_doc)
    assert estado == esperado


def test_generador_sse_emite_y_corta_en_fin():
    cola = queue.Queue()
    cola.put({"tipo": "estado", "estado_visual": "procesando_git"})
    cola.put({"tipo": "chunk", "texto": "hola"})
    cola.put('data: {"efecto": "glitch"}|||\n\n')
    cola.put({"tipo": "fin", "origen": "Local"})
    cola.put({"tipo": "chunk", "texto": "no_debe_salir"})

    frames = list(api.generador_sse(cola))
    assert len(frames) == 4
    assert json.loads(frames[0].removeprefix("data: ").strip()) == {
        "tipo": "estado",
        "estado_visual": "procesando_git",
    }
    assert json.loads(frames[1].removeprefix("data: ").strip()) == {"tipo": "chunk", "texto": "hola"}
    assert frames[2] == 'data: {"efecto": "glitch"}|||\n\n'
    assert json.loads(frames[3].removeprefix("data: ").strip()) == {"tipo": "fin", "origen": "Local"}
    assert cola.get_nowait() == {"tipo": "chunk", "texto": "no_debe_salir"}


def test_generador_sse_timeout_emite_error(monkeypatch):
    monkeypatch.setattr(api, "TIMEOUT_COLA_STREAMING_SEGUNDOS", 0.01)
    cola = queue.Queue()

    frames = list(api.generador_sse(cola))
    assert len(frames) == 1
    payload = json.loads(frames[0].removeprefix("data: ").strip())
    assert payload["tipo"] == "error"
