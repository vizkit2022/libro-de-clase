import React, { useState, useEffect, useCallback } from 'react';
import axios from 'axios';
import { imprimirAcuerdo } from '../Plan/imprimirAcuerdo';
import { msgError } from '../../components/UI/Modal';
import '../../components/UI/ui.css';
import '../Plan/PlanPage.css';
import { EstadoPlan, clp, fecha, ESTADO_COBRO } from '../Plan/PlanPage';

const hoyMas = (dias) => {
  const d = new Date();
  d.setDate(d.getDate() + dias);
  return d.toISOString().slice(0, 10);
};

const sumarDias = (iso, dias) => {
  const base = iso && iso >= hoyMas(0) ? new Date(`${iso}T12:00:00`) : new Date();
  base.setDate(base.getDate() + dias);
  return base.toISOString().slice(0, 10);
};

// Plan comercial del colegio: lo define el super admin; el colegio paga con Mercado Pago o Khipu.
export default function PlanColegio({ schoolId, onCambio }) {
  const [datos, setDatos] = useState(null);
  const [form, setForm] = useState(null);
  const [guardando, setGuardando] = useState(false);
  const [msg, setMsg] = useState(null);
  const [cobrando, setCobrando] = useState(false);

  const cargar = useCallback(() => {
    axios.get(`/api/payments/schools/${schoolId}/plan`).then(r => {
      setDatos(r.data);
      setForm({
        nombre: r.data.plan.nombre || 'Plan Recreo Edu',
        monto: r.data.plan.monto || '',
        frecuencia: r.data.plan.frecuencia || 'mensual',
        trial_ends_at: r.data.plan.trial_ends_at || hoyMas(29),
      });
    }).catch(e => setMsg({ tipo: 'peligro', txt: msgError(e, 'No se pudo cargar el plan') }));
  }, [schoolId]);

  useEffect(() => { cargar(); }, [cargar]);

  const guardar = async () => {
    setGuardando(true);
    setMsg(null);
    try {
      const r = await axios.put(`/api/payments/schools/${schoolId}/plan`, form);
      setDatos(r.data);
      const avisos = r.data.avisos || [];
      setMsg(avisos.length
        ? { tipo: 'alerta', txt: avisos.join(' ') }
        : { tipo: 'info', txt: r.data.mp_configurado ? 'Plan guardado y publicado en Mercado Pago.' : 'Plan guardado.' });
      onCambio && onCambio();
    } catch (e) {
      setMsg({ tipo: 'peligro', txt: msgError(e, 'No se pudo guardar el plan') });
    }
    setGuardando(false);
  };

  const refrescar = async () => {
    try {
      const r = await axios.post(`/api/payments/schools/${schoolId}/plan/refrescar`);
      setDatos(r.data);
      setMsg({ tipo: 'info', txt: 'Estado actualizado.' });
    } catch (e) { setMsg({ tipo: 'peligro', txt: msgError(e) }); }
  };

  const linkKhipu = async () => {
    const email = window.prompt('Correo de quien paga (el mandato Khipu queda a su nombre):');
    if (!email) return;
    setMsg(null);
    try {
      const r = await axios.post(`/api/payments/schools/${schoolId}/khipu/link`, { email: email.trim() });
      setDatos(r.data.plan);
      navigator.clipboard?.writeText(r.data.link);
      setMsg({ tipo: 'info', txt: `Link Khipu copiado: ${r.data.link}. El colegio firma el mandato en su banco con ese link.` });
    } catch (e) { setMsg({ tipo: 'peligro', txt: msgError(e, 'No se pudo crear el link de Khipu') }); }
  };

  const cobrarKhipu = async (reintentar) => {
    if (!window.confirm(reintentar
      ? 'Se volverá a intentar el cobro de este período en la cuenta del colegio. ¿Continuar?'
      : 'Se cobrará ahora el período en la cuenta del colegio con Khipu. ¿Continuar?')) return;
    setCobrando(true); setMsg(null);
    try {
      const r = await axios.post(`/api/payments/schools/${schoolId}/khipu/cobrar`, { reintentar });
      setDatos(r.data.plan);
      setMsg(r.data.pago.payment_status === 'rejected'
        ? { tipo: 'peligro', txt: `Khipu rechazó el cobro: ${r.data.pago.status_detail || 'sin detalle'}` }
        : { tipo: 'info', txt: 'Cobro enviado a Khipu. Se confirma cuando el banco lo concilia.' });
    } catch (e) { setMsg({ tipo: 'peligro', txt: msgError(e, 'No se pudo cobrar') }); }
    setCobrando(false);
  };

  const copiar = () => {
    navigator.clipboard?.writeText(datos.init_point);
    setMsg({ tipo: 'info', txt: 'Link de suscripción copiado.' });
  };

  if (!datos || !form) {
    return <div className="pl-caja">{msg ? <div className={`ui-aviso ui-aviso-${msg.tipo}`}>{msg.txt}</div> : <p className="ui-vacio">Cargando plan…</p>}</div>;
  }

  const set = (k, v) => setForm(f => ({ ...f, [k]: v }));
  const sub = datos.suscripcion;
  const esKhipu = sub?.proveedor === 'khipu';
  const medios = [datos.mp_configurado && 'Mercado Pago (tarjeta)',
    datos.khipu_configurado && 'Khipu (cargo automático a la cuenta del colegio)'].filter(Boolean);
  const rechazado = datos.pagos[0]?.payment_status === 'rejected';
  const acuerdo = <AcuerdoColegio schoolId={schoolId} colegio={datos.colegio?.nombre} />;

  return (
    <div className="pl-caja">
      <div className="pl-cab">
        <div>
          <h3>Plan y cobro</h3>
          <p>{medios.length
            ? `El colegio paga con ${medios.join(' o ')}. El primer cobro llega cuando termina la prueba.`
            : 'No hay medio de pago en línea configurado.'}</p>
        </div>
        <EstadoPlan estado={datos.estado} dias={datos.plan.dias_prueba} />
      </div>

      {!datos.mp_configurado && !datos.khipu_configurado && (
        <div className="ui-aviso ui-aviso-alerta">
          Ni Mercado Pago ni Khipu están configurados en este servidor. El plan se guarda,
          pero no se puede cobrar.
        </div>
      )}
      {msg && <div className={`ui-aviso ui-aviso-${msg.tipo}`}>{msg.txt}</div>}

      <div className="pl-form">
        <div className="ui-campo">
          <label htmlFor="pl-nombre">Nombre del plan</label>
          <input id="pl-nombre" value={form.nombre} onChange={e => set('nombre', e.target.value)} />
        </div>
        <div className="ui-campo">
          <label htmlFor="pl-monto">Monto (CLP)</label>
          <input id="pl-monto" type="number" min="1" step="1" value={form.monto}
            placeholder="49990" onChange={e => set('monto', e.target.value)} />
        </div>
        <div className="ui-campo">
          <label htmlFor="pl-frec">Cobro</label>
          <select id="pl-frec" value={form.frecuencia} onChange={e => set('frecuencia', e.target.value)}>
            <option value="mensual">Mensual</option>
            <option value="anual">Anual</option>
          </select>
        </div>
        <div className="ui-campo">
          <label htmlFor="pl-fin">Prueba gratis hasta</label>
          <input id="pl-fin" type="date" value={form.trial_ends_at || ''} min={hoyMas(-365)}
            onChange={e => set('trial_ends_at', e.target.value)} />
          <div className="pl-atajos">
            {[7, 15, 30].map(n => (
              <button key={n} type="button" className="ui-btn ui-btn-sm"
                onClick={() => set('trial_ends_at', sumarDias(form.trial_ends_at, n))}>+{n} días</button>
            ))}
            <button type="button" className="ui-btn ui-btn-sm ui-btn-gris"
              onClick={() => set('trial_ends_at', '')}>Sin prueba</button>
          </div>
        </div>
      </div>

      <div className="pl-acciones">
        {datos.init_point && (
          <button type="button" className="ui-btn" onClick={copiar}>Copiar link Mercado Pago</button>
        )}
        {datos.khipu_configurado && datos.plan.monto && !['authorized', 'paused'].includes(sub?.status) && (
          <button type="button" className="ui-btn" onClick={linkKhipu}>Copiar link Khipu</button>
        )}
        {(datos.mp_plan_id || esKhipu) && (
          <button type="button" className="ui-btn" onClick={refrescar}>
            {esKhipu ? 'Actualizar desde Khipu' : 'Actualizar desde Mercado Pago'}
          </button>
        )}
        {esKhipu && sub.status === 'authorized' && (
          <button type="button" className="ui-btn" disabled={cobrando} onClick={() => cobrarKhipu(rechazado)}>
            {cobrando ? 'Cobrando…' : rechazado ? 'Reintentar cobro' : 'Cobrar ahora'}
          </button>
        )}
        <button type="button" className="ui-btn ui-btn-pri" onClick={guardar}
          disabled={guardando || !form.monto}>
          {guardando ? 'Guardando…' : 'Guardar plan'}
        </button>
      </div>

      {sub && (
        <div className="pl-sub">
          <b>Suscripción{esKhipu ? ' Khipu' : ' Mercado Pago'}:</b> {ESTADO_COBRO[sub.status] || sub.status}
          {sub.mp_payer_email && <> · {sub.mp_payer_email}</>}
          {sub.amount ? <> · {clp(sub.amount)}</> : null}
          {sub.next_payment_date && <> · próximo cobro {fecha(sub.next_payment_date)}</>}
        </div>
      )}
      {datos.pagos.length > 0 && <TablaPagos pagos={datos.pagos} />}
      {acuerdo}
    </div>
  );
}

