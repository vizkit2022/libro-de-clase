// Reglas de la grilla de notas, sin React, para poder probarlas solas.

// Conceptuales (MB, B, S, I) y formativas (OL, OD, ONL, NO): no promedian.
export const CONCEPTOS = {
  MB: 'Muy Bueno', B: 'Bueno', S: 'Suficiente', I: 'Insuficiente',
  OL: 'Objetivo Logrado', OD: 'Objetivo en Desarrollo', ONL: 'Objetivo no Logrado', NO: 'No Observado',
};

// «55» → 5.5 · «6,5» → 6.5 · «7» → 7.0 · «mb» → 'MB'. Devuelve null si está
// vacía y NaN si no es ni nota válida (1,0 a 7,0) ni concepto.
export function leerNota(texto) {
  if (texto === null || texto === undefined) return null;
  let t = String(texto).trim().replace(',', '.');
  if (t === '') return null;
  if (CONCEPTOS[t.toUpperCase()]) return t.toUpperCase();
  if (/^\d\d$/.test(t)) t = `${t[0]}.${t[1]}`;
  if (!/^\d(\.\d+)?$/.test(t)) return NaN;
  const n = Math.round(parseFloat(t) * 10) / 10;
  return n >= 1 && n <= 7 ? n : NaN;
}

export const mostrarNota = (n) => (n === null || n === undefined || Number.isNaN(n) ? ''
  : typeof n === 'string' ? n : n.toFixed(1));

// Promedio a un decimal con aproximación (5,45 → 5,5)
export function promedio(valores) {
  const ns = valores.filter(v => typeof v === 'number' && !Number.isNaN(v));
  if (!ns.length) return null;
  const p = ns.reduce((a, b) => a + b, 0) / ns.length;
  return Math.round(p * 10 + 1e-9) / 10;
}

// Adecuado 5,5–7,0 · Elemental 4,0–5,4 · Insuficiente 1,0–3,9
export function nivel(n) {
  if (typeof n !== 'number' || Number.isNaN(n)) return null;
  if (n >= 5.5) return 'adecuado';
  if (n >= 4.0) return 'elemental';
  return 'insuficiente';
}

// Compara con la nota anterior del mismo alumno: 'sube' | 'baja' | 'igual' | null
export function tendencia(fila, col) {
  const actual = fila[col];
  if (typeof actual !== 'number') return null;
  for (let c = col - 1; c >= 1; c--) {
    const prev = fila[c];
    if (typeof prev === 'number') {
      if (actual > prev) return 'sube';
      if (actual < prev) return 'baja';
      return 'igual';
    }
  }
  return null;
}

// Texto pegado desde Excel o Google Sheets → matriz de celdas
export function leerPegado(texto) {
  return String(texto || '')
    .replace(/\r/g, '')
    .split('\n')
    .filter((linea, i, arr) => !(i === arr.length - 1 && linea === ''))
    .map(linea => linea.split('\t'));
}

// Reduce una foto a un JPEG razonable para enviarla a leer (las fotos del
// celular pesan 4–8 MB y no hace falta tanta resolución).
export function fotoABase64(archivo, maxLado = 2000) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(archivo);
    const img = new Image();
    img.onload = () => {
      const escala = Math.min(1, maxLado / Math.max(img.width, img.height));
      const canvas = document.createElement('canvas');
      canvas.width = Math.round(img.width * escala);
      canvas.height = Math.round(img.height * escala);
      canvas.getContext('2d').drawImage(img, 0, 0, canvas.width, canvas.height);
      URL.revokeObjectURL(url);
      const dataUrl = canvas.toDataURL('image/jpeg', 0.88);
      resolve({ base64: dataUrl.split(',')[1], vista: dataUrl });
    };
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error('formato')); };
    img.src = url;
  });
}
