import React, { useEffect, useState, useCallback, useRef } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { invoke } from '@tauri-apps/api/core';
import './VistaMemoria.css';

const GRAPH_URL = 'http://127.0.0.1:8090';

export default function VistaMemoria({
  abierta,
  onCerrar,
  omitirRestaurarVentana = false,
}) {
  // Estados: 'cerrado' | 'preparando' | 'centrando' | 'sumergiendo' | 'abierto' | 'saliendo'
  const [fase, setFase] = useState('cerrado');
  const [origenInicial, setOrigenInicial] = useState({ x: '50%', y: '50%' });
  const [centroDestino, setCentroDestino] = useState({ x: '50%', y: '50%' });
  const [servidorVerificado, setServidorVerificado] = useState(false);
  const [iframeListo, setIframeListo] = useState(false);
  const [errorServidor, setErrorServidor] = useState(false);
  const [cacheBust, setCacheBust] = useState(0);

  const faseRef = useRef('cerrado');
  const tieneOrigenPxRef = useRef(false);
  const timersRef = useRef([]);
  const fetchAbortRef = useRef(null);
  const sesionIdRef = useRef(0);
  const omitirRestaurarRef = useRef(omitirRestaurarVentana);
  const onCerrarRef = useRef(onCerrar);

  omitirRestaurarRef.current = omitirRestaurarVentana;
  onCerrarRef.current = onCerrar;

  const actualizarFase = useCallback((nueva) => {
    faseRef.current = nueva;
    setFase(nueva);
  }, []);

  const limpiarTimers = useCallback(() => {
    timersRef.current.forEach(clearTimeout);
    timersRef.current = [];
    if (fetchAbortRef.current) {
      fetchAbortRef.current.abort();
      fetchAbortRef.current = null;
    }
  }, []);

  const programar = useCallback((fn, ms) => {
    const id = setTimeout(fn, ms);
    timersRef.current.push(id);
    return id;
  }, []);

  const verificarServidorGrafo = useCallback(async (timeoutMs = 3500) => {
    if (fetchAbortRef.current) {
      fetchAbortRef.current.abort();
    }
    const ctrl = new AbortController();
    fetchAbortRef.current = ctrl;
    const timeoutId = setTimeout(() => ctrl.abort(), timeoutMs);

    try {
      await fetch(`${GRAPH_URL}/?ping=${Date.now()}`, {
        mode: 'no-cors',
        cache: 'no-store',
        signal: ctrl.signal,
      });
      return true;
    } catch {
      return false;
    } finally {
      clearTimeout(timeoutId);
      if (fetchAbortRef.current === ctrl) {
        fetchAbortRef.current = null;
      }
    }
  }, []);

  const iniciarInmersion = useCallback(async () => {
    limpiarTimers();
    const miSesion = ++sesionIdRef.current;

    setErrorServidor(false);
    setIframeListo(false);
    setServidorVerificado(false);
    setCacheBust(Date.now());

    // 1. Anclamos origen absoluto en el monitor sobre el núcleo real y cubrimos el HUD antes de maximizar
    const nucleoEl = document.querySelector('.nucleo-lia .centro-nucleo');
    if (nucleoEl) {
      const rect = nucleoEl.getBoundingClientRect();
      const availLeft = window.screen?.availLeft ?? 0;
      const availTop = window.screen?.availTop ?? 0;
      const absX = Math.max(0, window.screenX - availLeft + rect.left + rect.width / 2);
      const absY = Math.max(0, window.screenY - availTop + rect.top + rect.height / 2);
      tieneOrigenPxRef.current = true;
      setOrigenInicial({ x: `${absX}px`, y: `${absY}px` });
    } else {
      tieneOrigenPxRef.current = false;
      setOrigenInicial({ x: '50%', y: '50%' });
    }
    actualizarFase('preparando');

    // 2. Verificamos disponibilidad del grafo mientras expandimos la ventana nativa
    const [disponible] = await Promise.all([
      verificarServidorGrafo(),
      invoke('abrir_vista_memoria').catch((err) => {
        console.warn('No se pudo maximizar vía Tauri (¿modo web?):', err);
      }),
    ]);

    if (miSesion !== sesionIdRef.current) return;

    // 3. Esperamos ~110ms a que Windows estabilice el maximize y deslizamos la esfera al centro
    programar(() => {
      if (miSesion !== sesionIdRef.current) return;
      setErrorServidor(!disponible);
      setServidorVerificado(true);
      if (disponible) {
        programar(() => {
          if (miSesion !== sesionIdRef.current) return;
          setIframeListo(true);
        }, 1200);
      }
      if (tieneOrigenPxRef.current) {
        setCentroDestino({
          x: `${window.innerWidth / 2}px`,
          y: `${window.innerHeight / 2}px`,
        });
      } else {
        setCentroDestino({ x: '50%', y: '50%' });
      }
      actualizarFase('centrando');

      // 4. Al terminar el rodamiento al centro (550ms), disparamos el zoom de inmersión continuo (850ms)
      programar(() => {
        if (miSesion !== sesionIdRef.current) return;
        actualizarFase('sumergiendo');

        // 5. Al terminar la inmersión (850ms), pasamos a interacción plena con el grafo
        programar(() => {
          if (miSesion !== sesionIdRef.current) return;
          actualizarFase('abierto');
        }, 850);
      }, 550);
    }, 110);
  }, [actualizarFase, limpiarTimers, programar, verificarServidorGrafo]);

  const reintentarServidor = useCallback(async () => {
    const miSesion = sesionIdRef.current;
    setErrorServidor(false);
    setIframeListo(false);
    setServidorVerificado(false);
    setCacheBust(Date.now());

    const disponible = await verificarServidorGrafo();
    if (miSesion !== sesionIdRef.current) return;

    setErrorServidor(!disponible);
    setServidorVerificado(true);
    if (disponible) {
      programar(() => {
        if (miSesion !== sesionIdRef.current) return;
        setIframeListo(true);
      }, 1200);
    }
  }, [programar, verificarServidorGrafo]);

  const iniciarSalida = useCallback(() => {
    if (faseRef.current === 'saliendo' || faseRef.current === 'cerrado') return;
    const miSesion = ++sesionIdRef.current;
    limpiarTimers();

    if (omitirRestaurarRef.current) {
      actualizarFase('cerrado');
      setIframeListo(false);
      setServidorVerificado(false);
      onCerrarRef.current?.();
      return;
    }

    actualizarFase('saliendo');

    programar(async () => {
      if (miSesion !== sesionIdRef.current) return;
      if (!omitirRestaurarRef.current) {
        try {
          await invoke('cerrar_vista_memoria');
        } catch (err) {
          console.warn('No se pudo restaurar ventana vía Tauri:', err);
        }
      }
      if (miSesion !== sesionIdRef.current) return;
      actualizarFase('cerrado');
      setIframeListo(false);
      setServidorVerificado(false);
      onCerrarRef.current?.();
    }, 650);
  }, [actualizarFase, limpiarTimers, programar]);

  // Sincronización con la prop `abierta` usando faseRef para evitar dobles disparos
  useEffect(() => {
    if (abierta && faseRef.current === 'cerrado') {
      iniciarInmersion();
    } else if (!abierta && faseRef.current !== 'cerrado' && faseRef.current !== 'saliendo') {
      iniciarSalida();
    }
  }, [abierta, iniciarInmersion, iniciarSalida]);

  // Limpieza garantizada al desmontar
  useEffect(() => {
    return () => {
      sesionIdRef.current += 1;
      limpiarTimers();
    };
  }, [limpiarTimers]);

  // Atajo Escape para salir del núcleo
  useEffect(() => {
    if (fase !== 'abierto') return;
    const onKeyDown = (e) => {
      if (e.key === 'Escape') iniciarSalida();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [fase, iniciarSalida]);

  if (fase === 'cerrado') return null;

  const estaDentro = fase === 'sumergiendo' || fase === 'abierto';

  return (
    <div className="vista-memoria-overlay">
      {/* CAPA FONDO: Grafo Relate / Neo4j en localhost:8090 */}
      <motion.div
        className="vista-memoria-grafo-capa"
        initial={{ opacity: 0 }}
        animate={{ opacity: estaDentro ? 1 : 0 }}
        transition={{ duration: 0.75, ease: [0.22, 1, 0.36, 1] }}
      >
        {servidorVerificado && !errorServidor && (
          <iframe
            key={cacheBust}
            src={`${GRAPH_URL}/?v=${cacheBust}`}
            title="L-IA Context Graph"
            className={`vista-memoria-iframe ${iframeListo ? 'cargado' : ''}`}
            onLoad={() => setIframeListo(true)}
            onError={() => setIframeListo(true)}
          />
        )}

        {errorServidor && (
          <div className="vista-memoria-fallback">
            <p>Núcleo de memoria desconectado en <code>{GRAPH_URL}</code></p>
            <span>Levanta el servidor de lia-context-graph (puerto 8090) e intenta de nuevo.</span>
            <button type="button" className="btn-reintentar-memoria" onClick={reintentarServidor}>
              Reintentar conexión
            </button>
          </div>
        )}
      </motion.div>

      {/* Botón fijo fuera de la capa escalada para respetar el viewport */}
      {fase === 'abierto' && (
        <button type="button" className="btn-salir-memoria" onClick={iniciarSalida}>
          ← Volver al HUD (ESC)
        </button>
      )}

      {/* CAPA FRENTE: Telón + Esfera SVG vectorial haciendo el efecto de inmersión */}
      <AnimatePresence>
        {fase !== 'abierto' && (
          <motion.div
            key="vista-memoria-telon"
            className="vista-memoria-telon"
            initial={{ opacity: fase === 'saliendo' ? 0 : 1 }}
            animate={{ opacity: fase === 'sumergiendo' ? 0 : 1 }}
            exit={{ opacity: 0 }}
            transition={{
              duration: fase === 'saliendo' ? 0.55 : 0.65,
              delay: fase === 'sumergiendo' ? 0.2 : 0,
            }}
          >
            <motion.svg
              viewBox="0 0 240 240"
              className="nucleo-svg-fantasma"
              style={{ transformOrigin: 'center center' }}
              initial={
                fase === 'saliendo'
                  ? { left: '50%', top: '50%', x: '-50%', y: '-50%', scale: 22, rotate: 0, opacity: 0 }
                  : { left: origenInicial.x, top: origenInicial.y, x: '-50%', y: '-50%', scale: 1, rotate: 0, opacity: 1 }
              }
              animate={
                fase === 'preparando'
                  ? { left: origenInicial.x, top: origenInicial.y, x: '-50%', y: '-50%', scale: 1, rotate: 0, opacity: 1 }
                  : fase === 'centrando'
                    ? { left: centroDestino.x, top: centroDestino.y, x: '-50%', y: '-50%', scale: [1, 1.08, 0.96, 1], rotate: 540, opacity: 1 }
                    : fase === 'sumergiendo'
                      ? { left: centroDestino.x, top: centroDestino.y, x: '-50%', y: '-50%', scale: 22, rotate: 720, opacity: 0 }
                      : { left: '50%', top: '50%', x: '-50%', y: '-50%', scale: 1, rotate: 0, opacity: 1 }
              }
              transition={
                fase === 'centrando'
                  ? { duration: 0.55, ease: [0.25, 0.1, 0.25, 1] }
                  : fase === 'sumergiendo'
                    ? { duration: 0.85, ease: [0.55, 0, 0.2, 1] }
                    : fase === 'saliendo'
                      ? { duration: 0.6, ease: [0.76, 0, 0.24, 1] }
                      : { duration: 0 }
              }
            >
              <defs>
                <radialGradient id="coreGlow" cx="50%" cy="45%" r="50%">
                  <stop offset="0%" stopColor="#ffffff" />
                  <stop offset="65%" stopColor="#a5f3fc" />
                  <stop offset="100%" stopColor="#38bdf8" />
                </radialGradient>
              </defs>

              {/* Anillos concéntricos del HUD */}
              <circle cx="120" cy="120" r="108" fill="none" stroke="#38bdf8" strokeOpacity="0.65" strokeWidth="2.5" strokeDasharray="10 7" />
              <circle cx="120" cy="120" r="84" fill="none" stroke="#38bdf8" strokeOpacity="0.45" strokeWidth="2" />
              <circle cx="120" cy="120" r="62" fill="none" stroke="#7dd3fc" strokeOpacity="0.6" strokeWidth="1.5" />

              {/* Esfera central */}
              <circle cx="120" cy="120" r="46" fill="url(#coreGlow)" stroke="#7dd3fc" strokeWidth="2" />

              {/* Carita holográfica visible únicamente en la animación de salida */}
              {fase === 'saliendo' && (
                <>
                  <rect x="101" y="108" width="10" height="16" rx="5" fill="#021017" />
                  <rect x="129" y="108" width="10" height="16" rx="5" fill="#021017" />
                  <path d="M 108 133 Q 120 141 132 133" fill="none" stroke="#021017" strokeWidth="2.5" strokeLinecap="round" />
                </>
              )}
            </motion.svg>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}