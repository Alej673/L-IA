import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

import requests
from dotenv import load_dotenv

from core import intenciones as nlp
from core import rutas

_proceso_grafo: subprocess.Popen | None = None
_proceso_lock = threading.Lock()
_cooldown_hasta: float = 0.0
_MAX_CHARS_GRAFO = 1100


def _config_grafo() -> dict:
    load_dotenv(override=False)
    url = os.getenv("LIA_GRAPH_URL", "http://127.0.0.1:8090").rstrip("/")
    repo_default = os.getenv("LIA_GRAPH_DEFAULT_REPO", "L-IA")
    autostart = os.getenv("LIA_GRAPH_AUTOSTART", "1").strip().lower() in ("1", "true", "yes")
    graph_root = Path(os.getenv("LIA_GRAPH_ROOT", str(rutas.GRAPH_ROOT_DEFAULT)))
    parsed = urlparse(url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 8090
    return {
        "url": url,
        "host": host,
        "port": port,
        "repo_default": repo_default,
        "autostart": autostart,
        "graph_root": graph_root,
    }


def _resolver_python_grafo(graph_root: Path) -> Path | None:
    for rel_path in rutas.GRAPH_VENV_CANDIDATES_REL:
        candidato = graph_root / rel_path
        if candidato.exists():
            return candidato
    return None


def servidor_grafo_activo(url: str | None = None, timeout: float = 0.4) -> bool:
    target = (url or _config_grafo()["url"]).rstrip("/")
    try:
        resp = requests.get(f"{target}/api/graph", timeout=timeout)
        return resp.status_code == 200
    except Exception:
        return False


def iniciar_servicio_grafo() -> bool:
    """Garantiza que el microservicio HTTP de lia-context-graph este arriba."""
    global _proceso_grafo
    cfg = _config_grafo()
    if not cfg["autostart"]:
        return False

    if servidor_grafo_activo(cfg["url"], timeout=0.4):
        return True

    with _proceso_lock:
        if _proceso_grafo is not None and _proceso_grafo.poll() is None:
            return True

        app_script = cfg["graph_root"] / rutas.GRAPH_APP_FILE_REL
        py_bin = _resolver_python_grafo(cfg["graph_root"])
        if not app_script.exists() or py_bin is None:
            return False

        creation_flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        try:
            _proceso_grafo = subprocess.Popen(
                [
                    str(py_bin),
                    "-m",
                    "uvicorn",
                    "app:app",
                    "--host",
                    cfg["host"],
                    "--port",
                    str(cfg["port"]),
                    "--app-dir",
                    str(app_script.parent),
                ],
                cwd=str(cfg["graph_root"]),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creation_flags,
            )
        except Exception:
            _proceso_grafo = None
            return False

    for _ in range(10):
        if servidor_grafo_activo(cfg["url"], timeout=0.25):
            return True
        time.sleep(0.25)

    # Si no respondio en 2.5s, limpiamos el subproceso para no dejar huerfanos
    detener_servicio_grafo()
    return False


def detener_servicio_grafo() -> None:
    """Apaga el subproceso del grafo (y su arbol en Windows) si fue lanzado por L-IA."""
    global _proceso_grafo
    with _proceso_lock:
        proc = _proceso_grafo
        _proceso_grafo = None

    if proc is None:
        return

    try:
        if proc.poll() is None:
            if sys.platform == "win32":
                subprocess.run(
                    ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=5,
                )
            else:
                proc.terminate()
                proc.wait(timeout=3)
    except Exception:
        try:
            proc.kill()
            proc.wait(timeout=2)
        except Exception:
            pass


def extraer_archivos_relevantes(mensaje: str, contexto_git: str = "") -> list[str]:
    """Prioriza los archivos nombrados en el mensaje actual y luego los de Git."""
    archivos_msg = nlp.extraer_archivos_codigo(mensaje or "", limite=6)
    archivos_git = nlp.extraer_archivos_codigo(contexto_git or "", limite=6)
    combinados: list[str] = []
    for item in archivos_msg + archivos_git:
        if item not in combinados:
            combinados.append(item)
    return combinados[:6]


def inferir_nombre_repo(ruta_repo_activo: str | None = None) -> str:
    if ruta_repo_activo:
        nombre = Path(ruta_repo_activo).name.strip()
        if nombre:
            return nombre
    return _config_grafo()["repo_default"]


def consultar_grafo_estructural(
    mensaje: str,
    contexto_git: str = "",
    ruta_repo_activo: str | None = None,
    archivos_preextraidos: list[str] | None = None,
    lang: str = "es",
) -> str:
    """Consulta blast radius y decisiones vigentes (< ~250 tokens) via HTTP local."""
    global _cooldown_hasta
    if time.monotonic() < _cooldown_hasta:
        return ""

    cfg = _config_grafo()
    archivos = (
        archivos_preextraidos
        if archivos_preextraidos is not None
        else extraer_archivos_relevantes(mensaje, contexto_git)
    )
    repo_name = inferir_nombre_repo(ruta_repo_activo)

    try:
        resp = requests.post(
            f"{cfg['url']}/api/context/batch",
            json={
                "repo_name": repo_name,
                "files": archivos,
                "lang": lang,
            },
            timeout=1.0,
        )
        if resp.status_code != 200:
            return ""
        data = resp.json()
        texto = (data.get("prompt_context") or "").strip()
        if len(texto) > _MAX_CHARS_GRAFO:
            texto = texto[: _MAX_CHARS_GRAFO - 3] + "..."
        return texto
    except Exception:
        # Circuit breaker de 15s para no penalizar el TTFT si el servidor esta apagado
        _cooldown_hasta = time.monotonic() + 15.0
        return ""


def registrar_traza_grafo_async(
    sesion_id: str,
    titulo: str,
    archivos: list[str],
    ruta_repo_activo: str | None = None,
    decision_id: str | None = None,
    decision_title: str | None = None,
    decision_rationale: str | None = None,
    supersedes_id: str | None = None,
) -> None:
    """Registra de forma asincrona la sesion y archivos tocados en el grafo."""
    if (not archivos and not decision_title) or time.monotonic() < _cooldown_hasta:
        return

    cfg = _config_grafo()
    repo_name = inferir_nombre_repo(ruta_repo_activo)
    payload = {
        "session_id": f"lia_{sesion_id}",
        "title": titulo[:120] or f"Sesion {sesion_id}",
        "repo_name": repo_name,
        "files": archivos,
        "decision_id": decision_id,
        "decision_title": decision_title,
        "decision_rationale": decision_rationale,
        "supersedes_id": supersedes_id,
    }

    def _worker():
        try:
            requests.post(
                f"{cfg['url']}/api/session/trace",
                json=payload,
                timeout=1.5,
            )
        except Exception:
            pass

    threading.Thread(target=_worker, daemon=True).start()