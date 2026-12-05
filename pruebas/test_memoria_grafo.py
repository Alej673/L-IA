import requests

from core import intenciones as nlp
from core import memoria_grafo


def test_extraer_archivos_codigo_desde_mensaje_y_salida_go():
    mensaje = "Revisa core/cerebro.py y dime qué rompe si toco intenciones.py"
    salida_go = """
    === ARCHIVOS MODIFICADOS (--porcelain) ===
     M core\\memoria_grafo.py
    === ARCHIVO: web/app.py ===
    """
    archivos = memoria_grafo.extraer_archivos_relevantes(mensaje, salida_go)
    assert archivos == [
        "core/cerebro.py",
        "intenciones.py",
        "core/memoria_grafo.py",
        "web/app.py",
    ]


def test_extraer_archivos_codigo_deduplica_y_respeta_limite():
    texto = "a.py b.py a.py c.go d.js e.ts f.html g.css h.sql"
    archivos = nlp.extraer_archivos_codigo(texto, limite=6)
    assert len(archivos) == 6
    assert archivos[0] == "a.py"
    assert archivos.count("a.py") == 1


def test_consultar_grafo_estructural_ok(monkeypatch):
    capturado = {}

    class _FakeResp:
        status_code = 200

        def json(self):
            return {
                "repo": "L-IA",
                "prompt_context": "Blast radius: core/cerebro.py -> api.py | Decision: D-01",
                "files_queried": ["core/cerebro.py"],
            }

    def _fake_post(url, json=None, timeout=None):
        capturado["url"] = url
        capturado["json"] = json
        capturado["timeout"] = timeout
        return _FakeResp()

    monkeypatch.setattr(memoria_grafo.requests, "post", _fake_post)

    res = memoria_grafo.consultar_grafo_estructural(
        mensaje="Analiza core/cerebro.py",
        ruta_repo_activo=r"C:\Users\ACER\Desktop\Documentos\Proyecto de IA\L-IA",
        lang="es",
    )
    assert capturado["url"].endswith("/api/context/batch")
    assert capturado["json"]["repo_name"] == "L-IA"
    assert capturado["json"]["files"] == ["core/cerebro.py"]
    assert "Blast radius" in res


def test_consultar_grafo_fallback_silencioso_si_servidor_caido(monkeypatch):
    def _fake_post_caido(*args, **kwargs):
        raise requests.ConnectionError("Connection refused")

    monkeypatch.setattr(memoria_grafo.requests, "post", _fake_post_caido)

    res = memoria_grafo.consultar_grafo_estructural("Revisa core/cerebro.py")
    assert res == ""


def test_iniciar_servicio_grafo_respeta_autostart_desactivado(monkeypatch):
    monkeypatch.setenv("LIA_GRAPH_AUTOSTART", "0")
    assert memoria_grafo.iniciar_servicio_grafo() is False