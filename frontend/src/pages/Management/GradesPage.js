import React, { useState, useEffect, useRef, useCallback, useMemo } from 'react';
import axios from 'axios';
import { Link } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import Icono from '../../components/Layout/iconos';
import EscanearNotas from './EscanearNotas';
import { leerNota, mostrarNota, promedio, nivel, tendencia, leerPegado } from './notasGrilla';
import './GradesPage.css';

const COLUMNAS_MIN = 4;
const MAX_COLUMNAS = 30;
const RECORDAR = 'notas.seleccion';

const clave = (sid, col) => `${sid}:${col}`;

export default function GradesPage() {
  const { user } = useAuth();

  // ── Selección: curso → asignatura → período ──────────────────────
  const recordado = useMemo(() => {
    try { return JSON.parse(localStorage.getItem(RECORDAR)) || {}; } catch { return {}; }
  }, []);
  const [cursos, setCursos] = useState([]);
  const [periodos, setPeriodos] = useState([]);
  const [cursoId, setCursoId] = useState('');
  const [curso, setCurso] = useState(null);
  const [csId, setCsId] = useState('');
  const [periodoId, setPeriodoId] = useState('');

  // ── Grilla ───────────────────────────────────────────────────────
  const [alumnos, setAlumnos] = useState([]);
  const [guardado, setGuardado] = useState({});   // clave → {id, valor, publicada}
  const [texto, setTexto] = useState({});         // clave → lo que se ve en la celda
  const [columnas, setColumnas] = useState(COLUMNAS_MIN);
  const [cargando, setCargando] = useState(false);
  const [estado, setEstado] = useState('listo');  // listo | pendiente | guardando | error
  const [haciaAbajo, setHaciaAbajo] = useState(true);
  const [escanear, setEscanear] = useState(false);
  const [publicando, setPublicando] = useState(false);
  const [aviso, setAviso] = useState(null);

  const celdas = useRef({});
  const pendientes = useRef(new Set());
  const temporizador = useRef(null);
  const guardando = useRef(false);
  const textoRef = useRef(texto);
  textoRef.current = texto;

  const avisar = (msg, tipo = 'success') => {
    setAviso({ msg, tipo });
    setTimeout(() => setAviso(null), 3500);
  };

  useEffect(() => {
    Promise.all([axios.get('/api/courses/'), axios.get('/api/periods/')]).then(([c, p]) => {
      setCursos(c.data);
      setPeriodos(p.data);
      const id = c.data.find(x => String(x.id) === String(recordado.curso))?.id || (c.data.length === 1 ? c.data[0].id : '');
      if (id) setCursoId(String(id));
    });
  }, [recordado]);

  useEffect(() => {
    if (!cursoId) { setCurso(null); return; }
    setCurso(null);
    axios.get(`/api/courses/${cursoId}`).then(({ data }) => setCurso(data));
  }, [cursoId]);

  // Asignaturas: el profesor ve las que dicta (todas si es profesor jefe)
  const asignaturas = useMemo(() => {
    const todas = curso?.subjects || [];
    if (user?.role !== 'profesor' || curso?.head_teacher_id === user.id) return todas;
    const mias = todas.filter(s => s.teacher_id === user.id);
    return mias.length ? mias : todas;
  }, [curso, user]);

  // Períodos del año del curso
  const periodosCurso = useMemo(() => {
    if (!curso) return [];
    const delAnio = periodos.filter(p => !curso.year || p.year === curso.year);
    return delAnio.length ? delAnio : periodos;
  }, [curso, periodos]);

  useEffect(() => {
    if (!curso) return;
    const s = asignaturas.find(x => String(x.id) === String(recordado.asignatura)) || asignaturas[0];
    setCsId(s ? String(s.id) : '');
    const hoy = new Date().toISOString().slice(0, 10);
    const p = periodosCurso.find(x => String(x.id) === String(recordado.periodo))
      || periodosCurso.find(x => x.start_date && x.end_date && x.start_date <= hoy && hoy <= x.end_date)
      || periodosCurso.find(x => x.is_active) || periodosCurso[0];
    setPeriodoId(p ? String(p.id) : '');
  }, [curso, asignaturas, periodosCurso, recordado]);

  useEffect(() => {
    if (cursoId && csId && periodoId) {
      localStorage.setItem(RECORDAR, JSON.stringify({ curso: cursoId, asignatura: csId, periodo: periodoId }));
    }
  }, [cursoId, csId, periodoId]);

  // ── Cargar la grilla del servidor ────────────────────────────────
  const aplicarGrilla = useCallback((g, soloClaves = null) => {
    const nuevo = {};
    g.alumnos.forEach(a => Object.entries(a.notas).forEach(([col, n]) => { nuevo[clave(a.id, col)] = n; }));
    setAlumnos(g.alumnos);
    setGuardado(nuevo);
    setColumnas(c => Math.max(soloClaves ? c : COLUMNAS_MIN, g.columnas + 1, COLUMNAS_MIN));
    setTexto(prev => {
      if (!soloClaves) {
        const t = {};
        Object.entries(nuevo).forEach(([k, n]) => { t[k] = mostrarNota(n.valor); });
        return t;
      }
      // Tras guardar: solo se normalizan las celdas que se enviaron y nadie volvió a tocar
      const t = { ...prev };
      soloClaves.forEach(k => {
        if (pendientes.current.has(k)) return;
        t[k] = nuevo[k] ? mostrarNota(nuevo[k].valor) : '';
      });
      return t;
    });
  }, []);

  const cargar = useCallback(async () => {
    if (!csId || !periodoId) return;
    setCargando(true);
    pendientes.current.clear();
    try {
      const { data } = await axios.get(`/api/grades/grilla?course_subject_id=${csId}&period_id=${periodoId}`);
      aplicarGrilla(data);
      setEstado('listo');
    } finally {
      setCargando(false);
    }
  }, [csId, periodoId, aplicarGrilla]);

  useEffect(() => { cargar(); }, [cargar]);

  // ── Guardado automático ──────────────────────────────────────────
  const guardar = useCallback(async () => {
    if (guardando.current) { programar(); return; }
    const claves = [...pendientes.current].filter(k => !Number.isNaN(leerNota(textoRef.current[k])));
    if (!claves.length) { setEstado(pendientes.current.size ? 'error' : 'listo'); return; }
    claves.forEach(k => pendientes.current.delete(k));
    guardando.current = true;
    setEstado('guardando');
    try {
      const body = {
        course_subject_id: Number(csId), period_id: Number(periodoId),
        celdas: claves.map(k => {
          const [sid, col] = k.split(':');
          return { student_id: Number(sid), columna: Number(col), valor: leerNota(textoRef.current[k]) };
        }),
      };
      const { data } = await axios.put('/api/grades/grilla', body);
      aplicarGrilla(data, claves);
      setEstado(pendientes.current.size ? 'pendiente' : 'listo');
    } catch (e) {
      claves.forEach(k => pendientes.current.add(k));
      setEstado('error');
      avisar(e.response?.data?.error || 'No se pudieron guardar las notas. Revisa tu conexión.', 'error');
    } finally {
      guardando.current = false;
    }
  }, [csId, periodoId, aplicarGrilla]);

  const programar = useCallback(() => {
    clearTimeout(temporizador.current);
    temporizador.current = setTimeout(() => guardar(), 700);
  }, [guardar]);

  useEffect(() => () => clearTimeout(temporizador.current), []);
  useEffect(() => {
    const salir = (e) => { if (pendientes.current.size) { e.preventDefault(); e.returnValue = ''; } };
    window.addEventListener('beforeunload', salir);
    return () => window.removeEventListener('beforeunload', salir);
  }, []);

  // Al salir de una celda: se normaliza («55» → 5.5) y se encola si cambió
  const confirmar = useCallback((sid, col) => {
    const k = clave(sid, col);
    const v = leerNota(textoRef.current[k]);
    if (Number.isNaN(v)) { setEstado('error'); return; }
    const t = mostrarNota(v);
    if (t !== textoRef.current[k]) setTexto(prev => ({ ...prev, [k]: t }));
    const antes = guardado[k]?.valor ?? null;
    if (v !== antes) {
      pendientes.current.add(k);
      setEstado('pendiente');
      programar();
    } else {
      pendientes.current.delete(k);
    }
  }, [guardado, programar]);

  const escribir = (sid, col, valor) => {
    setTexto(prev => ({ ...prev, [clave(sid, col)]: valor }));
  };

  // ── Navegación tipo planilla ─────────────────────────────────────
  const enfocar = (fila, col) => {
    const el = celdas.current[`${fila}:${col}`];
    if (el) { el.focus(); el.select(); }
  };

  const alTeclear = (e, fila, col) => {
    const ultimaFila = alumnos.length - 1;
    const el = e.target;
    const todoSeleccionado = el.selectionStart === 0 && el.selectionEnd === el.value.length;
    const mover = (f, c) => { e.preventDefault(); enfocar(f, c); };

    switch (e.key) {
      case 'Enter': {
        if (haciaAbajo) {
          if (e.shiftKey) return fila > 0 && mover(fila - 1, col);
          if (fila < ultimaFila) return mover(fila + 1, col);
          if (col < columnas) return mover(0, col + 1);
          if (col < MAX_COLUMNAS) { setColumnas(col + 1); setTimeout(() => enfocar(0, col + 1)); }
          return e.preventDefault();
        }
        if (e.shiftKey) return col > 1 && mover(fila, col - 1);
        if (col < columnas) return mover(fila, col + 1);
        return fila < ultimaFila && mover(fila + 1, 1);
      }
      case 'Tab':
        if (e.shiftKey) return col > 1 ? mover(fila, col - 1) : fila > 0 && mover(fila - 1, columnas);
        return col < columnas ? mover(fila, col + 1) : fila < ultimaFila && mover(fila + 1, 1);
      case 'ArrowDown': return fila < ultimaFila && mover(fila + 1, col);
      case 'ArrowUp': return fila > 0 && mover(fila - 1, col);
      case 'ArrowRight':
        if (todoSeleccionado || el.selectionStart === el.value.length) return col < columnas && mover(fila, col + 1);
        return undefined;
      case 'ArrowLeft':
        if (todoSeleccionado || el.selectionStart === 0) return col > 1 && mover(fila, col - 1);
        return undefined;
      case 'Escape': {
        const k = clave(alumnos[fila].id, col);
        const original = mostrarNota(guardado[k]?.valor ?? null);
        textoRef.current = { ...textoRef.current, [k]: original };   // el blur de abajo ya lo ve
        setTexto(prev => ({ ...prev, [k]: original }));
        pendientes.current.delete(k);
        return el.blur();
      }
      default: return undefined;
    }
  };

  // Pegar un bloque copiado de Excel / Google Sheets
  const alPegar = (e, fila, col) => {
    const matriz = leerPegado(e.clipboardData.getData('text'));
    if (matriz.length <= 1 && (matriz[0]?.length || 0) <= 1) return;   // una sola celda: pegado normal
    e.preventDefault();
    const cambios = {};
    let maxCol = columnas;
    matriz.forEach((filaPegada, i) => {
      const a = alumnos[fila + i];
      if (!a) return;
      filaPegada.forEach((valor, j) => {
        const c = col + j;
        if (c > MAX_COLUMNAS) return;
        const v = leerNota(valor);
        const k = clave(a.id, c);
        cambios[k] = Number.isNaN(v) ? valor.trim() : mostrarNota(v);
        if (!Number.isNaN(v) && v !== (guardado[k]?.valor ?? null)) pendientes.current.add(k);
        maxCol = Math.max(maxCol, c);
      });
    });
    setTexto(prev => ({ ...prev, ...cambios }));
    setColumnas(maxCol);
    textoRef.current = { ...textoRef.current, ...cambios };
    setEstado('pendiente');
    programar();
  };

  const agregarColumna = () => {
    if (columnas >= MAX_COLUMNAS) return;
    const nueva = Math.min(MAX_COLUMNAS, ultimaUsada + 1);
    if (nueva > columnas) setColumnas(nueva);
    setTimeout(() => enfocar(0, nueva));
  };

  const borrarColumna = (col) => {
    const conNota = alumnos.filter(a => (texto[clave(a.id, col)] || '') !== '');
    if (!conNota.length) return;
    if (!window.confirm(`¿Borrar las ${conNota.length} notas de N${col}?`)) return;
    const cambios = {};
    conNota.forEach(a => {
      const k = clave(a.id, col);
      cambios[k] = '';
      if (guardado[k]) pendientes.current.add(k); else pendientes.current.delete(k);
    });
    textoRef.current = { ...textoRef.current, ...cambios };
    setTexto(prev => ({ ...prev, ...cambios }));
    setEstado('pendiente');
    programar();
  };

  // ── Escaneo: la propuesta revisada entra como celdas a guardar ───
  const aplicarEscaneo = async (celdasNuevas) => {
    const cambios = {};
    celdasNuevas.forEach(({ student_id, columna, valor }) => {
      const k = clave(student_id, columna);
      cambios[k] = mostrarNota(valor);
      pendientes.current.add(k);
    });
    textoRef.current = { ...textoRef.current, ...cambios };
    setTexto(prev => ({ ...prev, ...cambios }));
    setColumnas(c => Math.max(c, ...celdasNuevas.map(x => x.columna)));
    setEscanear(false);
    await guardar();
    avisar(`${celdasNuevas.length} notas pasadas desde la foto`);
  };

  // ── Publicación ──────────────────────────────────────────────────
  const notasGuardadas = Object.values(guardado);
  const sinPublicar = notasGuardadas.filter(n => !n.publicada).length;
  const publicadas = notasGuardadas.length - sinPublicar;

  const publicar = async (si) => {
    setPublicando(true);
    try {
      const { data } = await axios.post(`/api/grades/${si ? 'publish' : 'unpublish'}`,
        { course_subject_id: Number(csId), period_id: Number(periodoId) });
      const n = si ? data.published : data.unpublished;
      avisar(si ? `${n} notas publicadas: ya las ven apoderados y alumnos`
        : `${n} notas retiradas de la vista de apoderados`);
      await cargar();
    } catch (e) {
      avisar(e.response?.data?.error || 'No se pudo cambiar la publicación', 'error');
    } finally {
      setPublicando(false);
    }
  };

  // ── Derivados para pintar ────────────────────────────────────────
  const valores = useMemo(() => {
    const v = {};
    alumnos.forEach(a => {
      const fila = {};
      for (let c = 1; c <= columnas; c++) fila[c] = leerNota(texto[clave(a.id, c)]);
      v[a.id] = fila;
    });
    return v;
  }, [alumnos, texto, columnas]);

  const ultimaUsada = useMemo(() => {
    let m = 0;
    alumnos.forEach(a => {
      for (let c = 1; c <= columnas; c++) {
        const v = valores[a.id]?.[c];
        if (v !== null && v !== undefined && !Number.isNaN(v)) m = Math.max(m, c);
      }
    });
    return m;
  }, [alumnos, valores, columnas]);

  const promedios = useMemo(() => {
    const p = {};
    alumnos.forEach(a => { p[a.id] = promedio(Object.values(valores[a.id] || {})); });
    return p;
  }, [alumnos, valores]);

  const distribucion = useMemo(() => {
    const d = { adecuado: 0, elemental: 0, insuficiente: 0 };
    Object.values(promedios).forEach(p => { const n = nivel(p); if (n) d[n] += 1; });
    return d;
  }, [promedios]);
  const conPromedio = distribucion.adecuado + distribucion.elemental + distribucion.insuficiente;

  const hayInvalidas = alumnos.some(a => Object.values(valores[a.id] || {}).some(v => Number.isNaN(v)));
  const cs = asignaturas.find(s => String(s.id) === csId);
  const periodo = periodosCurso.find(p => String(p.id) === periodoId);
  const listo = curso && csId && periodoId;

  // ── Render ───────────────────────────────────────────────────────
  return (
    <div className="nt">
      <div className="nt-cab">
        <div>
          <h1 className="page-title">Notas</h1>
          <p className="page-subtitle">
            {listo ? `${curso.name} · ${cs?.subject?.name || ''} · ${periodo?.name || ''}` : 'Elige curso, asignatura y período'}
          </p>
        </div>
        {listo && (
          <div className="nt-acciones">
            <button className="ui-btn" onClick={() => setEscanear(true)}>
              <Icono nombre="escanear" tam={16} /> Escanear foto del libro
            </button>
            <button className="ui-btn ui-btn-pri" onClick={agregarColumna} disabled={columnas >= MAX_COLUMNAS && ultimaUsada >= MAX_COLUMNAS}>
              <Icono nombre="mas" tam={16} /> Agregar evaluación
            </button>
          </div>
        )}
      </div>

      <div className="nt-selectores">
        <label>
          <span>Curso</span>
          <select value={cursoId} onChange={e => setCursoId(e.target.value)}>
            <option value="">Seleccionar…</option>
            {cursos.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </label>
        <label>
          <span>Asignatura</span>
          <select value={csId} onChange={e => setCsId(e.target.value)} disabled={!curso}>
            {!curso && <option value="">—</option>}
            {asignaturas.map(s => <option key={s.id} value={s.id}>{s.subject?.name}</option>)}
          </select>
        </label>
        <label>
          <span>Período</span>
          <select value={periodoId} onChange={e => setPeriodoId(e.target.value)} disabled={!curso}>
            {!curso && <option value="">—</option>}
            {periodosCurso.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        </label>
      </div>

      {!cursoId ? (
        <div className="card nt-vacio">
          <h3>Selecciona un curso para comenzar</h3>
          <p>Luego eliges la asignatura y el semestre, y escribes las notas como en una planilla.</p>
        </div>
      ) : !listo || cargando ? (
        <div className="loading-container"><div className="spinner" /></div>
      ) : !asignaturas.length ? (
        <div className="card nt-vacio">
          <h3>Este curso no tiene asignaturas</h3>
          <p>Agrégalas desde la ficha del curso.</p>
        </div>
      ) : (
        <div className="nt-cuerpo">
          <div className="nt-hoja">
            <div className="nt-barra">
              <div className="nt-tab" role="group" aria-label="Al presionar Enter">
                <span>Enter avanza</span>
                <button className={haciaAbajo ? 'activo' : ''} onClick={() => setHaciaAbajo(true)} title="Hacia abajo (una evaluación para todo el curso)">↓</button>
                <button className={!haciaAbajo ? 'activo' : ''} onClick={() => setHaciaAbajo(false)} title="Hacia la derecha (todas las notas de un alumno)">→</button>
              </div>
              <EstadoGuardado estado={estado} hayInvalidas={hayInvalidas} onReintentar={guardar} />
              <div className="nt-publicacion">
                {sinPublicar > 0 && (
                  <button className="ui-btn ui-btn-amb ui-btn-sm" disabled={publicando || estado !== 'listo'} onClick={() => publicar(true)}
                    title="Las notas sin publicar solo las ve el equipo docente">
                    Publicar {sinPublicar} {sinPublicar === 1 ? 'nota' : 'notas'}
                  </button>
                )}
                {publicadas > 0 && sinPublicar === 0 && (
                  <span className="nt-publicadas">✓ Todas publicadas</span>
                )}
                {publicadas > 0 && (
                  <button className="ui-btn ui-btn-sm" disabled={publicando} onClick={() => publicar(false)}>Despublicar</button>
                )}
              </div>
            </div>

            <div className="nt-scroll">
              <table className="nt-tabla">
                <thead>
                  <tr>
                    <th className="nt-num">#</th>
                    <th className="nt-nombre">Nombre</th>
                    {Array.from({ length: columnas }, (_, i) => i + 1).map(col => (
                      <th key={col} className={`nt-col ${col > ultimaUsada ? 'libre' : ''}`}>
                        N{col}
                        {col <= ultimaUsada && (
                          <button className="nt-borrar-col" onClick={() => borrarColumna(col)} title={`Borrar N${col}`}>×</button>
                        )}
                      </th>
                    ))}
                    <th className="nt-mas-col">
                      <button onClick={agregarColumna} title="Agregar evaluación" disabled={columnas >= MAX_COLUMNAS}>+</button>
                    </th>
                    <th className="nt-prom">Promedio</th>
                  </tr>
                </thead>
                <tbody>
                  {alumnos.map((a, fila) => {
                    const p = promedios[a.id];
                    return (
                      <tr key={a.id}>
                        <td className="nt-num">{fila + 1}</td>
                        <td className="nt-nombre">
                          <Link to={`/students/${a.id}`} title={`${a.apellido}, ${a.nombre}`}>
                            {a.apellido}, <span>{a.nombre}</span>
                          </Link>
                        </td>
                        {Array.from({ length: columnas }, (_, i) => i + 1).map(col => {
                          const k = clave(a.id, col);
                          const v = valores[a.id]?.[col];
                          const t = tendencia(valores[a.id] || {}, col);
                          const g = guardado[k];
                          return (
                            <td key={col} className={`nt-celda ${Number.isNaN(v) ? 'invalida' : ''} ${typeof v === 'number' && v < 4 ? 'roja' : ''} ${typeof v === 'string' ? 'concepto' : ''}`}>
                              <input
                                ref={el => { celdas.current[`${fila}:${col}`] = el; }}
                                value={texto[k] ?? ''}
                                inputMode="decimal"
                                autoComplete="off"
                                aria-label={`${a.apellido} ${a.nombre}, N${col}`}
                                onChange={e => escribir(a.id, col, e.target.value)}
                                onFocus={e => e.target.select()}
                                onBlur={() => confirmar(a.id, col)}
                                onKeyDown={e => alTeclear(e, fila, col)}
                                onPaste={e => alPegar(e, fila, col)}
                              />
                              {t && <span className={`nt-tend ${t}`} aria-hidden="true">{t === 'sube' ? '▲' : t === 'baja' ? '▼' : '='}</span>}
                              {g && !g.publicada && <span className="nt-sin-publicar" title="Guardada, aún no la ven los apoderados" />}
                            </td>
                          );
                        })}
                        <td className="nt-mas-col" />
                        <td className="nt-prom">
                          {p !== null && <span className={`nt-chip ${nivel(p)}`}>{mostrarNota(p)}</span>}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
                <tfoot>
                  <tr>
                    <td />
                    <td className="nt-nombre">Promedio del curso</td>
                    {Array.from({ length: columnas }, (_, i) => i + 1).map(col => {
                      const p = promedio(alumnos.map(a => valores[a.id]?.[col]));
                      return <td key={col} className="nt-col-prom">{p !== null ? mostrarNota(p) : ''}</td>;
                    })}
                    <td />
                    <td className="nt-prom">
                      {(() => {
                        const p = promedio(Object.values(promedios));
                        return p !== null ? <span className={`nt-chip ${nivel(p)}`}>{mostrarNota(p)}</span> : null;
                      })()}
                    </td>
                  </tr>
                </tfoot>
              </table>
            </div>
            <p className="nt-ayuda">
              Escribe <b>55</b> para 5,5 · también conceptos <b>MB B S I</b> y formativas <b>OL OD ONL NO</b> (no promedian) · <b>Enter</b> o flechas para moverte · <b>Esc</b> deshace la celda · puedes pegar un bloque copiado de Excel.
              Se guarda solo.
            </p>
          </div>

          <aside className="nt-lado">
            <div className="nt-tarjeta">
              {[
                ['adecuado', 'Adecuado', '5,5 a 7,0'],
                ['elemental', 'Elemental', '4,0 a 5,4'],
                ['insuficiente', 'Insuficiente', '1,0 a 3,9'],
              ].map(([k, nombre, rango]) => {
                const n = distribucion[k];
                const pct = conPromedio ? Math.round((n / conPromedio) * 1000) / 10 : 0;
                return (
                  <div key={k} className={`nt-nivel ${k}`}>
                    <div className="nt-nivel-cab"><b>{nombre}</b> <span>({rango})</span></div>
                    <div className="nt-barra-nivel"><i style={{ width: `${pct}%` }} /></div>
                    <small>{n} {n === 1 ? 'alumno' : 'alumnos'} ({pct}%)</small>
                  </div>
                );
              })}
            </div>
            <div className="nt-tarjeta nt-simbologia">
              <b>Simbología</b>
              <div><span className="nt-tend sube">▲</span> Nota al alza</div>
              <div><span className="nt-tend baja">▼</span> Nota a la baja</div>
              <div><span className="nt-tend igual">=</span> Nota se mantiene</div>
              <div><span className="nt-sin-publicar estatico" /> Guardada, sin publicar</div>
            </div>
          </aside>
        </div>
      )}

      {escanear && (
        <EscanearNotas
          csId={csId}
          alumnos={alumnos}
          valores={valores}
          ultimaUsada={ultimaUsada}
          onCerrar={() => setEscanear(false)}
          onAplicar={aplicarEscaneo}
        />
      )}

      {aviso && (
        <div className="toast-container">
          <div className={`toast toast-${aviso.tipo}`}>{aviso.msg}</div>
        </div>
      )}
    </div>
  );
}

function EstadoGuardado({ estado, hayInvalidas, onReintentar }) {
  if (hayInvalidas) return <span className="nt-estado error">Hay celdas que no son nota de 1,0 a 7,0 ni concepto (MB, B, S, I, OL, OD, ONL, NO), en rojo: no se guardan</span>;
  if (estado === 'guardando') return <span className="nt-estado">Guardando…</span>;
  if (estado === 'pendiente') return <span className="nt-estado">Cambios por guardar…</span>;
  if (estado === 'error') return (
    <span className="nt-estado error">
      No se guardó. <button onClick={onReintentar}>Reintentar</button>
    </span>
  );
  return <span className="nt-estado ok">✓ Guardado</span>;
}
