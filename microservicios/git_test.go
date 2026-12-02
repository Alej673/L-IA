package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io/fs"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

func tempDirGit(t *testing.T) string {
	t.Helper()
	dir := t.TempDir()
	// En Windows, Git marca .git/objects/* como solo lectura; limpiamos permisos antes de RemoveAll.
	t.Cleanup(func() {
		_ = filepath.WalkDir(dir, func(path string, d fs.DirEntry, err error) error {
			if err != nil {
				return nil
			}
			if d.IsDir() {
				_ = os.Chmod(path, 0o755)
			} else {
				_ = os.Chmod(path, 0o666)
			}
			return nil
		})
	})
	return dir
}

func ejecutarGit(t *testing.T, dir string, args ...string) string {
	t.Helper()
	cmd := exec.Command("git", args...)
	cmd.Dir = dir
	out, err := cmd.CombinedOutput()
	if err != nil {
		t.Fatalf("git %v en %s falló (%v): %s", args, dir, err, string(out))
	}
	return strings.TrimSpace(string(out))
}

func crearRepoTemporal(t *testing.T) string {
	t.Helper()
	dir := tempDirGit(t)
	ejecutarGit(t, dir, "init")
	ejecutarGit(t, dir, "config", "user.name", "L-IA Test")
	ejecutarGit(t, dir, "config", "user.email", "test@lia.local")
	ejecutarGit(t, dir, "config", "commit.gpgsign", "false")

	readme := filepath.Join(dir, "README.txt")
	if err := os.WriteFile(readme, []byte("linea inicial\n"), 0o644); err != nil {
		t.Fatalf("escribiendo README.txt: %v", err)
	}
	ejecutarGit(t, dir, "add", "README.txt")
	ejecutarGit(t, dir, "commit", "-m", "Commit inicial")
	return dir
}

func _postGit(t *testing.T, handler http.HandlerFunc, ruta string, body []byte) (*httptest.ResponseRecorder, GitResponse) {
	t.Helper()
	req := httptest.NewRequest(http.MethodPost, ruta, bytes.NewReader(body))
	rec := httptest.NewRecorder()
	handler(rec, req)

	var resp GitResponse
	if err := json.Unmarshal(rec.Body.Bytes(), &resp); err != nil {
		t.Fatalf("JSON inválido de %s: %v (body=%q)", ruta, err, rec.Body.String())
	}
	return rec, resp
}

func TestCompactarDiff(t *testing.T) {
	if got := compactarDiff("   \n\t "); got != "" {
		t.Fatalf("esperaba string vacío, obtuve %q", got)
	}

	diffCrudo := strings.Join([]string{
		"diff --git a/core/app.py b/core/app.py",
		"old mode 100644",
		"new mode 100755",
		"index 1111111..2222222 100644",
		"--- a/core/app.py",
		"+++ b/core/app.py",
		"@@ -1,3 +1,3 @@",
		" linea sin cambios",
		"-valor = 1",
		"+valor = 2",
	}, "\n")

	compacto := compactarDiff(diffCrudo)
	for _, prohibido := range []string{"diff --git", "old mode", "new mode", "index ", "--- a/", "linea sin cambios"} {
		if strings.Contains(compacto, prohibido) {
			t.Fatalf("el diff compacto no debería incluir %q:\n%s", prohibido, compacto)
		}
	}
	for _, esperado := range []string{"=== ARCHIVO: core/app.py ===", "@@ -1,3 +1,3 @@", "-valor = 1", "+valor = 2"} {
		if !strings.Contains(compacto, esperado) {
			t.Fatalf("falta %q en el diff compacto:\n%s", esperado, compacto)
		}
	}
}

