// Copia imprimible del acuerdo de servicio, con la firma de ambas partes.

export const escaparHtml = (t) => String(t ?? '').replace(/[&<>"']/g,
  c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const fechaLarga = (iso) => iso
  ? new Date(iso).toLocaleDateString('es-CL', { day: 'numeric', month: 'long', year: 'numeric' })
  : '';

// El texto llega con un párrafo por cláusula. Las cláusulas numeradas («1. Objeto.»)
// y los rótulos («Partes.», «Aceptación en línea.») van en negrita.
export function formatearTexto(texto) {
  const parrafos = String(texto || '').split(/\n\s*\n/).map(p => p.replace(/\s+/g, ' ').trim()).filter(Boolean);
  const [titulo, version, ...cuerpo] = parrafos;
  const html = cuerpo.map(p => {
    const e = escaparHtml(p);
    // Título de cláusula: «2. Objeto» va solo en su párrafo
    if (/^\d+\.\s+[^.:]{2,60}$/.test(e)) return `<h2>${e}</h2>`;
    // Partes: «Proveedor:» y «Colegio:»
    const parte = e.match(/^(Proveedor|Colegio):\s*([\s\S]*)$/);
    if (parte) return `<p><strong>${parte[1]}:</strong> ${parte[2]}</p>`;
    // Cláusula numerada en un solo párrafo («1. Objeto. El…») o rótulo («Partes. …»)
    const numerada = e.match(/^(\d+\.\s+[^.]+\.)\s+([\s\S]*)$/);
    if (numerada) return `<p><strong>${numerada[1]}</strong> ${numerada[2]}</p>`;
    const rotulo = e.match(/^([^.:]{2,40}\.)\s+([\s\S]*)$/);
    if (rotulo) return `<p><strong>${rotulo[1]}</strong> ${rotulo[2]}</p>`;
    return `<p>${e}</p>`;
  }).join('');
  return { titulo: escaparHtml(titulo), version: escaparHtml(version), html };
}

// Firma de cada parte: quién firmó, en qué cargo y cuándo
function bloqueFirma(nombre, cargo, fechaIso) {
  if (!nombre) return '&nbsp;';
  return `<div class="ff-nombre">${escaparHtml(nombre)}</div>`
    + (cargo ? `<div>${escaparHtml(cargo)}</div>` : '')
    + (fechaIso ? `<div class="ff-fecha">${escaparHtml(fechaLarga(fechaIso))}</div>` : '');
}

// contrato: {plan: {nombre, forma_pago}, texto, aceptacion}
export function construirHtmlAcuerdo(contrato, colegio) {
  const a = contrato.aceptacion;
  const t = formatearTexto(contrato.texto);
  const firmaColegio = a
    ? bloqueFirma(a.aceptado_por_nombre, null, a.created_at)
    : '&nbsp;';
  const firmaProveedor = a?.contrafirma_at
    ? bloqueFirma(a.contrafirma_nombre, a.contrafirma_cargo, a.contrafirma_at)
    : '&nbsp;';
  return `<!doctype html><html lang="es"><head><meta charset="utf-8">
<title>Acuerdo de servicio · ${escaparHtml(colegio)}</title>
<style>
  @page { size: A4; margin: 17mm 20mm 20mm;
    @bottom-center { content: "Página " counter(page) " de " counter(pages);
      font-family: Georgia, 'Times New Roman', serif; font-size: 9pt; color: #6b5f57; } }
  body { font-family: Georgia, 'Times New Roman', serif; color: #1d1a17; font-size: 10.8pt; line-height: 1.5; margin: 0; }
  .cab { text-align: center; border-bottom: 1.5px solid #1d1a17; padding-bottom: 10px; margin-bottom: 18px; }
  .cab .marca { font-size: 9pt; letter-spacing: .18em; text-transform: uppercase; color: #6b5f57; }
  .cab h1 { font-size: 16pt; font-weight: 700; letter-spacing: .03em; margin: 8px 0 4px; }
  .cab .sub { font-size: 10pt; color: #4a4038; }
  .meta { display: flex; justify-content: space-between; font-size: 10pt; color: #4a4038; margin-bottom: 18px; }
  .cuerpo p { text-align: justify; margin: 0 0 8px; }
  .cuerpo p strong { font-weight: 700; }
  .cuerpo h2 { font-size: 11.5pt; font-weight: 700; margin: 12px 0 3px; page-break-after: avoid; }
  .firmas { display: flex; gap: 40px; margin-top: 30px; break-inside: avoid; page-break-inside: avoid; }
  .firma { flex: 1; text-align: center; font-size: 10.5pt; }
  .firma .espacio { min-height: 56px; display: flex; flex-direction: column; justify-content: flex-end; align-items: center; }
  .firma .linea { border-top: 1px solid #1d1a17; padding-top: 6px; margin-top: 6px; }
  .firma .etq { font-weight: 700; margin-top: 8px; }
  .firma .meta2 { font-size: 9.5pt; color: #4a4038; }
  .ff-nombre { font-weight: 700; }
  .ff-fecha { font-size: 9.5pt; color: #4a4038; margin-top: 2px; }
  .timbre { font-size: 9pt; color: #6b5f57; margin-top: 4px; }
  @media screen { body { max-width: 720px; margin: 40px auto; padding: 0 20px; } }
</style></head><body>
<div class="cab">
  <div class="marca">Recreo Edu · Kolevia.cl</div>
  <h1>${t.titulo}</h1>
  <div class="sub">${t.version} · Plan ${escaparHtml(contrato.plan.nombre)} · ${escaparHtml(contrato.plan.forma_pago)}</div>
</div>
<div class="cuerpo">${t.html}</div>
<div class="firmas">
  <div class="firma">
    <div class="espacio">${firmaColegio}</div>
    <div class="linea"></div>
    <div class="etq">Por el colegio</div>
    <div class="meta2">${escaparHtml(colegio)}</div>
    <div class="timbre">Firma, nombre, cargo y timbre</div>
  </div>
  <div class="firma">
    <div class="espacio">${firmaProveedor}</div>
    <div class="linea"></div>
    <div class="etq">Por el proveedor</div>
    <div class="meta2">Lunalabs SpA · Recreo Edu</div>
    <div class="timbre">Firma, nombre y cargo</div>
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
