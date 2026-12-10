import React from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import axios from 'axios';
import PlanPage from './PlanPage';

jest.mock('axios', () => {
  const instance = {
    get: jest.fn(), post: jest.fn(), put: jest.fn(), patch: jest.fn(), delete: jest.fn(),
    defaults: { headers: { common: {} }, baseURL: '' },
    interceptors: { request: { use: jest.fn(), eject: jest.fn() }, response: { use: jest.fn(), eject: jest.fn() } },
  };
  instance.create = jest.fn(() => instance);
  return { __esModule: true, default: instance, ...instance };
});

const mockAuth = { user: { id: 1, role: 'admin' }, refrescarSesion: jest.fn() };
jest.mock('../../context/AuthContext', () => ({ useAuth: () => mockAuth }));

const PLAN = {
  colegio: { id: 1, nombre: 'Colegio Prueba' },
  plan: { nombre: 'Plan Colegio', monto: 49990, uf: null, frecuencia: 'mensual',
    trial_ends_at: null, dias_prueba: 0 },
  estado: 'vencido', tramo: null, ajuste: null, suscripcion: null, pagos: [],
  mp_configurado: true, vigente_hasta: null,
};

const CONTRATO_PENDIENTE = {
  version: '1.0', plan: { nombre: 'Plan Colegio', forma_pago: 'Suscripción mensual con Mercado Pago' },
  texto: 'ACUERDO DE SUSCRIPCIÓN\nPlan: Plan Colegio.', aceptado: false, aceptacion: null,
};
const CONTRATO_ACEPTADO = {
  ...CONTRATO_PENDIENTE, aceptado: true,
  aceptacion: { aceptado_por_nombre: 'Ana Admin', created_at: '2026-12-10T12:00:00' },
};

beforeEach(() => {
  jest.clearAllMocks();
  window.history.replaceState({}, '', '/plan');
});

function renderPage() {
  return render(<MemoryRouter><PlanPage /></MemoryRouter>);
}

test('el admin acepta el acuerdo con su nombre y luego puede suscribirse', async () => {
  let aceptado = false;
  axios.get.mockImplementation((url) => {
    if (url === '/api/payments/plan') return Promise.resolve({ data: PLAN });
    if (url === '/api/payments/plan/contrato') {
      return Promise.resolve({ data: aceptado ? CONTRATO_ACEPTADO : CONTRATO_PENDIENTE });
    }
    return Promise.reject(new Error('url inesperada ' + url));
  });
  axios.post.mockImplementation((url) => {
    if (url === '/api/payments/plan/contrato/aceptar') { aceptado = true; return Promise.resolve({ data: { aceptado: true } }); }
    return Promise.resolve({ data: { init_point: 'https://mp.test/x' } });
  });

  renderPage();
  expect(await screen.findByText('Acuerdo de servicio')).toBeInTheDocument();
  expect(screen.getByText(/Suscripción mensual con Mercado Pago/)).toBeInTheDocument();
  const aceptar = screen.getByRole('button', { name: 'Aceptar acuerdo' });
  expect(aceptar).toBeDisabled();

  await userEvent.click(screen.getByRole('checkbox'));
  expect(aceptar).toBeDisabled();                          // falta el nombre
  await userEvent.type(screen.getByLabelText(/Nombre de quien acepta/), 'Ana Admin');
  expect(aceptar).toBeEnabled();
  await userEvent.click(aceptar);

  await waitFor(() => expect(axios.post).toHaveBeenCalledWith(
    '/api/payments/plan/contrato/aceptar', { nombre: 'Ana Admin', acepto: true }));
  expect(await screen.findByText(/Acuerdo aceptado por Ana Admin/)).toBeInTheDocument();
  expect(screen.getByRole('button', { name: /Suscribirme con Mercado Pago/ })).toBeInTheDocument();
});

test('sin acuerdo aceptado no aparece el botón de suscripción', async () => {
  axios.get.mockImplementation((url) => Promise.resolve({
    data: url === '/api/payments/plan' ? PLAN : CONTRATO_PENDIENTE }));
  renderPage();
  expect(await screen.findByText('Acuerdo de servicio')).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /Suscribirme con Mercado Pago/ })).not.toBeInTheDocument();
});
