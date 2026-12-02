"""Pruebas unitarias para chunking RAG, umbral L2 y rollback compensatorio Chroma<->SQLite."""
from core import config, gestor_memoria
from core.memoria_rag import MemoriaRAG


class _FakeRAG:
    def __init__(self):
        self.vectores = {}
        self.eliminaciones_post_indexado = []
        self.resultados_busqueda = None

    def _fragmentar_texto_inteligente(self, texto, max_chars=config.CHUNK_SIZE, overlap=config.CHUNK_OVERLAP):
        return MemoriaRAG._fragmentar_texto_inteligente(None, texto, max_chars=max_chars, overlap=overlap)

    def indexar_documento(self, doc_id, texto_completo, titulo, grupo="general", tipo="documento", origen="archivo", chunks=None):
        chunks = chunks if chunks is not None else self._fragmentar_texto_inteligente(texto_completo)
        self.vectores[doc_id] = list(chunks)
        return len(chunks)

    def eliminar_vectores_por_doc(self, doc_id):
        if doc_id in self.vectores:
            self.eliminaciones_post_indexado.append(doc_id)
            del self.vectores[doc_id]

    def buscar_contexto(self, consulta, n_resultados=config.MAX_RAG_RESULTS):
        return self.resultados_busqueda


def test_fragmentar_texto_inteligente_casos_borde():
    assert MemoriaRAG._fragmentar_texto_inteligente(None, "") == []
    assert MemoriaRAG._fragmentar_texto_inteligente(None, "   \n\n  ") == []

    linea_larga = "".join(chr(65 + (i % 26)) for i in range(260))
    texto = f"Párrafo corto inicial.\n\n{linea_larga}"
    chunks = MemoriaRAG._fragmentar_texto_inteligente(None, texto, max_chars=100, overlap=25)

    assert len(chunks) >= 3
    assert all(chunk.strip() for chunk in chunks)

    chunks_linea = [c for c in chunks if c != "Párrafo corto inicial."]
    assert all(len(c) <= 100 for c in chunks_linea)
    assert chunks_linea[0][-25:] == chunks_linea[1][:25]


def test_asimilar_archivo_rollback_compensatorio_si_falla_sqlite(db_inicializada, monkeypatch, tmp_path):
    db = db_inicializada
    archivo = tmp_path / "guia.txt"
    archivo.write_text("Primera oración técnica.\n\nSegunda oración de arquitectura.", encoding="utf-8")

    fake_rag = _FakeRAG()
    monkeypatch.setattr(gestor_memoria, "_obtener_rag", lambda: fake_rag)

    def _fallar_sqlite(*args, **kwargs):
        raise RuntimeError("SQLite bloqueada")

    monkeypatch.setattr(db, "registrar_documento_rag", _fallar_sqlite)

    res = gestor_memoria.asimilar_archivo(str(archivo))
    doc_id_esperado = gestor_memoria._generar_doc_id(str(archivo))

    assert isinstance(res, str)
    assert "❌" in res
    assert fake_rag.vectores == {}
    assert fake_rag.eliminaciones_post_indexado == [doc_id_esperado]


def test_consultar_memoria_filtra_umbral_l2_y_deduplica_contador(db_inicializada, monkeypatch):
    db = db_inicializada
    db.registrar_documento_rag("doc_A", "Doc A", "general", "documento", r"C:\tmp\a.txt", 2)
    db.registrar_documento_rag("doc_B", "Doc B", "general", "documento", r"C:\tmp\b.txt", 1)

    fake_rag = _FakeRAG()
    fake_rag.resultados_busqueda = {
        "documents": [["frag A1", "frag A2 borde", "frag B lejano"]],
        "distances": [[0.40, 0.85, 0.86]],
        "metadatas": [[
            {"doc_id": "doc_A", "origen": "a.txt"},
            {"doc_id": "doc_A", "origen": "a.txt"},
            {"doc_id": "doc_B", "origen": "b.txt"},
        ]],
    }
    monkeypatch.setattr(gestor_memoria, "_obtener_rag", lambda: fake_rag)

    res = gestor_memoria.consultar_memoria("pregunta tecnica")
    assert res is not None
    assert res["documents"] == [["frag A1", "frag A2 borde"]]

    docs_bd = {d["doc_id"]: d for d in db.listar_documentos_rag()}
    assert docs_bd["doc_A"]["veces_consultado"] == 1
    assert docs_bd["doc_B"]["veces_consultado"] == 0

    fake_rag.resultados_busqueda = {
        "documents": [["muy lejano"]],
        "distances": [[0.90]],
        "metadatas": [[{"doc_id": "doc_A", "origen": "a.txt"}]],
    }
    assert gestor_memoria.consultar_memoria("sin coincidencia") is None
    docs_bd_despues = {d["doc_id"]: d for d in db.listar_documentos_rag()}
    assert docs_bd_despues["doc_A"]["veces_consultado"] == 1
