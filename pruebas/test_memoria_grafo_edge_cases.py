import time
import requests

from core import cerebro, memoria_grafo, prompt_builder


def test_circuit_breaker_evita_reintentos_cuando_servidor_cae(monkeypatch):
    llamadas = {"count": 0}

    def _fake_post_caido(*args, **kwargs):
        llamadas["count"] += 1
        raise requests.ConnectionError("Connection refused")

    monkeypatch.setattr(memoria_grafo.requests, "post", _fake_post_caido)
    monkeypatch.setattr(memoria_grafo, "_cooldown_hasta", 0.0)

    # 1er intento: intenta conectar y activa el cooldown de 15s
    assert memoria_grafo.consultar_grafo_estructural("Revisa core/cerebro.py") == ""
    assert llamadas["count"] == 1

    # 2do intento inmediato: cortocircuita en memoria sin golpear red
    assert memoria_grafo.consultar_grafo_estructural("Revisa core/intenciones.py") == ""
    assert llamadas["count"] == 1


def test_techo_defensivo_recorta_respuesta_larga_del_grafo(monkeypatch):
    texto_gigante = "A" * 2500

    class _FakeResp:
        status_code = 200

        def json(self):
            return {"prompt_context": texto_gigante}

    monkeypatch.setattr(memoria_grafo, "_cooldown_hasta", 0.0)
    monkeypatch.setattr(memoria_grafo.requests, "post", lambda *a, **kw: _FakeResp())

    res = memoria_grafo.consultar_grafo_estructural("Analiza core/cerebro.py")
    assert len(res) == memoria_grafo._MAX_CHARS_GRAFO
    assert res.endswith("...")


def test_iniciar_servicio_grafo_limpia_proceso_si_falla_healthcheck(monkeypatch, tmp_path):
    # Preparamos estructura minima falsa para pasar la validacion de rutas
    web_dir = tmp_path / "web"
    web_dir.mkdir()
    (web_dir / "app.py").write_text("# dummy", encoding="utf-8")
    py_dir = tmp_path / "venv" / "Scripts"
    py_dir.mkdir(parents=True)
    (py_dir / "python.exe").write_text("", encoding="utf-8")

    monkeypatch.setenv("LIA_GRAPH_AUTOSTART", "1")
    monkeypatch.setenv("LIA_GRAPH_ROOT", str(tmp_path))

    estado = {"detenido": False}

    class _FakeProc:
        pid = 99999

        def poll(self):
            return None

    monkeypatch.setattr(memoria_grafo, "servidor_grafo_activo", lambda *a, **kw: False)
    monkeypatch.setattr(memoria_grafo.subprocess, "Popen", lambda *a, **kw: _FakeProc())
    monkeypatch.setattr(time, "sleep", lambda _: None)
    monkeypatch.setattr(
        memoria_grafo,
        "detener_servicio_grafo",
        lambda: estado.update({"detenido": True}),
    )

    assert memoria_grafo.iniciar_servicio_grafo() is False
    assert estado["detenido"] is True


def test_prompt_builder_inyecta_grafo_sin_pisar_modo_codigo(db_inicializada):
    prompt = prompt_builder.obtener_instrucciones_sistema(
        intencion_detectada="codigo",
        contexto_rag=None,
        sesion_id="default",
        contexto_grafo="Blast radius: core/cerebro.py -> api.py",
    )
    assert "MEMORIA ESTRUCTURAL DEL REPOSITORIO (RELATE GRAPH)" in prompt
    assert "Blast radius: core/cerebro.py -> api.py" in prompt
    # Verifica que NO activa la regla restrictiva de ChromaDB
    assert "CONOCIMIENTO RECUPERADO DE MEMORIA TÉCNICA (CHROMADB)" not in prompt


def test_registrar_traza_grafo_async_envia_payload_y_prefijo_lia(monkeypatch):
    enviado = {}

    def _fake_post(url, json=None, timeout=None):
        enviado["url"] = url
        enviado["json"] = json

    class _SyncThread:
        def __init__(self, target, daemon=None):
            self._target = target

        def start(self):
            self._target()

    monkeypatch.setattr(memoria_grafo, "_cooldown_hasta", 0.0)
    monkeypatch.setattr(memoria_grafo.requests, "post", _fake_post)
    monkeypatch.setattr(memoria_grafo.threading, "Thread", _SyncThread)

    memoria_grafo.registrar_traza_grafo_async(
        sesion_id="tab_42",
        titulo="Depurando el puente de memoria",
        archivos=["core/cerebro.py", "api.py"],
        ruta_repo_activo=r"C:\Users\ACER\Desktop\Documentos\Proyecto de IA\L-IA",
    )

    assert enviado["url"].endswith("/api/session/trace")
    assert enviado["json"]["session_id"] == "lia_tab_42"
    assert enviado["json"]["repo_name"] == "L-IA"
    assert enviado["json"]["files"] == ["core/cerebro.py", "api.py"]


def test_procesar_mensaje_inyecta_grafo_y_registra_traza_en_turno_codigo(
    db_inicializada, monkeypatch
):
    capturado = {"system_prompt": "", "traza_archivos": None}

    monkeypatch.setattr(
        memoria_grafo,
        "consultar_grafo_estructural",
        lambda **kw: "Blast radius: core/cerebro.py -> api.py (Decision: Semaforo v3)",
    )
    monkeypatch.setattr(
        memoria_grafo,
        "registrar_traza_grafo_async",
        lambda **kw: capturado.update({"traza_archivos": kw.get("archivos")}),
    )

    def _fake_local(instrucciones_sistema, *args, **kwargs):
        capturado["system_prompt"] = instrucciones_sistema
        return "Listo, revisé core/cerebro.py."

    monkeypatch.setattr(cerebro, "responder_con_local", _fake_local)
    monkeypatch.setattr(cerebro, "responder_con_nube", _fake_local)

    respuesta, _ = cerebro._procesar_mensaje(
        "Revisa core/cerebro.py por favor",
        callback_ui=None,
        callback_stream=None,
        callback_estado=None,
        sesion_id="default",
        usar_voz=False,
    )

    assert "revisé core/cerebro.py" in respuesta
    assert "Blast radius: core/cerebro.py -> api.py" in capturado["system_prompt"]
    assert capturado["traza_archivos"] == ["core/cerebro.py"]