func TestGetGitStatus_RamaModificadosYSinRastrear(t *testing.T) {
	dir := crearRepoTemporal(t)
	ejecutarGit(t, dir, "checkout", "-b", "feature/pruebas-go")
	if rama := ejecutarGit(t, dir, "rev-parse", "--abbrev-ref", "HEAD"); rama != "feature/pruebas-go" {
		t.Fatalf("esperaba rama 'feature/pruebas-go', obtuve %q", rama)
	}

	if err := os.WriteFile(filepath.Join(dir, "nota.txt"), []byte("hola\n"), 0o644); err != nil {
		t.Fatalf("escribiendo nota.txt: %v", err)
	}
	ejecutarGit(t, dir, "add", "nota.txt")
	ejecutarGit(t, dir, "commit", "-m", "Commit en rama feature")

	if err := os.WriteFile(filepath.Join(dir, "README.txt"), []byte("linea modificada\n"), 0o644); err != nil {
		t.Fatalf("modificando README.txt: %v", err)
	}
	if err := os.WriteFile(filepath.Join(dir, "pendiente.txt"), []byte("sin rastrear\n"), 0o644); err != nil {
		t.Fatalf("creando pendiente.txt: %v", err)
	}

	body, _ := json.Marshal(GitRequest{Ruta: dir})
	rec, resp := _postGit(t, getGitStatus, "/git/estado", body)

	if rec.Code != http.StatusOK || resp.Error != "" {
		t.Fatalf("fallo inesperado: code=%d error=%q", rec.Code, resp.Error)
	}
	for _, esperado := range []string{
		"=== ESTADO DEL REPOSITORIO",
		"=== ÚLTIMOS COMMITS",
		"M README.txt",
		"?? pendiente.txt",
		"Commit en rama feature",
	} {
		if !strings.Contains(resp.Resultado, esperado) {
			t.Fatalf("faltaba %q en resultado:\n%s", esperado, resp.Resultado)
		}
	}
}