// Acuerdo de servicio del colegio: estado, copia para imprimir y contrafirma del proveedor
function AcuerdoColegio({ schoolId, colegio }) {
  const [contrato, setContrato] = useState(null);
  const [nombre, setNombre] = useState('');
  const [cargo, setCargo] = useState('');
  const [guardando, setGuardando] = useState(false);
  const [msg, setMsg] = useState(null);

  const cargar = useCallback(() => {
    axios.get(`/api/payments/schools/${schoolId}/contrato`)
      .then(r => setContrato(r.data))
      .catch(e => setMsg({ tipo: 'peligro', txt: msgError(e, 'No se pudo cargar el acuerdo') }));
  }, [schoolId]);

  useEffect(() => { cargar(); }, [cargar]);

  const contrafirmar = async () => {
    setGuardando(true);
    setMsg(null);
    try {
      await axios.post(`/api/payments/schools/${schoolId}/contrato/contrafirmar`,
        { nombre, cargo });
      setNombre(''); setCargo('');
      setMsg({ tipo: 'info', txt: 'Acuerdo contrafirmado.' });
      cargar();
    } catch (e) {
      setMsg({ tipo: 'peligro', txt: msgError(e, 'No se pudo contrafirmar el acuerdo') });
    }
    setGuardando(false);
  };

  if (!contrato) return null;
  const a = contrato.aceptacion;
  const contrafirmado = !!a?.contrafirma_at;

  return (
    <div className="pl-sub">
      <div className="pl-acuerdo-cab">
        <div>
          <b>Acuerdo de servicio:</b>{' '}
          {!a && 'el colegio aún no lo acepta'}
          {a && `aceptado por ${a.aceptado_por_nombre} el ${fecha(a.created_at)}`}
          {a && (contrafirmado
            ? ` · contrafirmado por ${a.contrafirma_nombre}, ${a.contrafirma_cargo}`
            : ' · falta la firma del proveedor')}
        </div>
        <button type="button" className="ui-btn ui-btn-sm"
          onClick={() => { if (!imprimirAcuerdo(contrato, colegio)) setMsg({ tipo: 'peligro', txt: 'Permite las ventanas emergentes para imprimir.' }); }}>
          Imprimir acuerdo
        </button>
      </div>
      {msg && <div className={`ui-aviso ui-aviso-${msg.tipo}`}>{msg.txt}</div>}
      {a && !contrafirmado && (
        <div className="pl-form" style={{ marginTop: 10 }}>
          <div className="ui-campo">
            <label htmlFor="cf-nombre">Nombre de quien firma por el proveedor</label>
            <input id="cf-nombre" value={nombre} maxLength={150} onChange={e => setNombre(e.target.value)} />
          </div>
          <div className="ui-campo">
            <label htmlFor="cf-cargo">Cargo</label>
            <input id="cf-cargo" value={cargo} maxLength={120} onChange={e => setCargo(e.target.value)} />
          </div>
          <div className="pl-acciones">
            <button type="button" className="ui-btn ui-btn-pri" onClick={contrafirmar}
              disabled={guardando || nombre.trim().length < 3 || cargo.trim().length < 2}>
              {guardando ? 'Firmando…' : 'Contrafirmar acuerdo'}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

export function TablaPagos({ pagos }) {
  return (
    <table className="pl-pagos">
      <thead><tr><th>Fecha</th><th>Monto</th><th>Estado</th><th>N° de pago</th></tr></thead>
      <tbody>
        {pagos.map(p => (
          <tr key={p.id}>
            <td>{fecha(p.debit_date || p.created_at)}</td>
            <td>{clp(p.amount)}</td>
            <td>{ESTADO_COBRO[p.payment_status] || ESTADO_COBRO[p.status] || p.payment_status || p.status}</td>
            <td className="pl-mono">{p.mp_payment_id || '—'}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
