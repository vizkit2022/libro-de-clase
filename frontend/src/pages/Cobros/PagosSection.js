import React, { useCallback, useEffect, useState } from 'react';
import axios from 'axios';
import { Link } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { ESTADO_PAGO, fmtPesos, aNumero } from './cobros';

const hoyISO = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
};
const fmtFecha = (iso) => (iso ? iso.split('-').reverse().join('-') : '');

const th = { padding: '7px 10px', fontSize: 11, textTransform: 'uppercase', color: '#6B5446', textAlign: 'left', fontWeight: 700 };
const td = { padding: '9px 10px', borderTop: '1px solid #F3F0EC', verticalAlign: 'top', fontSize: 13.5 };
const inp = { padding: '6px 9px', border: '1.5px solid #ECE8E3', borderRadius: 8, fontSize: 13.5, fontFamily: 'inherit' };

function Chip({ estado }) {
  const e = ESTADO_PAGO[estado] || ESTADO_PAGO.pendiente;
  return <span className="fchip" style={{ background: e.bg, color: e.col, whiteSpace: 'nowrap' }}>{e.et}</span>;
}

function FormPago({ cargo, medios, onCancel, onSave }) {
  const [monto, setMonto] = useState(cargo.saldo || cargo.monto);
  const [fecha, setFecha] = useState(hoyISO());
  const [medio, setMedio] = useState(medios[0] || '');
  const [nota, setNota] = useState('');
  const [enviando, setEnviando] = useState(false);
  const enviar = async () => {
    setEnviando(true);
    await onSave({ concepto: cargo.concepto, cuota: cargo.cuota, monto: aNumero(monto), fecha, medio, nota });
    setEnviando(false);
  };
  return (
    <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center', marginTop: 8,
      padding: 10, background: '#FFF8E6', border: '1px solid #FFE29A', borderRadius: 10 }}>
      <label style={{ fontSize: 12 }}>Monto $
        <input style={{ ...inp, width: 110, marginLeft: 4 }} inputMode="numeric" autoFocus
          value={aNumero(monto) ? aNumero(monto).toLocaleString('es-CL') : ''}
          onChange={e => setMonto(aNumero(e.target.value))} />
      </label>
      <input type="date" style={inp} value={fecha} onChange={e => setFecha(e.target.value)} aria-label="Fecha del pago" />
      <select style={inp} value={medio} onChange={e => setMedio(e.target.value)} aria-label="Medio de pago">
        {medios.map(m => <option key={m}>{m}</option>)}
      </select>
      <input style={{ ...inp, flex: 1, minWidth: 120 }} placeholder="Nota (N° boleta, etc.)" value={nota}
        maxLength={300} onChange={e => setNota(e.target.value)} />
      <button type="button" className="btn btn-secondary btn-sm" onClick={onCancel} disabled={enviando}>Cancelar</button>
      <button type="button" className="btn btn-primary btn-sm" onClick={enviar}
        disabled={enviando || !aNumero(monto) || !fecha}>{enviando ? 'Guardando…' : 'Guardar pago'}</button>
    </div>
  );
}

