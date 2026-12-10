import descargarArchivo from '../CargaAcademica/descargar';

export const MESES = ['Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio', 'Agosto',
  'Septiembre', 'Octubre', 'Noviembre', 'Diciembre'];

export const fmtPesos = (n) => `$${Math.round(Number(n) || 0).toLocaleString('es-CL')}`;

// "45.000" o "$45000" → 45000
export const aNumero = (v) => {
  const n = parseInt(String(v ?? '').replace(/[^\d]/g, ''), 10);
  return Number.isFinite(n) ? n : 0;
};

export const ESTADO_PAGO = {
  pagado: { et: 'Pagado', col: '#1F5E43', bg: '#DDF0E6' },
  parcial: { et: 'Abono parcial', col: '#7A4B00', bg: '#FFF0C7' },
  vencido: { et: 'Vencido', col: '#9A3412', bg: '#FDE2D7' },
  pendiente: { et: 'Pendiente', col: '#6B5446', bg: '#F3F0EC' },
};

export const bajarInformePagos = (year, courseId) =>
  descargarArchivo(`/api/cobros/informe.xlsx?year=${year}${courseId ? `&course_id=${courseId}` : ''}`,
    `informe_pagos_${year}.xlsx`);
