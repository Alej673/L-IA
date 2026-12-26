package main

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"os/exec"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/shirou/gopsutil/v3/cpu"
	"github.com/shirou/gopsutil/v3/disk"
	"github.com/shirou/gopsutil/v3/host"
	"github.com/shirou/gopsutil/v3/mem"
	"github.com/shirou/gopsutil/v3/process"
)

type CPUInfo struct {
	GlobalPct     float64   `json:"global_pct"`
	NucleosPct    []float64 `json:"nucleos_pct,omitempty"`
	PicoNucleoPct float64   `json:"pico_nucleo_pct"`
	HilosAltos80  int       `json:"hilos_sobre_80"`
	HilosLogicos  int       `json:"hilos_logicos"`
}

type MemoriaInfo struct {
	UsadaGB      float64 `json:"usada_gb"`
	TotalGB      float64 `json:"total_gb"`
	DisponibleGB float64 `json:"disponible_gb"`
	UsadaPct     float64 `json:"usada_pct"`
	SwapUsadaGB  float64 `json:"swap_usada_gb"`
	SwapTotalGB  float64 `json:"swap_total_gb"`
	SwapPct      float64 `json:"swap_pct"`
}

type GPUInfo struct {
	Disponible   bool    `json:"disponible"`
	Nombre       string  `json:"nombre,omitempty"`
	UsoPct       float64 `json:"uso_pct,omitempty"`
	VRAMUsadaMB  float64 `json:"vram_usada_mb,omitempty"`
	VRAMTotalMB  float64 `json:"vram_total_mb,omitempty"`
	VRAMPct      float64 `json:"vram_pct,omitempty"`
	TemperaturaC float64 `json:"temperatura_c,omitempty"`
	ConsumoWatts float64 `json:"consumo_watts,omitempty"`
}

type DiscoInfo struct {
	Ruta     string  `json:"ruta"`
	LibreGB  float64 `json:"libre_gb"`
	TotalGB  float64 `json:"total_gb"`
	UsadoPct float64 `json:"usado_pct"`
}

type ProcesoResumen struct {
	Nombre      string  `json:"nombre"`
	Subprocesos int     `json:"subprocesos"`
	RAMPct      float64 `json:"ram_pct"`
	RAMMB       float64 `json:"ram_mb"`
	CPUPct      float64 `json:"cpu_pct"`
}

type SystemStatus struct {
	// Campos legados (compatibilidad con tools.py / pruebas existentes)
	CPU     string `json:"cpu"`
	RAM     string `json:"ram"`
	TopApps string `json:"top_apps"`

	// Telemetría estructurada (Fase 1)
	CPUDetalle     CPUInfo          `json:"cpu_detalle"`
	MemoriaDetalle MemoriaInfo      `json:"memoria_detalle"`
	GPU            GPUInfo          `json:"gpu"`
	Discos         []DiscoInfo      `json:"discos"`
	TopRAM         []ProcesoResumen `json:"top_ram"`
	TopCPU         []ProcesoResumen `json:"top_cpu"`
	UptimeHoras    float64          `json:"uptime_horas"`
	ResumenTexto   string           `json:"resumen_texto"`
}

func round1(v float64) float64 {
	return float64(int(v*10+0.5)) / 10
}

func round2(v float64) float64 {
	return float64(int(v*100+0.5)) / 100
}

func leerGPU() GPUInfo {
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()

	cmd := exec.CommandContext(
		ctx,
		"nvidia-smi",
		"--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw",
		"--format=csv,noheader,nounits",
	)
	var out bytes.Buffer
	cmd.Stdout = &out
	if err := cmd.Run(); err != nil {
		return GPUInfo{Disponible: false}
	}

	line := strings.TrimSpace(out.String())
	if line == "" {
		return GPUInfo{Disponible: false}
	}
	// Si hubiera más de una línea, nos quedamos con la primera GPU
	if idx := strings.Index(line, "\n"); idx != -1 {
		line = strings.TrimSpace(line[:idx])
	}

	parts := strings.Split(line, ",")
	if len(parts) < 6 {
		return GPUInfo{Disponible: false}
	}

	parseFloat := func(s string) float64 {
		v, err := strconv.ParseFloat(strings.TrimSpace(s), 64)
		if err != nil {
			return 0
		}
		return v
	}

	used := parseFloat(parts[2])
	total := parseFloat(parts[3])
	vramPct := 0.0
	if total > 0 {
		vramPct = round1((used / total) * 100)
	}

	return GPUInfo{
		Disponible:   true,
		Nombre:       strings.TrimSpace(parts[0]),
		UsoPct:       round1(parseFloat(parts[1])),
		VRAMUsadaMB:  round1(used),
		VRAMTotalMB:  round1(total),
		VRAMPct:      vramPct,
		TemperaturaC: round1(parseFloat(parts[4])),
		ConsumoWatts: round1(parseFloat(parts[5])),
	}
}