/** Sección "Pagos" de la ficha del alumno (solo admin y directivo). */
export default function PagosSection({ studentId, showToast }) {
  const { anio } = useAuth();
  const year = anio || new Date().getFullYear();
  const [data, setData] = useState(null);
  const [abierto, setAbierto] = useState(null); // `${concepto}-${cuota}`

  const cargar = useCallback(async () => {
    try {
      const r = await axios.get(`/api/cobros/alumnos/${studentId}?year=${year}`);
      setData(r.data);
    } catch (e) {
      setData({ error: e.response?.data?.error || 'No se pudo cargar el estado de cuenta' });
    }
  }, [studentId, year]);

  useEffect(() => { cargar(); }, [cargar]);

  const guardar = async (pago) => {
    try {
      await axios.post(`/api/cobros/alumnos/${studentId}/pagos?year=${year}`, pago);
      setAbierto(null);
      showToast('Pago registrado');
      await cargar();
    } catch (e) {
      showToast(e.response?.data?.error || 'No se pudo registrar el pago', 'error');
    }
  };

  const anular = async (p) => {
    if (!window.confirm(`¿Anular el pago de ${fmtPesos(p.monto)} del ${fmtFecha(p.fecha)}?`)) return;
    try {
      await axios.delete(`/api/cobros/pagos/${p.id}`);
      showToast('Pago anulado');
      await cargar();
    } catch (e) {
      showToast(e.response?.data?.error || 'No se pudo anular el pago', 'error');
    }
  };

  if (!data) return <div className="spinner" />;
  if (data.error) return <div className="fc-alert"><p>{data.error}</p></div>;

  if (!data.hay_activos) {
    return (
      <section className="fc">
        <div className="fc-empty">
          <div className="fc-empty-icon">💳</div>
          <p><b>No hay cobros activos para {year}.</b></p>
          <p>Define los valores de matrícula, centro de padres y mensualidades en{' '}
            <Link to="/parameters">Parámetros del colegio</Link>.</p>
        </div>
      </section>
    );
  }

  const { resumen, cargos } = data;
  return (
    <section className="fc">
      <div className="fc-head">
        <h3 className="fc-title"><span className="fc-icon" aria-hidden="true">💳</span> Pagos {year}</h3>
        <span className="fc-count">
          {resumen.vencidas > 0 && <b style={{ color: '#9A3412' }}>{resumen.vencidas} {resumen.vencidas === 1 ? 'cuota vencida' : 'cuotas vencidas'} · </b>}
          Pagado {fmtPesos(resumen.pagado)} de {fmtPesos(resumen.total)}
        </span>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: 10, marginBottom: 16 }}>
        {[['Total del año', resumen.total, '#2B1B14'], ['Pagado', resumen.pagado, '#1F5E43'],
          ['Saldo pendiente', resumen.saldo, resumen.saldo ? '#9A3412' : '#1F5E43']].map(([et, v, col]) => (
          <div key={et} style={{ border: '1px solid #ECE8E3', borderRadius: 10, padding: '10px 14px' }}>
            <div style={{ fontSize: 11, color: '#6B5446', textTransform: 'uppercase' }}>{et}</div>
            <div style={{ fontSize: 20, fontWeight: 800, color: col }}>{fmtPesos(v)}</div>
          </div>
        ))}
      </div>

      <div style={{ overflowX: 'auto' }}>
        <table style={{ width: '100%', borderCollapse: 'collapse' }}>
          <thead>
            <tr><th style={th}>Concepto</th><th style={th}>Valor</th><th style={th}>Pagado</th>
              <th style={th}>Estado</th><th style={{ ...th, textAlign: 'right' }} /></tr>
          </thead>
          <tbody>
            {cargos.map(c => {
              const k = `${c.concepto}-${c.cuota}`;
              return (
                <tr key={k}>
                  <td style={td}>
                    <b>{c.nombre}</b>{c.detalle && <span style={{ color: '#6B5446' }}> · {c.detalle}</span>}
                    {c.pagos.map(p => (
                      <div key={p.id} style={{ fontSize: 12, color: '#6B5446', marginTop: 3 }}>
                        {fmtFecha(p.fecha)} · {fmtPesos(p.monto)}{p.medio ? ` · ${p.medio}` : ''}{p.nota ? ` · ${p.nota}` : ''}
                        {(
                          <button type="button" onClick={() => anular(p)} title="Anular este pago"
                            style={{ border: 'none', background: 'none', color: '#B8321B', cursor: 'pointer', fontSize: 12, marginLeft: 6 }}>
                            Anular
                          </button>
                        )}
                      </div>
                    ))}
                    {abierto === k && (
                      <FormPago cargo={c} medios={data.medios} onCancel={() => setAbierto(null)} onSave={guardar} />
                    )}
                  </td>
                  <td style={td}>{fmtPesos(c.monto)}</td>
                  <td style={td}>{c.pagado ? fmtPesos(c.pagado) : '—'}</td>
                  <td style={td}><Chip estado={c.estado} /></td>
                  <td style={{ ...td, textAlign: 'right' }}>
                    {c.estado !== 'pagado' && abierto !== k && (
                      <button type="button" className="btn btn-secondary btn-sm" onClick={() => setAbierto(k)}>
                        + Registrar pago
                      </button>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}
