import React, { useEffect, useState } from 'react';
import axios from 'axios';
import { useAuth } from '../../context/AuthContext';
import { MESES, fmtPesos, aNumero, bajarInformePagos } from './cobros';

const AYUDA = {
  matricula: 'Pago único al matricular',
  cpa: 'Cuota anual, pago único',
  colegiatura: 'Se cobra cada mes',
  cpa_mensual: 'Se cobra cada mes',
};

const celda = { padding: '10px 8px', borderTop: '1px solid #F3F0EC', verticalAlign: 'middle' };
const inp = { padding: '7px 10px', border: '1.5px solid #ECE8E3', borderRadius: 8, fontSize: 14, fontFamily: 'inherit' };

/** Tarjeta de Parámetros: valores de matrícula, centro de padres y mensualidades del año. */
export default function CobrosConfig({ onToast }) {
  const { anio } = useAuth();
  const year = anio || new Date().getFullYear();
  const [conceptos, setConceptos] = useState(null);
  const [guardando, setGuardando] = useState(false);
  const [cambios, setCambios] = useState(false);

  useEffect(() => {
    setConceptos(null);
    axios.get(`/api/cobros/config?year=${year}`)
      .then(r => { setConceptos(r.data.conceptos); setCambios(false); })
      .catch(() => setConceptos([]));
  }, [year]);

  const set = (clave, campo, valor) => {
    setConceptos(cs => cs.map(c => (c.concepto === clave ? { ...c, [campo]: valor } : c)));
    setCambios(true);
  };

  const guardar = async () => {
    setGuardando(true);
    try {
      const r = await axios.put(`/api/cobros/config?year=${year}`, {
        conceptos: conceptos.map(c => ({ ...c, monto: aNumero(c.monto) })),
      });
      setConceptos(r.data.conceptos);
      setCambios(false);
      onToast?.(`✅ Valores de ${year} guardados`);
    } catch (e) {
      onToast?.(e.response?.data?.error || 'No se pudieron guardar los valores', 'error');
    } finally { setGuardando(false); }
  };

  const informe = async () => {
    try { await bajarInformePagos(year); } catch (e) { onToast?.(e.message, 'error'); }
  };

  return (
    <div className="card" style={{ marginTop: 20 }}>
      <div style={{ display: 'flex', alignItems: 'flex-start', gap: 12, flexWrap: 'wrap', marginBottom: 14 }}>
        <div style={{ flex: 1, minWidth: 240 }}>
          <h3 style={{ fontSize: 16, fontWeight: 700, margin: 0, color: '#2B1B14' }}>💳 Cobros {year}</h3>
          <p style={{ fontSize: 13, color: '#6B5446', margin: '4px 0 0' }}>
            Marca los cobros que usa el colegio. Los activos aparecen en la ficha de cada alumno
            (sección Pagos), donde se registra lo que paga cada familia.
          </p>
        </div>
        <button type="button" className="btn btn-secondary" onClick={informe}
          disabled={!conceptos?.some(c => c.activo)}>⬇️ Informe de pagos (Excel)</button>
      </div>

      {!conceptos ? <div className="spinner" /> : (
        <div style={{ overflowX: 'auto' }}>
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 14 }}>
            <thead>
              <tr style={{ fontSize: 11, textTransform: 'uppercase', color: '#6B5446', textAlign: 'left' }}>
                <th style={{ padding: '6px 8px', width: 70 }}>Activo</th>
                <th style={{ padding: '6px 8px' }}>Concepto</th>
                <th style={{ padding: '6px 8px' }}>Valor</th>
                <th style={{ padding: '6px 8px' }}>Cuotas</th>
                <th style={{ padding: '6px 8px' }}>Desde</th>
                <th style={{ padding: '6px 8px', textAlign: 'right' }}>Total anual</th>
              </tr>
            </thead>
            <tbody>
              {conceptos.map(c => {
                const monto = aNumero(c.monto);
                return (
                  <tr key={c.concepto} style={{ opacity: c.activo ? 1 : .6 }}>
                    <td style={celda}>
                      <input type="checkbox" checked={c.activo} aria-label={`Activar ${c.nombre}`}
                        style={{ width: 18, height: 18, cursor: 'pointer' }}
                        onChange={e => set(c.concepto, 'activo', e.target.checked)} />
                    </td>
                    <td style={celda}>
                      <b>{c.nombre}</b>
                      <div style={{ fontSize: 12, color: '#9C8A7E' }}>{AYUDA[c.concepto]}</div>
                    </td>
                    <td style={celda}>
                      <span style={{ color: '#9C8A7E', marginRight: 4 }}>$</span>
                      <input style={{ ...inp, width: 120 }} inputMode="numeric" aria-label={`Valor ${c.nombre}`}
                        value={monto ? monto.toLocaleString('es-CL') : ''} placeholder="0"
                        onChange={e => set(c.concepto, 'monto', aNumero(e.target.value))} />
                      {c.mensual && <span style={{ fontSize: 12, color: '#9C8A7E', marginLeft: 6 }}>por mes</span>}
                    </td>
                    <td style={celda}>
                      {c.mensual ? (
                        <input type="number" min={1} max={12} style={{ ...inp, width: 64 }}
                          aria-label={`Cuotas ${c.nombre}`} value={c.cuotas}
                          onChange={e => set(c.concepto, 'cuotas', Number(e.target.value))} />
                      ) : <span style={{ color: '#9C8A7E' }}>1</span>}
                    </td>
                    <td style={celda}>
                      {c.mensual ? (
                        <select style={inp} value={c.mes_inicio} aria-label={`Mes de inicio ${c.nombre}`}
                          onChange={e => set(c.concepto, 'mes_inicio', Number(e.target.value))}>
                          {MESES.map((m, i) => <option key={m} value={i + 1}>{m}</option>)}
                        </select>
                      ) : <span style={{ color: '#9C8A7E' }}>—</span>}
                    </td>
                    <td style={{ ...celda, textAlign: 'right', fontWeight: 700 }}>
                      {fmtPesos(c.mensual ? monto * (c.cuotas || 0) : monto)}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 14 }}>
        <button type="button" className="btn btn-primary" onClick={guardar}
          disabled={guardando || !cambios || !conceptos}>
          {guardando ? '⏳ Guardando...' : '💾 Guardar valores'}
        </button>
      </div>
    </div>
  );
}