func leerDiscos() []DiscoInfo {
	partitions, err := disk.Partitions(false)
	if err != nil {
		return nil
	}
	vistos := make(map[string]bool)
	var discos []DiscoInfo

	for _, p := range partitions {
		mount := p.Mountpoint
		if mount == "" || vistos[mount] {
			continue
		}
		vistos[mount] = true

		usage, errU := disk.Usage(mount)
		if errU != nil || usage == nil || usage.Total == 0 {
			continue
		}
		const gb = 1024 * 1024 * 1024
		discos = append(discos, DiscoInfo{
			Ruta:     mount,
			LibreGB:  round2(float64(usage.Free) / gb),
			TotalGB:  round2(float64(usage.Total) / gb),
			UsadoPct: round1(usage.UsedPercent),
		})
	}
	return discos
}

func leerProcesosAgrupados() ([]ProcesoResumen, []ProcesoResumen) {
	procs, err := process.Processes()
	if err != nil {
		return nil, nil
	}

	type acc struct {
		subprocesos int
		ramPct      float64
		ramBytes    uint64
		cpuPct      float64
	}
	mapa := make(map[string]*acc)

	for _, p := range procs {
		name, errN := p.Name()
		if errN != nil || name == "" {
			continue
		}
		entry, ok := mapa[name]
		if !ok {
			entry = &acc{}
			mapa[name] = entry
		}
		entry.subprocesos++

		if memPct, errM := p.MemoryPercent(); errM == nil && memPct > 0 {
			entry.ramPct += float64(memPct)
		}
		if memInfo, errMI := p.MemoryInfo(); errMI == nil && memInfo != nil {
			entry.ramBytes += memInfo.RSS
		}
		if cpuPct, errC := p.CPUPercent(); errC == nil && cpuPct > 0 {
			entry.cpuPct += cpuPct
		}
	}

	const mb = 1024 * 1024
	lista := make([]ProcesoResumen, 0, len(mapa))
	for name, a := range mapa {
		lista = append(lista, ProcesoResumen{
			Nombre:      name,
			Subprocesos: a.subprocesos,
			RAMPct:      round1(a.ramPct),
			RAMMB:       round1(float64(a.ramBytes) / mb),
			CPUPct:      round1(a.cpuPct),
		})
	}

	porRAM := make([]ProcesoResumen, len(lista))
	copy(porRAM, lista)
	sort.Slice(porRAM, func(i, j int) bool {
		return porRAM[i].RAMMB > porRAM[j].RAMMB
	})
	if len(porRAM) > 5 {
		porRAM = porRAM[:5]
	}

	porCPU := make([]ProcesoResumen, len(lista))
	copy(porCPU, lista)
	sort.Slice(porCPU, func(i, j int) bool {
		return porCPU[i].CPUPct > porCPU[j].CPUPct
	})
	if len(porCPU) > 3 {
		porCPU = porCPU[:3]
	}

	return porRAM, porCPU
}

func construirResumenTexto(s SystemStatus) string {
	var b strings.Builder
	b.WriteString(fmt.Sprintf("CPU: %.1f%% global (%d hilos, pico núcleo: %.1f%%, hilos >80%%: %d)\n",
		s.CPUDetalle.GlobalPct, s.CPUDetalle.HilosLogicos, s.CPUDetalle.PicoNucleoPct, s.CPUDetalle.HilosAltos80))
	b.WriteString(fmt.Sprintf("RAM: %.2f/%.2f GB (%.1f%%, libre real: %.2f GB) | Swap: %.2f/%.2f GB (%.1f%%)\n",
		s.MemoriaDetalle.UsadaGB, s.MemoriaDetalle.TotalGB, s.MemoriaDetalle.UsadaPct, s.MemoriaDetalle.DisponibleGB,
		s.MemoriaDetalle.SwapUsadaGB, s.MemoriaDetalle.SwapTotalGB, s.MemoriaDetalle.SwapPct))

	if s.GPU.Disponible {
		b.WriteString(fmt.Sprintf("GPU (%s): %.1f%% uso | VRAM: %.0f/%.0f MB (%.1f%%) | Temp: %.0f°C | %.1fW\n",
			s.GPU.Nombre, s.GPU.UsoPct, s.GPU.VRAMUsadaMB, s.GPU.VRAMTotalMB, s.GPU.VRAMPct,
			s.GPU.TemperaturaC, s.GPU.ConsumoWatts))
	} else {
		b.WriteString("GPU: nvidia-smi no disponible\n")
	}

	if len(s.Discos) > 0 {
		parts := make([]string, 0, len(s.Discos))
		for _, d := range s.Discos {
			parts = append(parts, fmt.Sprintf("%s %.1f%% usado (%.1f GB libres de %.1f GB)", d.Ruta, d.UsadoPct, d.LibreGB, d.TotalGB))
		}
		b.WriteString("Discos: " + strings.Join(parts, " | ") + "\n")
	}

	if len(s.TopRAM) > 0 {
		parts := make([]string, 0, len(s.TopRAM))
		for _, p := range s.TopRAM {
			parts = append(parts, fmt.Sprintf("%s [%dx] %.0f MB (%.1f%%)", p.Nombre, p.Subprocesos, p.RAMMB, p.RAMPct))
		}
		b.WriteString("Top RAM: " + strings.Join(parts, ", ") + "\n")
	}

	if len(s.TopCPU) > 0 {
		parts := make([]string, 0, len(s.TopCPU))
		for _, p := range s.TopCPU {
			parts = append(parts, fmt.Sprintf("%s [%dx] %.1f%%", p.Nombre, p.Subprocesos, p.CPUPct))
		}
		b.WriteString("Top CPU: " + strings.Join(parts, ", ") + "\n")
	}

	b.WriteString(fmt.Sprintf("Uptime: %.1f horas", s.UptimeHoras))
	return b.String()
}