func TestGetGitCambios_LimpioCambiosSinHeadYTruncado(t *testing.T) {
	t.Run("sin_cambios", func(t *testing.T) {
		dir := crearRepoTemporal(t)
		body, _ := json.Marshal(GitRequest{Ruta: dir})
		rec, resp := _postGit(t, getGitCambios, "/git/cambios", body)

		if rec.Code != http.StatusOK || resp.Error != "" {
			t.Fatalf("fallo inesperado: code=%d error=%q", rec.Code, resp.Error)
		}
		if resp.Resultado != "No hay cambios pendientes en este repositorio." {
			t.Fatalf("resultado inesperado en repo limpio: %q", resp.Resultado)
		}
	})

	t.Run("staged_unstaged_y_untracked", func(t *testing.T) {
		dir := crearRepoTemporal(t)
		if err := os.WriteFile(filepath.Join(dir, "README.txt"), []byte("linea modificada\n"), 0o644); err != nil {
			t.Fatalf("modificando README.txt: %v", err)
		}
		if err := os.WriteFile(filepath.Join(dir, "nuevo_staged.txt"), []byte("staged line\n"), 0o644); err != nil {
			t.Fatalf("creando nuevo_staged.txt: %v", err)
		}
		ejecutarGit(t, dir, "add", "nuevo_staged.txt")
		if err := os.WriteFile(filepath.Join(dir, "untracked.txt"), []byte("sin seguimiento\n"), 0o644); err != nil {
			t.Fatalf("creando untracked.txt: %v", err)
		}

		body, _ := json.Marshal(GitRequest{Ruta: dir})
		rec, resp := _postGit(t, getGitCambios, "/git/cambios", body)

		if rec.Code != http.StatusOK || resp.Error != "" {
			t.Fatalf("fallo inesperado: code=%d error=%q", rec.Code, resp.Error)
		}
		for _, esperado := range []string{
			"=== ARCHIVOS MODIFICADOS (--porcelain) ===",
			"=== RESUMEN GLOBAL DE IMPACTO (--stat) ===",
			"=== CÓDIGO ALTERADO COMPACTO (-U1) ===",
			"M README.txt",
			"A  nuevo_staged.txt",
			"?? untracked.txt",
			"+linea modificada",
			"+staged line",
		} {
			if !strings.Contains(resp.Resultado, esperado) {
				t.Fatalf("falta %q en resultado:\n%s", esperado, resp.Resultado)
			}
		}
	})

	t.Run("repo_sin_head", func(t *testing.T) {
		dir := tempDirGit(t)
		ejecutarGit(t, dir, "init")
		if err := os.WriteFile(filepath.Join(dir, "inicial.txt"), []byte("primer contenido\n"), 0o644); err != nil {
			t.Fatalf("creando inicial.txt: %v", err)
		}
		ejecutarGit(t, dir, "add", "inicial.txt")

		body, _ := json.Marshal(GitRequest{Ruta: dir})
		rec, resp := _postGit(t, getGitCambios, "/git/cambios", body)

		if rec.Code != http.StatusOK || resp.Error != "" {
			t.Fatalf("fallo inesperado en repo sin HEAD: code=%d error=%q", rec.Code, resp.Error)
		}
		if !strings.Contains(resp.Resultado, "+primer contenido") {
			t.Fatalf("esperaba el diff staged en repo sin HEAD:\n%s", resp.Resultado)
		}
	})

	t.Run("diff_largo_truncado", func(t *testing.T) {
		dir := crearRepoTemporal(t)
		var sb strings.Builder
		for i := 0; i < 350; i++ {
			sb.WriteString(fmt.Sprintf("linea_de_codigo_larga_%03d = 'contenido_para_superar_el_limite_de_6500_chars'\n", i))
		}
		if err := os.WriteFile(filepath.Join(dir, "README.txt"), []byte(sb.String()), 0o644); err != nil {
			t.Fatalf("escribiendo diff largo: %v", err)
		}

		body, _ := json.Marshal(GitRequest{Ruta: dir})
		rec, resp := _postGit(t, getGitCambios, "/git/cambios", body)

		if rec.Code != http.StatusOK || resp.Error != "" {
			t.Fatalf("fallo inesperado: code=%d error=%q", rec.Code, resp.Error)
		}
		if !strings.Contains(resp.Resultado, "[diff truncado por límite de contexto") {
			t.Fatalf("se esperaba marcador de truncado en diff > 6500 chars:\n%s", resp.Resultado)
		}
	})
}

func TestGitEndpoints_SinGitYBodyMalformado(t *testing.T) {
	sinGit := t.TempDir()
	bodySinGit, _ := json.Marshal(GitRequest{Ruta: sinGit})

	recStatus, respStatus := _postGit(t, getGitStatus, "/git/estado", bodySinGit)
	if recStatus.Code != http.StatusOK || respStatus.Error != "La carpeta no está inicializada como repositorio Git." {
		t.Fatalf("respuesta inesperada en /git/estado sin .git: code=%d resp=%+v", recStatus.Code, respStatus)
	}

	recCambios, respCambios := _postGit(t, getGitCambios, "/git/cambios", bodySinGit)
	if recCambios.Code != http.StatusOK || respCambios.Error != "La ruta no es un repositorio Git." {
		t.Fatalf("respuesta inesperada en /git/cambios sin .git: code=%d resp=%+v", recCambios.Code, respCambios.Error)
	}

	for _, tc := range []struct {
		nombre  string
		ruta    string
		handler http.HandlerFunc
	}{
		{"git_estado", "/git/estado", getGitStatus},
		{"git_cambios", "/git/cambios", getGitCambios},
	} {
		t.Run("json_malformado_"+tc.nombre, func(t *testing.T) {
			rec, resp := _postGit(t, tc.handler, tc.ruta, []byte("{json_roto"))
			if rec.Code != http.StatusOK {
				t.Fatalf("esperaba 200 OK sin panic, obtuve %d", rec.Code)
			}
			if resp.Error == "" {
				t.Fatalf("se esperaba Error controlado ante JSON malformado en %s, obtuve %+v", tc.ruta, resp)
			}
		})
	}
}
