import React, { useState, useEffect } from 'react';
import axios from 'axios';
import { useAuth } from '../../context/AuthContext';
import { msgError } from '../../components/UI/Modal';
import { imprimirAcuerdo } from './imprimirAcuerdo';
import '../../components/UI/ui.css';
import './PlanPage.css';

export const clp = (n) => (n || n === 0)
  ? `$${Math.round(Number(n)).toLocaleString('es-CL')}` : '—';
export const enUf = (n) => `${Number(n).toLocaleString('es-CL', { maximumFractionDigits: 2 })} UF`;
export const fecha = (iso) => iso
  ? new Date(iso.length === 10 ? `${iso}T12:00:00` : iso).toLocaleDateString('es-CL',
    { day: 'numeric', month: 'long', year: 'numeric' })
  : '—';

export const ESTADO_COBRO = {
  authorized: 'Activa', paused: 'Pausada', cancelled: 'Cancelada', pending: 'Pendiente',
  finished: 'Terminada', approved: 'Pagado', rejected: 'Rechazado', in_process: 'En proceso',
  scheduled: 'Programado', processed: 'Procesado', recycling: 'Reintentando',
};

const ESTADOS = {
  sin_plan: ['Sin plan asignado', 'ip-chip-gris'],
  prueba: ['En prueba', 'pl-chip-azul'],
  suscrito_en_prueba: ['En prueba · suscrito', 'pl-chip-verde'],
  activo: ['Al día', 'pl-chip-verde'],
  pago_pendiente: ['Pago pendiente', 'pl-chip-ambar'],
  pausado: ['Pausado', 'pl-chip-ambar'],
  vencido: ['Prueba terminada', 'pl-chip-rojo'],
};

export function EstadoPlan({ estado, dias }) {
  const [txt, cls] = ESTADOS[estado] || [estado, 'pl-chip-gris'];
  const extra = (estado === 'prueba' || estado === 'suscrito_en_prueba') && dias
    ? ` · ${dias} ${dias === 1 ? 'día' : 'días'}` : '';
  return <span className={`ui-chip ${cls}`}>{txt}{extra}</span>;
}

