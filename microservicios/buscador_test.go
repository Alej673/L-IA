package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func _crearArchivoPrueba(t *testing.T, ruta, contenido string) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(ruta), 0o755); err != nil {
		t.Fatalf("mkdir %s: %v", ruta, err)
	}
	if err := os.WriteFile(ruta, []byte(contenido), 0o644); err != nil {
		t.Fatalf("write %s: %v", ruta, err)
	}
}

func _postBuscar(t *testing.T, body []byte) (*httptest.ResponseRecorder, BuscarResponse) {
	t.Helper()
	req := httptest.NewRequest(http.MethodPost, "/archivos/buscar", bytes.NewReader(body))
	rec := httptest.NewRecorder()
	buscarArchivosHandler(rec, req)

	var resp BuscarResponse
	if err := json.Unmarshal(rec.Body.Bytes(), &resp); err != nil {
		t.Fatalf("respuesta JSON inválida: %v (body=%q)", err, rec.Body.String())
	}
	return rec, resp
}

func TestFiltrarCarpetasRaiz(t *testing.T) {
	base := filepath.Join(t.TempDir(), "base")
	hija := filepath.Join(base, "subcarpeta", "interna")
	hermana := base + "_extra"

	entrada := []string{
		"   ",
		"",
		hija,
		base + string(filepath.Separator) + ".",
		strings.ToUpper(base),
		hermana,
	}

	got := filtrarCarpetasRaiz(entrada)
	want := []string{filepath.Clean(base), filepath.Clean(hermana)}

	if len(got) != len(want) {
		t.Fatalf("esperaba %v, obtuve %v", want, got)
	}
	for i := range want {
		if !strings.EqualFold(got[i], want[i]) {
			t.Fatalf("índice %d: esperaba %q, obtuve %q", i, want[i], got[i])
		}
	}
}

func TestBuscarArchivos_ConcurrenteYExclusiones(t *testing.T) {
	tmp := t.TempDir()
	raizA := filepath.Join(tmp, "raizA")
	raizB := filepath.Join(tmp, "raizB")
	hijaA := filepath.Join(raizA, "docs")

	validoA := filepath.Join(hijaA, "reporte_objetivo.txt")
	validoB := filepath.Join(raizB, "anexo_objetivo.md")
	_crearArchivoPrueba(t, validoA, "contenido A")
	_crearArchivoPrueba(t, validoB, "contenido B")

	// Carpetas excluidas + ocultas + temporales de Office
	excluidas := []string{
		".venv", "venv", "node_modules", ".git", "__pycache__",
		"dist", "build", "vendor", "target", "lia_chroma_db",
		"AppData", "Saved", "Intermediate", ".oculto_dir",
	}
	for _, dir := range excluidas {
		_crearArchivoPrueba(t, filepath.Join(raizA, dir, "objetivo_ignorado.txt"), "ignorar")
	}
	_crearArchivoPrueba(t, filepath.Join(raizA, "~$objetivo.docx"), "temporal")
	_crearArchivoPrueba(t, filepath.Join(raizB, ".objetivo_oculto.txt"), "oculto")

	payload, _ := json.Marshal(BuscarRequest{
		PalabraClave: "objetivo",
		Carpetas:     []string{raizA, hijaA, raizB},
	})
	rec, resp := _postBuscar(t, payload)

	if rec.Code != http.StatusOK {
		t.Fatalf("esperaba 200 OK, obtuve %d", rec.Code)
	}
	if resp.Error != "" {
		t.Fatalf("error inesperado: %q", resp.Error)
	}
	if len(resp.Resultados) != 2 {
		t.Fatalf("esperaba exactamente 2 resultados válidos, obtuve %d: %+v", len(resp.Resultados), resp.Resultados)
	}

	encontrados := make(map[string]bool, 2)
	for _, item := range resp.Resultados {
		if item.FechaModif == "" || item.TamanoKB < 0 {
			t.Fatalf("metadatos inválidos en resultado: %+v", item)
		}
		encontrados[filepath.Clean(item.Ruta)] = true
	}
	if !encontrados[filepath.Clean(validoA)] || !encontrados[filepath.Clean(validoB)] {
		t.Fatalf("faltan rutas esperadas en %+v", encontrados)
	}
}

