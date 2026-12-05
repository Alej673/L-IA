"""
Configuración de aislamiento para pruebas unitarias de L-IA en `pruebas/`.

Evita efectos secundarios al importar módulos de `core/` o `api.py`:
- Inyecta `MagicMock()` en `sys.modules` para dependencias de escritorio/audio/ML en CI headless.
- Fuerza GEMINI_API_KEY dummy antes de importar `core.cerebro`.
- Neutraliza `tinytuya.Device`, `google.genai.Client`, `ollama` y `chromadb`.
- Redirige `core.database.DB_NAME` a `tmp_path` en cada test.
- Excluye los scripts manuales legados mediante `collect_ignore`.
"""
import os
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

_MODULOS_HEADLESS = (
    "sounddevice",
    "soundfile",
    "pygame",
    "mss",
    "pyperclip",
    "pygetwindow",
    "pyautogui",
    "win32gui",
    "win32process",
    "win32api",
    "vosk",
    "faster_whisper",
    "kokoro",
    "edge_tts",
    "tinytuya",
    "ollama",
    "chromadb",
    "sentence_transformers",
    "google.genai",
)
for _mod in _MODULOS_HEADLESS:
    sys.modules.setdefault(_mod, MagicMock())

_google_mod = sys.modules.setdefault("google", MagicMock())
_google_mod.genai = sys.modules["google.genai"]
_genai_types_mod = sys.modules.setdefault("google.genai.types", MagicMock())
sys.modules["google.genai"].types = _genai_types_mod

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

collect_ignore = [
    "test_busqueda_rag.py",
    "test_edge.py",
    "test_fragmentacion.py",
    "test_interceptor.py",
    "test_iot.py",
    "test_prompts.py",
    "test_sound.py",
    "test_tts.py",
    "test_workspace.py",
]

# Evita que core/cerebro.py falle o use credenciales reales al importarse.
os.environ["GEMINI_API_KEY"] = "test-dummy-gemini-key"
os.environ.setdefault("LIA_RADAR_VOZ", "0")
os.environ.setdefault("LIA_GRAPH_AUTOSTART", "0")


def _instalar_stubs_import_time() -> None:
    """Stubs previos a cualquier import de `core.*` o `api`."""
    # 0. python-multipart (FastAPI valida __version__ > "0.0.12" al importar UploadFile/Form en api.py)
    try:
        import python_multipart  # noqa: F401
    except ImportError:
        _pm_mod = types.ModuleType("python_multipart")
        _pm_mod.__version__ = "0.0.20"
        sys.modules["python_multipart"] = _pm_mod

    # 1. TinyTuya (control_iot.inicializar_dispositivos() se ejecuta al importar)
    class _DummyTuyaDevice:
        def __init__(self, *args, **kwargs):
            self.args = args
            self.kwargs = kwargs

        def set_version(self, *args, **kwargs):
            return None

        def set_socketPersistent(self, *args, **kwargs):
            return None

        def set_multiple_values(self, *args, **kwargs):
            raise AssertionError("Llamada real a Tuya prohibida en unit tests")

    try:
        import tinytuya  # type: ignore
        tinytuya.Device = _DummyTuyaDevice
    except ImportError:
        tinytuya_mod = types.ModuleType("tinytuya")
        tinytuya_mod.Device = _DummyTuyaDevice
        sys.modules["tinytuya"] = tinytuya_mod

    # 2. ChromaDB + SentenceTransformer (evita cargar cliente/modelo en disco/CPU)
    class _ForbiddenChroma:
        def __init__(self, *args, **kwargs):
            raise AssertionError("ChromaDB real prohibido en unit tests")

    chromadb_mod = types.ModuleType("chromadb")
    chromadb_mod.PersistentClient = _ForbiddenChroma
    chromadb_utils_mod = types.ModuleType("chromadb.utils")
    chromadb_ef_mod = types.ModuleType("chromadb.utils.embedding_functions")
    chromadb_ef_mod.SentenceTransformerEmbeddingFunction = _ForbiddenChroma
    chromadb_utils_mod.embedding_functions = chromadb_ef_mod
    chromadb_mod.utils = chromadb_utils_mod
    sys.modules["chromadb"] = chromadb_mod
    sys.modules["chromadb.utils"] = chromadb_utils_mod
    sys.modules["chromadb.utils.embedding_functions"] = chromadb_ef_mod

    # 3. Google GenAI Client (core/cerebro.py instancia genai.Client al importar)
    class _ForbiddenGeminiModels:
        def __getattr__(self, name):
            raise AssertionError(f"Llamada real a Gemini ({name}) prohibida en unit tests")

    class _DummyGenAIClient:
        def __init__(self, *args, **kwargs):
            self.models = _ForbiddenGeminiModels()

    try:
        from google import genai  # type: ignore
        genai.Client = _DummyGenAIClient
    except ImportError:
        google_mod = sys.modules.get("google") or types.ModuleType("google")
        genai_mod = types.ModuleType("google.genai")
        types_mod = types.ModuleType("google.genai.types")
        genai_mod.Client = _DummyGenAIClient
        genai_mod.types = types_mod
        google_mod.genai = genai_mod
        sys.modules["google"] = google_mod
        sys.modules["google.genai"] = genai_mod
        sys.modules["google.genai.types"] = types_mod

    # 4. Ollama (bloquea cualquier llamada accidental a chat/generate/ps)
    def _forbidden_ollama(*args, **kwargs):
        raise AssertionError("Llamada real a Ollama prohibida en unit tests")

    try:
        import ollama  # type: ignore
        ollama.chat = _forbidden_ollama
        ollama.generate = _forbidden_ollama
        ollama.ps = _forbidden_ollama
    except ImportError:
        ollama_mod = types.ModuleType("ollama")
        ollama_mod.chat = _forbidden_ollama
        ollama_mod.generate = _forbidden_ollama
        ollama_mod.ps = _forbidden_ollama
        sys.modules["ollama"] = ollama_mod


_instalar_stubs_import_time()


@pytest.fixture(autouse=True)
def _aislar_estado_global(monkeypatch, tmp_path):
    """Aísla SQLite y caché RAG en memoria para cada test individual."""
    import core.database as database

    monkeypatch.setattr(database, "DB_NAME", str(tmp_path / "lia_aislada.db"))
    gestor = sys.modules.get("core.gestor_memoria")
    if gestor is not None:
        monkeypatch.setattr(gestor, "_rag_instancia", None)


@pytest.fixture
def db_inicializada(monkeypatch, tmp_path):
    """Provee `core.database` apuntando a una base SQLite temporal ya inicializada."""
    import core.database as database

    monkeypatch.setattr(database, "DB_NAME", str(tmp_path / "test_lia.db"))
    database.inicializar_base_datos()
    return database
