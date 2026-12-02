package main

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"regexp"
	"strconv"
	"strings"
	"testing"
)

func TestGetSystemStatus_ContratoJSONYCoherencia(t *testing.T) {
	req := httptest.NewRequest(http.MethodGet, "/sistema", nil)
	rec := httptest.NewRecorder()

	getSystemStatus(rec, req)

	if rec.Code != http.StatusOK {
		t.Fatalf("esperaba 200 OK, obtuve %d", rec.Code)
	}
	contentType := rec.Header().Get("Content-Type")
	if !strings.Contains(contentType, "application/json") {
		t.Fatalf("Content-Type inesperado: %q", contentType)
	}

	var crudo map[string]any
	if err := json.Unmarshal(rec.Body.Bytes(), &crudo); err != nil {
		t.Fatalf("JSON inválido: %v (body=%q)", err, rec.Body.String())
	}
	for _, clave := range []string{"cpu", "ram", "top_apps"} {
		if _, ok := crudo[clave]; !ok {
			t.Fatalf("falta la clave %q en la respuesta JSON: %v", clave, crudo)
		}
	}

	var status SystemStatus
	if err := json.Unmarshal(rec.Body.Bytes(), &status); err != nil {
		t.Fatalf("no se pudo deserializar SystemStatus: %v", err)
	}

	reCPU := regexp.MustCompile(`^(\d+(?:\.\d+)?)%$`)
	matchCPU := reCPU.FindStringSubmatch(status.CPU)
	if matchCPU == nil {
		t.Fatalf("formato inesperado para cpu: %q", status.CPU)
	}
	cpuVal, err := strconv.ParseFloat(matchCPU[1], 64)
	if err != nil || cpuVal < 0 || cpuVal > 100 {
		t.Fatalf("porcentaje de CPU fuera de rango [0, 100]: %q", status.CPU)
	}

	reRAM := regexp.MustCompile(`^(\d+(?:\.\d+)?)GB de (\d+(?:\.\d+)?)GB \((\d+(?:\.\d+)?)%\)$`)
	matchRAM := reRAM.FindStringSubmatch(status.RAM)
	if matchRAM == nil {
		t.Fatalf("formato inesperado para ram: %q", status.RAM)
	}
	usedGB, _ := strconv.ParseFloat(matchRAM[1], 64)
	totalGB, _ := strconv.ParseFloat(matchRAM[2], 64)
	ramPct, _ := strconv.ParseFloat(matchRAM[3], 64)
	if usedGB < 0 || totalGB <= 0 || usedGB > totalGB+0.05 {
		t.Fatalf("valores de RAM incoherentes: used=%.2f total=%.2f (%q)", usedGB, totalGB, status.RAM)
	}
	if ramPct < 0 || ramPct > 100 {
		t.Fatalf("porcentaje de RAM fuera de rango [0, 100]: %q", status.RAM)
	}

	if strings.TrimSpace(status.TopApps) == "" {
		t.Fatalf("top_apps no debe venir vacío")
	}
	if status.TopApps != "No disponible" {
		reApp := regexp.MustCompile(`^(.+)\s+\((\d+(?:\.\d+)?)%\)$`)
		partes := strings.Split(status.TopApps, ", ")
		if len(partes) != 3 {
			t.Fatalf("se esperaban 3 procesos en top_apps, obtuve %d: %q", len(partes), status.TopApps)
		}
		for _, p := range partes {
			m := reApp.FindStringSubmatch(p)
			if m == nil {
				t.Fatalf("entrada de proceso mal formada: %q", p)
			}
			if strings.TrimSpace(m[1]) == "" {
				t.Fatalf("nombre de proceso vacío en %q", p)
			}
			appPct, _ := strconv.ParseFloat(m[2], 64)
			if appPct < 0 || appPct > 100 {
				t.Fatalf("porcentaje de proceso fuera de rango [0, 100]: %q", p)
			}
		}
	}
}
