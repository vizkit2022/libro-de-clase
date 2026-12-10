import React, { useState, useMemo } from 'react';
import axios from 'axios';
import Modal from '../../components/UI/Modal';
import { leerNota, mostrarNota, fotoABase64 } from './notasGrilla';

/**
 * Foto de la hoja de notas del libro → la IA la lee → el profesor revisa y
 * corrige → las notas pasan a la grilla. Nada se guarda sin esa revisión.
 */
export default function EscanearNotas({ csId, alumnos, valores, ultimaUsada, onCerrar, onAplicar }) {
  const [foto, setFoto] = useState(null);       // {base64, vista}
  const [leyendo, setLeyendo] = useState(false);
  const [error, setError] = useState('');
  const [filas, setFilas] = useState(null);     // [{student_id, nombre_leido, notas: [string]}]
  const [dudosas, setDudosas] = useState([]);
  const [observaciones, setObservaciones] = useState('');
  const [desde, setDesde] = useState(Math.min(30, ultimaUsada + 1));
  const [aplicando, setAplicando] = useState(false);

  const elegir = async (archivo) => {
    if (!archivo) return;
    setError(''); setFilas(null);
    try {
      setFoto(await fotoABase64(archivo));
    } catch {
      setError('No se pudo abrir la imagen. Usa una foto JPG o PNG.');
    }
  };

  const leer = async () => {
    setLeyendo(true); setError('');
    try {
      const { data } = await axios.post('/api/grades/escanear',
        { course_subject_id: Number(csId), image: foto.base64, image_type: 'jpeg' });
      setFilas(data.filas.map(f => ({ ...f, notas: f.notas.map(n => mostrarNota(n)) })));
      setDudosas(data.dudosas || []);
      setObservaciones(data.observaciones || '');
      if (!data.filas.length) setError('No se encontraron notas en la foto.');
    } catch (e) {
      setError(e.response?.data?.error || 'No se pudo leer la foto. Reintenta.');
    } finally {
      setLeyendo(false);
    }
  };

  const ancho = useMemo(() => Math.max(0, ...(filas || []).map(f => f.notas.length)), [filas]);
  const esDudosa = (sid, i) => dudosas.some(d => d.student_id === sid && d.columna === i + 1);

  const cambiarNota = (fi, i, valor) => setFilas(prev => prev.map((f, j) => j !== fi ? f : {
    ...f, notas: Object.assign([...f.notas], { [i]: valor }),
  }));
  const cambiarAlumno = (fi, sid) => setFilas(prev => prev.map((f, j) => j !== fi ? f : { ...f, student_id: sid ? Number(sid) : null }));

  // Celdas que se van a escribir y cuántas pisan una nota existente
  const resumen = useMemo(() => {
    const celdas = []; let pisa = 0; let malas = 0; const repetidos = new Set(); const vistos = new Set();
    (filas || []).forEach(f => {
      if (!f.student_id) return;
      if (vistos.has(f.student_id)) repetidos.add(f.student_id);
      vistos.add(f.student_id);
      f.notas.forEach((t, i) => {
        const v = leerNota(t);
        if (v === null) return;
        if (Number.isNaN(v)) { malas += 1; return; }
        const columna = desde + i;
        if (typeof valores[f.student_id]?.[columna] === 'number') pisa += 1;
        celdas.push({ student_id: f.student_id, columna, valor: v });
      });
    });
    return { celdas, pisa, malas, repetidos };
  }, [filas, desde, valores]);

  const sinAsignar = (filas || []).filter(f => !f.student_id && f.notas.some(n => n)).length;
  const fueraDeRango = desde + ancho - 1 > 30;

  const aplicar = async () => {
    setAplicando(true);
    try { await onAplicar(resumen.celdas); } finally { setAplicando(false); }
  };

  return (
    <Modal
      titulo="Escanear notas desde el libro"
      subtitulo="Saca una foto derecha y con buena luz de la hoja de notas. La IA la lee y tú revisas antes de pasarla a la grilla."
      onClose={onCerrar}
      ocupado={leyendo || aplicando}
      ancho={filas ? 980 : 560}
      pie={!filas ? (
        <>
          <button className="ui-btn" onClick={onCerrar} disabled={leyendo}>Cancelar</button>
          <button className="ui-btn ui-btn-pri" onClick={leer} disabled={!foto || leyendo}>
            {leyendo ? 'Leyendo la hoja… (puede tardar 20 s)' : 'Leer notas con IA'}
          </button>
        </>
      ) : (
        <>
          <button className="ui-btn" onClick={() => { setFilas(null); }} disabled={aplicando}>Otra foto</button>
          <button className="ui-btn ui-btn-pri" onClick={aplicar}
            disabled={aplicando || !resumen.celdas.length || resumen.malas > 0 || resumen.repetidos.size > 0 || fueraDeRango}>
            {aplicando ? 'Guardando…' : `Pasar ${resumen.celdas.length} notas a la grilla`}
          </button>
        </>
      )}
    >
      {!filas ? (
        <div className="esc-subir">
          <label className="esc-zona">
            <input type="file" accept="image/*" capture="environment" onChange={e => elegir(e.target.files?.[0])} />
            {foto ? <img src={foto.vista} alt="Hoja de notas" /> : (
              <span><b>Toca para sacar o elegir una foto</b><br />JPG o PNG de la hoja de notas</span>
            )}
          </label>
          {foto && <p className="esc-nota">¿No se ve bien? Toca la imagen para elegir otra.</p>}
          {error && <div className="ui-aviso ui-aviso-peligro">{error}</div>}
        </div>
      ) : (
        <div className="esc-revisar">
          <div className="esc-opciones">
            <label>
              Colocar desde la columna
              <select value={desde} onChange={e => setDesde(Number(e.target.value))}>
                {Array.from({ length: 30 }, (_, i) => i + 1).map(n => <option key={n} value={n}>N{n}</option>)}
              </select>
            </label>
            {resumen.pisa > 0 && <span className="esc-alerta">Reemplaza {resumen.pisa} notas que ya estaban</span>}
            {sinAsignar > 0 && <span className="esc-alerta">{sinAsignar} filas sin alumno: elige quién es o se omiten</span>}
            {resumen.repetidos.size > 0 && <span className="esc-error">Hay un alumno asignado a dos filas</span>}
            {resumen.malas > 0 && <span className="esc-error">{resumen.malas} notas no van de 1,0 a 7,0</span>}
            {fueraDeRango && <span className="esc-error">No caben: máximo 30 notas</span>}
          </div>
          {observaciones && <p className="esc-nota">IA: {observaciones}</p>}
          {dudosas.length > 0 && <p className="esc-nota"><span className="esc-dudosa-ej" /> Las celdas en amarillo la IA no las leyó con seguridad: revísalas con la foto.</p>}
          <div className="esc-tabla-wrap">
            <table className="esc-tabla">
              <thead>
                <tr>
                  <th>Leído en la foto</th>
                  <th>Alumno</th>
                  {Array.from({ length: ancho }, (_, i) => <th key={i}>N{desde + i}</th>)}
                </tr>
              </thead>
              <tbody>
                {filas.map((f, fi) => (
                  <tr key={fi} className={!f.student_id ? 'sin-alumno' : ''}>
                    <td className="esc-leido">{f.nombre_leido || '—'}</td>
                    <td>
                      <select value={f.student_id || ''} onChange={e => cambiarAlumno(fi, e.target.value)}>
                        <option value="">— Omitir —</option>
                        {alumnos.map(a => <option key={a.id} value={a.id}>{a.apellido}, {a.nombre}</option>)}
                      </select>
                    </td>
                    {Array.from({ length: ancho }, (_, i) => {
                      const t = f.notas[i] ?? '';
                      const v = leerNota(t);
                      return (
                        <td key={i}>
                          <input value={t} inputMode="decimal"
                            className={`${Number.isNaN(v) ? 'mala' : ''} ${esDudosa(f.student_id, i) ? 'dudosa' : ''}`}
                            onChange={e => cambiarNota(fi, i, e.target.value)}
                            onBlur={e => { const n = leerNota(e.target.value); if (!Number.isNaN(n)) cambiarNota(fi, i, mostrarNota(n)); }} />
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {foto && (
            <details className="esc-foto">
              <summary>Ver la foto para comparar</summary>
              <img src={foto.vista} alt="Hoja de notas escaneada" />
            </details>
          )}
          {error && <div className="ui-aviso ui-aviso-peligro">{error}</div>}
        </div>
      )}
    </Modal>
  );
}