func getSystemStatus(w http.ResponseWriter, r *http.Request) {
	var (
		wg          sync.WaitGroup
		cpuGlobal   float64
		cpuPerCore  []float64
		errCPU      error
		memInfo     MemoriaInfo
		gpuInfo     GPUInfo
		discos      []DiscoInfo
		topRAM      []ProcesoResumen
		topCPU      []ProcesoResumen
		uptimeHoras float64
	)

	wg.Add(6)

	// 1. CPU global + por núcleo en una sola muestra de 1s
	go func() {
		defer wg.Done()
		perCore, err := cpu.Percent(time.Second, true)
		if err != nil || len(perCore) == 0 {
			errCPU = err
			return
		}
		cpuPerCore = make([]float64, len(perCore))
		sum := 0.0
		for i, v := range perCore {
			rv := round1(v)
			cpuPerCore[i] = rv
			sum += rv
		}
		cpuGlobal = round1(sum / float64(len(perCore)))
	}()

	// 2. RAM + Swap
	go func() {
		defer wg.Done()
		const gb = 1024 * 1024 * 1024
		if vMem, err := mem.VirtualMemory(); err == nil && vMem != nil {
			memInfo.UsadaGB = round2(float64(vMem.Used) / gb)
			memInfo.TotalGB = round2(float64(vMem.Total) / gb)
			memInfo.DisponibleGB = round2(float64(vMem.Available) / gb)
			memInfo.UsadaPct = round1(vMem.UsedPercent)
		}
		if sMem, err := mem.SwapMemory(); err == nil && sMem != nil {
			memInfo.SwapUsadaGB = round2(float64(sMem.Used) / gb)
			memInfo.SwapTotalGB = round2(float64(sMem.Total) / gb)
			memInfo.SwapPct = round1(sMem.UsedPercent)
		}
	}()

	// 3. GPU NVIDIA
	go func() {
		defer wg.Done()
		gpuInfo = leerGPU()
	}()

	// 4. Discos
	go func() {
		defer wg.Done()
		discos = leerDiscos()
	}()

	// 5. Procesos agrupados (Top 5 RAM / Top 3 CPU)
	go func() {
		defer wg.Done()
		topRAM, topCPU = leerProcesosAgrupados()
	}()

	// 6. Uptime
	go func() {
		defer wg.Done()
		if up, err := host.Uptime(); err == nil {
			uptimeHoras = round1(float64(up) / 3600.0)
		}
	}()

	wg.Wait()

	pico := 0.0
	altos := 0
	for _, v := range cpuPerCore {
		if v > pico {
			pico = v
		}
		if v >= 80.0 {
			altos++
		}
	}

	cpuStr := "Error"
	if errCPU == nil && len(cpuPerCore) > 0 {
		cpuStr = fmt.Sprintf("%.1f%%", cpuGlobal)
	}

	ramStr := "Error"
	if memInfo.TotalGB > 0 {
		ramStr = fmt.Sprintf("%.2fGB de %.2fGB (%.1f%%)",
			memInfo.UsadaGB, memInfo.TotalGB, memInfo.UsadaPct)
	}

	topApps := "No disponible"
	if len(topRAM) > 0 {
		limite := len(topRAM)
		if limite > 3 {
			limite = 3
		}
		parts := make([]string, 0, limite)
		for i := 0; i < limite; i++ {
			parts = append(parts, fmt.Sprintf("%s (%.1f%%)", topRAM[i].Nombre, topRAM[i].RAMPct))
		}
		topApps = strings.Join(parts, ", ")
	}

	status := SystemStatus{
		CPU:     cpuStr,
		RAM:     ramStr,
		TopApps: topApps,
		CPUDetalle: CPUInfo{
			GlobalPct:     cpuGlobal,
			NucleosPct:    cpuPerCore,
			PicoNucleoPct: pico,
			HilosAltos80:  altos,
			HilosLogicos:  len(cpuPerCore),
		},
		MemoriaDetalle: memInfo,
		GPU:            gpuInfo,
		Discos:         discos,
		TopRAM:         topRAM,
		TopCPU:         topCPU,
		UptimeHoras:    uptimeHoras,
	}
	status.ResumenTexto = construirResumenTexto(status)

	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(status)
}
