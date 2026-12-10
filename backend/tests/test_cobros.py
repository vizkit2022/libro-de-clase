"""Cobros a las familias: valores en parámetros, pagos del alumno e informe Excel."""
import io
from datetime import date

import pytest

from conftest import create_user

Y = 2026


@pytest.fixture(scope='module')
def alumno(app, ids):
    from models import db, Enrollment
    sid = create_user(app, first_name='Cobro', last_name='Prueba')
    with app.app_context():
        db.session.add(Enrollment(student_id=sid, course_id=ids['course'], year=Y, is_active=True))
        db.session.commit()
    return sid


def _config(client, h, **cambios):
    base = {
        'matricula': {'monto': 50000, 'activo': True},
        'cpa': {'monto': 15000, 'activo': True},
        'colegiatura': {'monto': 80000, 'activo': True, 'cuotas': 10, 'mes_inicio': 3},
        'cpa_mensual': {'monto': 2000, 'activo': False, 'cuotas': 10, 'mes_inicio': 3},
    }
    for k, v in cambios.items():
        base[k].update(v)
    return client.put(f'/api/cobros/config?year={Y}', headers=h,
                      json={'conceptos': [{'concepto': k, **v} for k, v in base.items()]})


def test_config_por_defecto_inactiva(client, headers):
    r = client.get(f'/api/cobros/config?year={Y + 5}', headers=headers['admin'])
    assert r.status_code == 200
    c = r.get_json()['conceptos']
    assert [x['concepto'] for x in c] == ['matricula', 'cpa', 'colegiatura', 'cpa_mensual']
    assert not any(x['activo'] for x in c)


def test_solo_admin_y_directivo(client, headers, alumno):
    for rol in ('profesor', 'apoderado', 'alumno'):
        assert client.get(f'/api/cobros/config?year={Y}', headers=headers[rol]).status_code == 403
        assert client.get(f'/api/cobros/alumnos/{alumno}?year={Y}', headers=headers[rol]).status_code == 403


def test_activar_sin_valor_falla(client, headers):
    r = _config(client, headers['admin'], matricula={'monto': 0, 'activo': True})
    assert r.status_code == 400


def test_estado_de_cuenta_y_pagos(client, headers, alumno):
    h = headers['admin']
    assert _config(client, h).status_code == 200
    r = client.get(f'/api/cobros/alumnos/{alumno}?year={Y}', headers=h).get_json()
    conceptos = {c['concepto'] for c in r['cargos']}
    assert conceptos == {'matricula', 'cpa', 'colegiatura'}          # cpa_mensual inactivo
    assert len([c for c in r['cargos'] if c['concepto'] == 'colegiatura']) == 10
    assert r['resumen']['total'] == 50000 + 15000 + 80000 * 10

    ok = client.post(f'/api/cobros/alumnos/{alumno}/pagos?year={Y}', headers=h, json={
        'concepto': 'matricula', 'monto': 50000, 'fecha': '2026-02-10', 'medio': 'Transferencia'})
    assert ok.status_code == 201
    assert client.post(f'/api/cobros/alumnos/{alumno}/pagos?year={Y}', headers=h, json={
        'concepto': 'colegiatura', 'cuota': 1, 'monto': 30000, 'fecha': '2026-03-05'}).status_code == 201
    # cuota mensual sin indicar mes, y concepto inactivo
    assert client.post(f'/api/cobros/alumnos/{alumno}/pagos?year={Y}', headers=h, json={
        'concepto': 'colegiatura', 'monto': 1, 'fecha': '2026-03-05'}).status_code == 400
    assert client.post(f'/api/cobros/alumnos/{alumno}/pagos?year={Y}', headers=h, json={
        'concepto': 'cpa_mensual', 'cuota': 1, 'monto': 1, 'fecha': '2026-03-05'}).status_code == 400

    r = client.get(f'/api/cobros/alumnos/{alumno}?year={Y}', headers=h).get_json()
    por = {(c['concepto'], c['cuota']): c for c in r['cargos']}
    assert por[('matricula', 0)]['estado'] == 'pagado'
    assert por[('colegiatura', 1)]['estado'] == 'parcial'
    assert por[('colegiatura', 1)]['detalle'] == 'Marzo'
    assert r['resumen']['pagado'] == 80000

    pid = por[('matricula', 0)]['pagos'][0]['id']
    assert client.delete(f'/api/cobros/pagos/{pid}', headers=h).status_code == 200
    r = client.get(f'/api/cobros/alumnos/{alumno}?year={Y}', headers=h).get_json()
    assert r['resumen']['pagado'] == 30000


def test_vencidas_segun_mes():
    from routes.cobros import estado_cuenta
    conf = [{'concepto': 'colegiatura', 'nombre': 'Colegiatura', 'mensual': True, 'monto': 100,
             'activo': True, 'cuotas': 10, 'mes_inicio': 3}]
    cargos = estado_cuenta(conf, [], 2026, hoy=date(2026, 6, 15))
    est = [c['estado'] for c in cargos]
    assert est[:3] == ['vencido'] * 3          # marzo, abril, mayo
    assert est[3:] == ['pendiente'] * 7        # junio en adelante


def test_informe_excel(client, headers, alumno):
    openpyxl = pytest.importorskip('openpyxl')
    r = client.get(f'/api/cobros/informe.xlsx?year={Y}', headers=headers['admin'])
    assert r.status_code == 200, r.get_data(as_text=True)
    wb = openpyxl.load_workbook(io.BytesIO(r.data))
    assert wb.sheetnames == ['Resumen', 'Colegiatura mensual', 'Detalle de pagos', 'Valores']
    filas = [[c.value for c in f] for f in wb['Resumen'].iter_rows(min_row=2)]
    mia = next(f for f in filas if f[1] == 'Prueba, Cobro')
    assert 'Pendiente' in mia and '0 de 10' in mia
