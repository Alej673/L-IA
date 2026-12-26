package main

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"
)

type GitRequest struct {
	Ruta string `json:"ruta"`
}

type GitResponse struct {
	Resultado string `json:"resultado"`
	Error     string `json:"error"`
}

const gitCmdTimeout = 15 * time.Second

func ejecutarGitConTimeout(ruta string, args ...string) ([]byte, error) {
	ctx, cancel := context.WithTimeout(context.Background(), gitCmdTimeout)
	defer cancel()

	cmd := exec.CommandContext(ctx, "git", args...)
	cmd.Dir = ruta
	return cmd.CombinedOutput()
}

// compactarDiff filtra el ruido de cabeceras Git y conserva solo archivo, hunks y líneas +/-
func compactarDiff(diffCrudo string) string {
	if strings.TrimSpace(diffCrudo) == "" {
		return ""
	}

	var sb strings.Builder
	for _, linea := range strings.Split(diffCrudo, "\n") {
		switch {
		case strings.HasPrefix(linea, "diff --git"),
			strings.HasPrefix(linea, "index "),
			strings.HasPrefix(linea, "--- "),
			strings.HasPrefix(linea, "old mode"),
			strings.HasPrefix(linea, "new mode"):
			continue
		case strings.HasPrefix(linea, "+++ b/"):
			sb.WriteString("\n=== ARCHIVO: " + strings.TrimPrefix(linea, "+++ b/") + " ===\n")
		case strings.HasPrefix(linea, "@@"),
			strings.HasPrefix(linea, "+"),
			strings.HasPrefix(linea, "-"):
			sb.WriteString(linea + "\n")
		}
	}
	return sb.String()
}

func getGitStatus(w http.ResponseWriter, r *http.Request) {
	var req GitRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(GitResponse{Error: "JSON inválido en la petición."})
		return
	}
	w.Header().Set("Content-Type", "application/json")

	gitPath := filepath.Join(req.Ruta, ".git")
	if _, err := os.Stat(gitPath); os.IsNotExist(err) {
		json.NewEncoder(w).Encode(GitResponse{Error: "La carpeta no está inicializada como repositorio Git."})
		return
	}

	outStatus, err := ejecutarGitConTimeout(req.Ruta, "status", "--short")
	if err != nil {
		json.NewEncoder(w).Encode(GitResponse{Error: fmt.Sprintf("Error ejecutando git status: %s", err.Error())})
		return
	}

	outLog, _ := ejecutarGitConTimeout(req.Ruta, "log", "-3", "--oneline")

	resultadoFinal := fmt.Sprintf("=== ESTADO DEL REPOSITORIO (%s) ===\n%s\n=== ÚLTIMOS COMMITS (Historial reciente) ===\n%s",
		req.Ruta, string(outStatus), string(outLog))

	json.NewEncoder(w).Encode(GitResponse{Resultado: resultadoFinal})
}

func getGitCambios(w http.ResponseWriter, r *http.Request) {
	var req GitRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(GitResponse{Error: "JSON inválido en la petición."})
		return
	}
	w.Header().Set("Content-Type", "application/json")

	gitPath := filepath.Join(req.Ruta, ".git")
	if _, err := os.Stat(gitPath); os.IsNotExist(err) {
		json.NewEncoder(w).Encode(GitResponse{Error: "La ruta no es un repositorio Git."})
		return
	}

	outStatus, err := ejecutarGitConTimeout(req.Ruta, "status", "--porcelain")
	if err != nil {
		json.NewEncoder(w).Encode(GitResponse{Error: fmt.Sprintf("Error ejecutando git status: %s", err.Error())})
		return
	}

	if len(strings.TrimSpace(string(outStatus))) == 0 {
		json.NewEncoder(w).Encode(GitResponse{Resultado: "No hay cambios pendientes en este repositorio."})
		return
	}

	// 1. Mapa global de todos los archivos modificados e impacto de líneas (--stat)
	outStat, errStat := ejecutarGitConTimeout(req.Ruta, "diff", "HEAD", "--stat")
	if errStat != nil {
		// Fallback por si es un repo recién inicializado sin primer commit (sin HEAD)
		outStat, _ = ejecutarGitConTimeout(req.Ruta, "diff", "--stat")
	}

	// 2. Diff unificado con solo 1 línea de contexto (-U1) para unstaged y staged
	outDiff, _ := ejecutarGitConTimeout(req.Ruta, "diff", "-U1")
	outDiffCached, _ := ejecutarGitConTimeout(req.Ruta, "diff", "--cached", "-U1")

	diffCompacto := compactarDiff(string(outDiff)) + compactarDiff(string(outDiffCached))

	// Tope de seguridad (~6500 chars ≈ 1700 tokens) para no desbordar num_ctx=4096 de Gemma 2
	const maxCharsDiff = 6500
	if len(diffCompacto) > maxCharsDiff {
		diffCompacto = diffCompacto[:maxCharsDiff] + "\n... [diff truncado por límite de contexto; revisa el resumen --stat arriba]"
	}

	resultadoFinal := fmt.Sprintf(
		"=== ARCHIVOS MODIFICADOS (--porcelain) ===\n%s\n=== RESUMEN GLOBAL DE IMPACTO (--stat) ===\n%s\n=== CÓDIGO ALTERADO COMPACTO (-U1) ===\n%s",
		string(outStatus),
		strings.TrimSpace(string(outStat)),
		strings.TrimSpace(diffCompacto),
	)

	json.NewEncoder(w).Encode(GitResponse{Resultado: resultadoFinal})
}
