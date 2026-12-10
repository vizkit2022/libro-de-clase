import { leerNota, promedio, nivel, tendencia, leerPegado } from './notasGrilla';

test('lee las notas como las escribe el profesor', () => {
  expect(leerNota('55')).toBe(5.5);
  expect(leerNota('6,5')).toBe(6.5);
  expect(leerNota('7')).toBe(7);
  expect(leerNota('')).toBeNull();
  expect(leerNota('8')).toBeNaN();
  expect(leerNota('75')).toBeNaN();
  expect(leerNota('abc')).toBeNaN();
});

test('promedio con aproximación y niveles', () => {
  expect(promedio([5.4, 5.5])).toBe(5.5);
  expect(promedio([null, NaN])).toBeNull();
  expect(nivel(5.5)).toBe('adecuado');
  expect(nivel(5.4)).toBe('elemental');
  expect(nivel(3.9)).toBe('insuficiente');
});

test('tendencia contra la nota anterior que exista', () => {
  const fila = { 1: 5.0, 2: null, 3: 6.0, 4: 6.0, 5: 4.0 };
  expect(tendencia(fila, 1)).toBeNull();
  expect(tendencia(fila, 3)).toBe('sube');
  expect(tendencia(fila, 4)).toBe('igual');
  expect(tendencia(fila, 5)).toBe('baja');
});

test('lee un bloque pegado de Excel', () => {
  expect(leerPegado('5,5\t6\n7\t4\n')).toEqual([['5,5', '6'], ['7', '4']]);
});

test('acepta conceptos y no los promedia', () => {
  const { leerNota, promedio, mostrarNota, nivel } = require('./notasGrilla');
  expect(leerNota('mb')).toBe('MB');
  expect(leerNota(' onl ')).toBe('ONL');
  expect(Number.isNaN(leerNota('MBB'))).toBe(true);
  expect(mostrarNota('OL')).toBe('OL');
  expect(nivel('MB')).toBe(null);
  expect(promedio([6, 'MB', 5])).toBe(5.5);
});
