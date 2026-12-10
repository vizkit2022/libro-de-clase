// Copia imprimible del acuerdo de servicio, con la firma de ambas partes.

export const escaparHtml = (t) => String(t ?? '').replace(/[&<>"']/g,
  c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const fechaCorta = (iso) => iso
  ? new Date(iso).toLocaleDateString('es-CL', { day: 'numeric', month: 'long', year: 'numeric' })
  : '';

// Lo que va sobre cada línea de firma: quién firmó y cuándo
function firmaColegio(a) {
  if (!a) return '';
  return `Aceptado en línea por ${escaparHtml(a.aceptado_por_nombre)}<br>el ${escaparHtml(fechaCorta(a.created_at))}`;
}

function firmaProveedor(a) {
  if (!a || !a.contrafirma_at) return '';
  return `${escaparHtml(a.contrafirma_nombre)}<br>${escaparHtml(a.contrafirma_cargo)}<br>`
    + `el ${escaparHtml(fechaCorta(a.contrafirma_at))}`;
}

// contrato: {plan: {nombre, forma_pago}, texto, aceptacion}
export function construirHtmlAcuerdo(contrato, colegio) {
  const a = contrato.aceptacion;
  return `<!doctype html><html lang="es"><head><meta charset="utf-8">
<title>Acuerdo de servicio</title>
<style>
  body { font-family: Arial, sans-serif; color: #111; max-width: 680px; margin: 40px auto; font-size: 13px; line-height: 1.55; }
  h1 { font-size: 17px; margin: 0 0 4px; }
  .sub { color: #555; margin-bottom: 18px; }
  pre { white-space: pre-wrap; font-family: inherit; font-size: 13px; margin: 0; }
  .firmas { margin-top: 56px; display: flex; gap: 36px; }
  .firma { flex: 1; min-height: 120px; }
  .firma .linea { border-top: 1px solid #111; padding-top: 6px; text-align: center; min-height: 56px; }
  .firma .etq { font-weight: bold; text-align: center; margin-top: 6px; }
  .firma .meta { text-align: center; color: #333; font-size: 12px; margin-top: 4px; }
  @media print { body { margin: 18mm; } }
</style></head><body>
<h1>Acuerdo de suscripción y términos del servicio</h1>
<div class="sub">${escaparHtml(colegio)} · Plan ${escaparHtml(contrato.plan.nombre)} · ${escaparHtml(contrato.plan.forma_pago)}</div>
<pre>${escaparHtml(contrato.texto)}</pre>
<div class="firmas">
  <div class="firma">
    <div class="linea">${firmaColegio(a) || '&nbsp;'}</div>
    <div class="etq">Por el colegio</div>
    <div class="meta">Firma y timbre · Nombre y cargo</div>
  </div>
  <div class="firma">
    <div class="linea">${firmaProveedor(a) || '&nbsp;'}</div>
    <div class="etq">Por el proveedor (Recreo Edu)</div>
    <div class="meta">Firma · Nombre y cargo</div>
  </div>
</div>
</body></html>`;
}

// Abre la copia y manda a imprimir. Devuelve false si el navegador bloqueó la ventana.
export function imprimirAcuerdo(contrato, colegio) {
  const ventana = window.open('', '_blank');
  if (!ventana) return false;
  ventana.document.open();
  ventana.document.write(construirHtmlAcuerdo(contrato, colegio));
  ventana.document.close();
  setTimeout(() => ventana.print(), 250);
  return true;
}
