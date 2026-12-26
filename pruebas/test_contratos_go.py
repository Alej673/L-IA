"""Pruebas unitarias para contratos entre core/tools.py y el microservicio Go (sensor.exe)."""
import requests

from core import tools


class _DummyResponse:
    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


def test_obtener_estado_sistema_tonificacion_ram_y_malformada(monkeypatch):
    def _mock_get(payload):
        monkeypatch.setattr(tools.requests, "get", lambda url, timeout=4: _DummyResponse(payload))

    _mock_get({"cpu": "25.0%", "ram": "14.20GB de 16.00GB (88.8%)", "top_apps": "python.exe (10%)"})
    critico = tools.obtener_estado_sistema()
    assert "25.0%" in critico
    assert "python.exe" in critico
    assert "Alertas activas: RAM crítica (88.8%)" in critico

    _mock_get({"cpu": "12.0%", "ram": "6.72GB de 16.00GB (42.0%)", "top_apps": "code.exe (5%)"})
    holgado = tools.obtener_estado_sistema()
    assert "Estado general: holgado de memoria." in holgado

    _mock_get({"cpu": "40.0%", "ram": "10.40GB de 16.00GB (65.0%)", "top_apps": "chrome.exe (8%)"})
    normal = tools.obtener_estado_sistema()
    assert "Alertas activas:" not in normal
    assert "Estado general:" not in normal

    _mock_get({"cpu": "10.0%", "ram": "Desconocido", "top_apps": "N/A"})
    sin_pct = tools.obtener_estado_sistema()
    assert "CPU: 10.0%" in sin_pct
    assert "Alertas activas:" not in sin_pct


def test_obtener_estado_sistema_connection_error(monkeypatch):
    def _raise_conn(*args, **kwargs):
        raise requests.exceptions.ConnectionError("offline")

    monkeypatch.setattr(tools.requests, "get", _raise_conn)
    res = tools.obtener_estado_sistema()
    assert "ERROR: microservicio de hardware en Go" in res
    assert "sensor.exe" in res
    assert "desconectado" in res

def test_buscar_archivo_local_bloquea_secretos_sin_http(monkeypatch):
    llamado = False

    def _no_http(*args, **kwargs):
        nonlocal llamado
        llamado = True
        raise AssertionError("No debe invocar HTTP para archivos sensibles")

    monkeypatch.setattr(tools.requests, "post", _no_http)

    for secreto in (".env", "privada.pem"):
        res = tools.buscar_archivo_local(secreto)
        assert "🚫 Acceso denegado" in res
        assert not llamado


def test_buscar_archivo_local_filtra_secretos_y_desambigua(monkeypatch):
    monkeypatch.setattr(tools, "_cargar_config", lambda: {"carpetas_personalizadas": {}})
    payload_go = {
        "resultados": [
            {"ruta": r"C:\docs\.env", "tamano_kb": 1.0, "fecha": "2026-01-01 10:00"},
            {"ruta": r"C:\docs\a.py", "tamano_kb": 2.0, "fecha": "2026-01-01 10:00"},
            {"ruta": r"C:\docs\b.py", "tamano_kb": 3.0, "fecha": "2026-01-01 10:00"},
        ]
    }
    monkeypatch.setattr(tools.requests, "post", lambda url, json=None, timeout=10: _DummyResponse(payload_go))

    recibidas = []

    def _cb_cancela(opciones):
        recibidas.extend(opciones)
        return None

    res_cancelado = tools.buscar_archivo_local("script", callback_archivo=_cb_cancela)
    assert [item["ruta"] for item in recibidas] == [r"C:\docs\a.py", r"C:\docs\b.py"]
    assert "Operación cancelada" in res_cancelado

    lecturas = []

    def _fake_leer(ruta, busqueda_automatica=False):
        lecturas.append((ruta, busqueda_automatica))
        return "contenido_ok"

    monkeypatch.setattr(tools, "leer_archivo_local", _fake_leer)
    res_ok = tools.buscar_archivo_local("script", callback_archivo=lambda _: r"C:\docs\b.py")
    assert res_ok == "contenido_ok"
    assert lecturas == [(r"C:\docs\b.py", True)]


def test_buscar_archivo_local_unico_valido_y_offline(monkeypatch):
    monkeypatch.setattr(tools, "_cargar_config", lambda: {"carpetas_personalizadas": {}})
    payload_go = {
        "resultados": [
            {"ruta": r"C:\docs\.env", "tamano_kb": 1.0, "fecha": "2026-01-01 10:00"},
            {"ruta": r"C:\docs\unico.py", "tamano_kb": 2.0, "fecha": "2026-01-01 10:00"},
        ]
    }
    monkeypatch.setattr(tools.requests, "post", lambda url, json=None, timeout=10: _DummyResponse(payload_go))

    lecturas = []
    monkeypatch.setattr(
        tools,
        "leer_archivo_local",
        lambda ruta, busqueda_automatica=False: lecturas.append((ruta, busqueda_automatica)) or "auto_leido",
    )

    res = tools.buscar_archivo_local("unico", callback_archivo=lambda _: (_ for _ in ()).throw(AssertionError("No debe pedir desambiguación")))
    assert res == "auto_leido"
    assert lecturas == [(r"C:\docs\unico.py", True)]

    def _raise_conn(*args, **kwargs):
        raise requests.exceptions.ConnectionError("offline")

    monkeypatch.setattr(tools.requests, "post", _raise_conn)
    res_off = tools.buscar_archivo_local("unico")
    assert "[DIRECTIVA ESTRICTA: El motor de búsqueda Go está offline" in res_off


def test_leer_repositorio_git_contratos(monkeypatch, tmp_path):
    inexistente = str(tmp_path / "no_existe")
    monkeypatch.setattr(
        tools.requests,
        "post",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("No debe llamar HTTP si la ruta no existe")),
    )
    assert "Error: La ruta" in tools.leer_repositorio_git(inexistente)

    monkeypatch.setattr(
        tools.requests,
        "post",
        lambda url, json=None, timeout=5: _DummyResponse({"error": "La carpeta no está inicializada como repositorio Git."}),
    )
    res_err = tools.leer_repositorio_git(str(tmp_path))
    assert "Error desde el motor Git:" in res_err

    def _raise_conn(*args, **kwargs):
        raise requests.exceptions.ConnectionError("offline")

    monkeypatch.setattr(tools.requests, "post", _raise_conn)
    res_off = tools.leer_repositorio_git(str(tmp_path))
    assert "[DIRECTIVA ESTRICTA: Tu módulo de control de versiones (Go) está desconectado" in res_off