// Lo que ve el colegio: su plan, la prueba y el botón para suscribirse.
export default function PlanPage() {
  const { user, refrescarSesion } = useAuth();
  const [datos, setDatos] = useState(null);
  const [error, setError] = useState('');
  const [yendo, setYendo] = useState(false);
  const [aviso, setAviso] = useState('');
  const [contrato, setContrato] = useState(null);
  const [firma, setFirma] = useState('');
  const [acepto, setAcepto] = useState(false);
  const [aceptando, setAceptando] = useState(false);
  const esAdmin = user?.role === 'admin';

  useEffect(() => {
    // Al volver del checkout, Mercado Pago agrega ?preapproval_id=... a la URL
    const params = new URLSearchParams(window.location.search);
    const pid = params.get('preapproval_id');
    const khipu = params.get('khipu');   // Khipu vuelve con ?khipu=ok|cancelado
    const pedir = pid || khipu === 'ok'
      ? axios.post('/api/payments/plan/verificar', { preapproval_id: pid })
      : axios.get('/api/payments/plan');
    pedir.then(r => {
      setDatos(r.data);
      if (khipu === 'cancelado') {
        setAviso('No se completó la firma del mandato en tu banco. Puedes intentarlo de nuevo.');
        window.history.replaceState({}, '', window.location.pathname);
      }
      if (pid || khipu === 'ok') {
        const via = khipu ? 'Tu banco' : 'Mercado Pago';
        setAviso(r.data.suscripcion?.status === 'authorized'
          ? '¡Listo! La suscripción quedó activa. El primer cobro llegará al terminar la prueba.'
          : `Recibimos tu suscripción. ${via} puede tardar unos minutos en confirmarla.`);
        window.history.replaceState({}, '', window.location.pathname);
        // La franja de prueba del marco debe enterarse de la suscripción
        refrescarSesion?.();
      }
    }).catch(e => setError(msgError(e, 'No se pudo cargar el plan')));
  }, []);

  // El acuerdo se muestra solo al admin y solo si el colegio tiene un plan con valor
  useEffect(() => {
    if (!esAdmin || !datos?.plan?.monto) return;
    axios.get('/api/payments/plan/contrato').then(r => setContrato(r.data)).catch(() => {});
  }, [esAdmin, datos]);

  const aceptarAcuerdo = async () => {
    setAceptando(true); setError('');
    try {
      await axios.post('/api/payments/plan/contrato/aceptar', { nombre: firma, acepto: true });
      const r = await axios.get('/api/payments/plan/contrato');
      setContrato(r.data);
      setAcepto(false); setFirma('');
    } catch (e) {
      setError(msgError(e, 'No se pudo registrar la aceptación del acuerdo'));
    }
    setAceptando(false);
  };

  const suscribir = async (proveedor = 'mp') => {
    setYendo(proveedor);
    setError('');
    try {
      const r = await axios.post('/api/payments/plan/suscribir', { proveedor });
      window.location.href = r.data.init_point;
    } catch (e) {
      setError(msgError(e, proveedor === 'khipu' ? 'No se pudo abrir Khipu' : 'No se pudo abrir Mercado Pago'));
      setYendo(false);
    }
  };

  if (!datos) {
    return (
      <div className="pl">
        {error ? <div className="ui-aviso ui-aviso-peligro">{error}</div> : <p className="ui-vacio">Cargando…</p>}
      </div>
    );
  }

  const { plan, estado, suscripcion: sub, tramo, ajuste } = datos;
  const porPeriodo = plan.frecuencia === 'anual' ? 'al año' : 'al mes';
  const pagoEnLinea = datos.mp_configurado || datos.khipu_configurado;
  const puedeSuscribir = esAdmin && pagoEnLinea && plan.monto
    && ['prueba', 'vencido', 'pausado'].includes(estado) && sub?.status !== 'authorized';
  const pideAcuerdo = puedeSuscribir && contrato && !contrato.aceptado;
  const suscribible = puedeSuscribir && contrato?.aceptado;

  return (
    <div className="pl">
      <div className="pl-cab">
        <div>
          <h2>Plan</h2>
          <p>Tu suscripción a Recreo Edu.</p>
        </div>
      </div>

      {aviso && <div className="ui-aviso ui-aviso-info">{aviso}</div>}
      {error && <div className="ui-aviso ui-aviso-peligro">{error}</div>}

      {estado === 'sin_plan' ? (
        <div className="pl-caja">
          <p className="ui-vacio">
            {tramo?.sobre_limite
              ? `Tienes ${tramo.usuarios} docentes y administradores. Con más de ${tramo.tope} el plan se conversa: escríbenos y lo dejamos listo.`
              : tramo && !tramo.uf_disponible
                ? 'No pudimos obtener el valor de la UF de hoy. Vuelve a intentarlo en unos minutos.'
                : 'Tu colegio aún no tiene un plan asignado. Escríbenos y lo activamos.'}
          </p>
        </div>
      ) : (
        <div className="pl-caja pl-resumen">
          <div className="pl-resumen-cab">
            <div>
              <span className="pl-nombre">{plan.nombre || 'Plan'}</span>
              {plan.monto
                ? <div className="pl-precio">{clp(plan.monto)} <small>{porPeriodo}{plan.uf ? ` · ${enUf(plan.uf)}` : ''}</small></div>
                : <div className="pl-precio pl-precio-pend">Valor por confirmar</div>}
            </div>
            <EstadoPlan estado={estado} dias={plan.dias_prueba} />
          </div>

          <dl className="pl-datos">
            {tramo && (
              <div>
                <dt>Usuarios que cuentan</dt>
                <dd>{tramo.usuarios} {tramo.usuarios === 1 ? 'docente o administrador' : 'docentes y administradores'}</dd>
              </div>
            )}
            <div>
              <dt>Prueba gratis</dt>
              <dd>{plan.trial_ends_at
                ? (plan.dias_prueba ? `Hasta el ${fecha(plan.trial_ends_at)}` : `Terminó el ${fecha(plan.trial_ends_at)}`)
                : 'Sin período de prueba'}</dd>
            </div>
            <div>
              <dt>Suscripción</dt>
              <dd>{sub ? (ESTADO_COBRO[sub.status] || sub.status) : 'Aún no te suscribes'}</dd>
            </div>
            {sub?.next_payment_date && (
              <div><dt>Próximo cobro</dt><dd>{fecha(sub.next_payment_date)}</dd></div>
            )}
            {sub?.mp_payer_email && (
              <div><dt>Cuenta que paga</dt><dd>{sub.mp_payer_email}</dd></div>
            )}
          </dl>

          {ajuste && (
            <div className="ui-aviso ui-aviso-info">
              Desde el {fecha(ajuste.aplicar_desde)}, tu suscripción pasará a {clp(ajuste.monto_nuevo)} al mes,
              según tu tramo de usuarios y el valor de la UF.
            </div>
          )}
          {estado === 'vencido' && (
            <div className="ui-aviso ui-aviso-alerta">
              La prueba terminó. Suscríbete para seguir usando la plataforma sin interrupciones.
            </div>
          )}
          {estado === 'pago_pendiente' && (
            <div className="ui-aviso ui-aviso-alerta">
              {sub?.proveedor === 'khipu'
                ? 'El último cobro a tu cuenta bancaria fue rechazado. Revisa que tenga saldo y el mandato siga vigente; escríbenos para reintentarlo.'
                : 'El último cobro fue rechazado y Mercado Pago lo está reintentando. Revisa el medio de pago en tu cuenta de Mercado Pago.'}
            </div>
          )}

          {pideAcuerdo && (
            <div className="pl-acuerdo">
              <div className="pl-acuerdo-cab">
                <h3 className="pl-sub-tit">Acuerdo de servicio</h3>
                <button type="button" className="ui-btn ui-btn-sm"
                  onClick={() => { if (!imprimirAcuerdo(contrato, datos.colegio?.nombre)) setError('Permite las ventanas emergentes para imprimir el acuerdo.'); }}>
                  Imprimir acuerdo
                </button>
              </div>
              <p className="pl-nota">
                Antes de suscribirte, revisa y acepta el acuerdo para el plan <b>{contrato.plan.nombre || 'del colegio'}</b>,
                con la forma de pago: {contrato.plan.forma_pago}.
              </p>
              <pre className="pl-contrato-texto">{contrato.texto}</pre>
              <label className="ui-check">
                <input type="checkbox" checked={acepto} disabled={aceptando}
                  onChange={e => setAcepto(e.target.checked)} />
                <span>Acepto el acuerdo de suscripción y términos del servicio para este plan y forma de pago.</span>
              </label>
              <div className="ui-campo" style={{ marginTop: 10 }}>
                <label htmlFor="firma-acuerdo">Nombre de quien acepta (con facultad para obligar al colegio)</label>
                <input id="firma-acuerdo" type="text" value={firma} maxLength={150}
                  disabled={aceptando} onChange={e => setFirma(e.target.value)} />
              </div>
              <button type="button" className="ui-btn ui-btn-pri"
                onClick={aceptarAcuerdo}
                disabled={!acepto || firma.trim().length < 3 || aceptando}>
                {aceptando ? 'Registrando…' : 'Aceptar acuerdo'}
              </button>
            </div>
          )}
          {suscribible && (
            <div className="pl-acuerdo-cab">
              <p className="pl-acuerdo-ok">
                Acuerdo aceptado por {contrato.aceptacion.aceptado_por_nombre} el {fecha(contrato.aceptacion.created_at)}.
              </p>
              <button type="button" className="ui-btn ui-btn-sm"
                onClick={() => { if (!imprimirAcuerdo(contrato, datos.colegio?.nombre)) setError('Permite las ventanas emergentes para imprimir el acuerdo.'); }}>
                Imprimir acuerdo
              </button>
            </div>
          )}
          {suscribible && (
            <div className="pl-acciones">
              <p className="pl-nota">
                {datos.mp_configurado && datos.khipu_configurado
                  ? 'Elige cómo pagar: con tarjeta en Mercado Pago, o con cargo automático a la cuenta del colegio (Khipu, firmas un mandato en tu banco). '
                  : datos.khipu_configurado
                    ? 'Firmas un mandato de cargo automático en el banco del colegio con Khipu. '
                    : 'Registras tu tarjeta en Mercado Pago. '}
                {plan.dias_prueba
                  ? `El primer cobro llega cuando termina la prueba (${fecha(plan.trial_ends_at)}).`
                  : 'Se cobra el primer período al suscribirte.'}
                {plan.uf && ' El monto en pesos se fija con la UF del día en que te suscribes.'}
              </p>
              {datos.mp_configurado && (
                <button type="button" className="ui-btn ui-btn-pri pl-btn-mp" onClick={() => suscribir('mp')} disabled={!!yendo}>
                  {yendo === 'mp' ? 'Abriendo Mercado Pago…' : 'Suscribirme con Mercado Pago'}
                </button>
              )}
              {datos.khipu_configurado && (
                <button type="button" className="ui-btn ui-btn-pri pl-btn-khipu" onClick={() => suscribir('khipu')} disabled={!!yendo}>
                  {yendo === 'khipu' ? 'Abriendo Khipu…' : 'Pago automático con Khipu'}
                </button>
              )}
            </div>
          )}
          {!esAdmin && ['prueba', 'vencido'].includes(estado) && (
            <p className="pl-nota">La suscripción la activa el administrador del colegio.</p>
          )}
          {esAdmin && !plan.monto && (
            <p className="pl-nota">Tu plan aún no tiene un valor definido. Escríbenos y lo dejamos listo para suscribirte.</p>
          )}
          {esAdmin && !pagoEnLinea && (
            <p className="pl-nota">El pago en línea aún no está habilitado. Escríbenos para activarlo.</p>
          )}
        </div>
      )}

      {datos.pagos.length > 0 && (
        <div className="pl-caja">
          <h3 className="pl-sub-tit">Pagos</h3>
          <table className="pl-pagos">
            <thead><tr><th>Fecha</th><th>Monto</th><th>Estado</th></tr></thead>
            <tbody>
              {datos.pagos.map(p => (
                <tr key={p.id}>
                  <td>{fecha(p.debit_date || p.created_at)}</td>
                  <td>{clp(p.amount)}</td>
                  <td>{ESTADO_COBRO[p.payment_status] || ESTADO_COBRO[p.status] || p.payment_status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
