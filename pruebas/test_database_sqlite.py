"""Pruebas unitarias para integridad multi-sesión, workspace y corrupción en core/database.py."""
import json


def test_aislamiento_y_borrado_en_cascada_sesiones(db_inicializada):
    db = db_inicializada
    s1 = db.crear_sesion("Sesion 1")
    s2 = db.crear_sesion("Sesion 2")

    db.guardar_mensaje("user", "hola s1", sesion_id=s1)
    db.guardar_mensaje("user", "hola s2", sesion_id=s2)
    db.establecer_proyecto_git_activo(r"C:\repo1", sesion_id=s1)
    db.establecer_proyecto_git_activo(r"C:\repo2", sesion_id=s2)

    db.borrar_sesion(s1)

    assert db.obtener_historial_reciente(sesion_id=s1) == []
    assert db.obtener_proyecto_git_activo(sesion_id=s1) is None

    hist_s2 = db.obtener_historial_reciente(sesion_id=s2)
    assert len(hist_s2) == 1
    assert hist_s2[0]["mensaje"] == "hola s2"
    assert db.obtener_proyecto_git_activo(sesion_id=s2) == r"C:\repo2"


def test_rotacion_workspace_historial_lifo_y_deduplicado(db_inicializada):
    db = db_inicializada
    s2 = db.crear_sesion("Workspaces")

    for ruta in ("p1", "p2", "p3", "p4"):
        db.establecer_workspace_activo(ruta, sesion_id=s2)
        db.actualizar_workspace_resumen(f"resumen {ruta}", sesion_id=s2)

    # Re-fijar p2 (ya presente en historial) debe promoverlo a activo y limpiar resumen
    db.establecer_workspace_activo("p2", sesion_id=s2)

    assert db.obtener_workspace_activo(sesion_id=s2) == "p2"
    ctx = db.construir_contexto_ia(sesion_id=s2)
    assert ctx["workspace_resumen"] is None

    historial = json.loads(ctx["workspace_historial"])
    rutas = [item["ruta"] for item in historial]
    assert len(rutas) == 3
    assert len(set(rutas)) == 3
    assert rutas[0] == "p4"


def test_corrupcion_clamping_transaccional(db_inicializada):
    db = db_inicializada
    assert db.modificar_nivel_corrupcion(150) == 100
    assert db.obtener_nivel_corrupcion() == 100

    assert db.modificar_nivel_corrupcion(-250) == 0
    assert db.obtener_nivel_corrupcion() == 0


def test_construir_contexto_filtra_hechos_internos(db_inicializada):
    db = db_inicializada
    s2 = db.crear_sesion("Contexto")
    db.modificar_nivel_corrupcion(35)
    db.guardar_hecho("color_favorito", "azul", "usuario")
    db.guardar_hecho("flag_interno", "1", "sistema")
    db.guardar_hecho("workspace_legacy", "x", "usuario")

    ctx = db.construir_contexto_ia(sesion_id=s2)
    claves = {h["clave"] for h in ctx["hechos"]}
    assert "color_favorito" in claves
    assert "nivel_corrupcion" not in claves
    assert "flag_interno" not in claves
    assert "workspace_legacy" not in claves
    assert ctx["nivel_corrupcion"] == 35


def test_buscar_doc_ids_por_ruta_normalizada(db_inicializada, tmp_path):
    db = db_inicializada
    ruta_real = tmp_path / "SubDir" / "Manual.PDF"
    db.registrar_documento_rag("doc_manual_1", "Manual", "general", "documento", str(ruta_real), 4)

    ruta_variante = str(tmp_path).lower() + "/subdir/manual.pdf"
    assert db.buscar_doc_ids_por_ruta(ruta_variante) == ["doc_manual_1"]