func TestBuscarArchivos_CorteTempranoAtomico20(t *testing.T) {
	tmp := t.TempDir()
	var carpetas []string

	for d := 0; d < 4; d++ {
		dir := filepath.Join(tmp, fmt.Sprintf("zona_%d", d))
		carpetas = append(carpetas, dir)
		for f := 0; f < 15; f++ {
			nombre := fmt.Sprintf("lote_%d_%02d.txt", d, f)
			_crearArchivoPrueba(t, filepath.Join(dir, nombre), "data")
		}
	}

	payload, _ := json.Marshal(BuscarRequest{
		PalabraClave: "lote_",
		Carpetas:     carpetas,
	})
	rec, resp := _postBuscar(t, payload)

	if rec.Code != http.StatusOK {
		t.Fatalf("esperaba 200 OK, obtuve %d", rec.Code)
	}
	if resp.Error != "" {
		t.Fatalf("error inesperado: %q", resp.Error)
	}
	if len(resp.Resultados) != maxResultadosBusqueda {
		t.Fatalf("esperaba corte a %d resultados, obtuve %d", maxResultadosBusqueda, len(resp.Resultados))
	}

	unicos := make(map[string]struct{}, len(resp.Resultados))
	for _, r := range resp.Resultados {
		clave := strings.ToLower(filepath.Clean(r.Ruta))
		if _, dup := unicos[clave]; dup {
			t.Fatalf("ruta duplicada devuelta: %s", r.Ruta)
		}
		unicos[clave] = struct{}{}
	}
}

func TestBuscarArchivos_PalabraVacia(t *testing.T) {
	tmp := t.TempDir()
	_crearArchivoPrueba(t, filepath.Join(tmp, "archivo.txt"), "contenido")

	payload, _ := json.Marshal(BuscarRequest{
		PalabraClave: "   ",
		Carpetas:     []string{tmp},
	})
	rec, resp := _postBuscar(t, payload)

	if rec.Code != http.StatusOK {
		t.Fatalf("esperaba 200 OK, obtuve %d", rec.Code)
	}
	if resp.Error != "" {
		t.Fatalf("error inesperado: %q", resp.Error)
	}
	if resp.Resultados == nil || len(resp.Resultados) != 0 {
		t.Fatalf("esperaba slice vacío no nulo, obtuve %+v", resp.Resultados)
	}
	if !strings.Contains(rec.Body.String(), `"resultados":[]`) {
		t.Fatalf("se esperaba '\"resultados\":[]' en JSON crudo, obtuve %q", rec.Body.String())
	}
}

func TestBuscarArchivos_RutasInexistentesYJSONMalformado(t *testing.T) {
	t.Run("ruta_inexistente", func(t *testing.T) {
		noExiste := filepath.Join(t.TempDir(), "carpeta_fantasma")
		payload, _ := json.Marshal(BuscarRequest{
			PalabraClave: "algo",
			Carpetas:     []string{noExiste},
		})
		rec, resp := _postBuscar(t, payload)
		if rec.Code != http.StatusOK {
			t.Fatalf("esperaba 200 OK, obtuve %d", rec.Code)
		}
		if resp.Error != "" {
			t.Fatalf("error inesperado: %q", resp.Error)
		}
		if len(resp.Resultados) != 0 {
			t.Fatalf("esperaba 0 resultados, obtuve %d", len(resp.Resultados))
		}
	})

	t.Run("json_malformado", func(t *testing.T) {
		rec, resp := _postBuscar(t, []byte("{roto"))
		if rec.Code != http.StatusOK {
			t.Fatalf("esperaba 200 OK, obtuve %d", rec.Code)
		}
		if resp.Error != "Petición mal formada" {
			t.Fatalf("esperaba error 'Petición mal formada', obtuve %q", resp.Error)
		}
	})
}
