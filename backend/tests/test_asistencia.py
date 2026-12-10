"""Asistencia mensual: grilla, guardado por marca, días no hábiles y permisos."""
from datetime import date, timedelta

import pytest

from conftest import create_user


def _ultimo_dia_habil():
    d = date.today()
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


@pytest.fixture(scope='module')
def curso_alumno(app, ids):
    from models import db, Enrollment, Course
    sid = create_user(app, first_name='Lya Emiliana', last_name='Meneses Durán')
    with app.app_context():
        c = Course.query.get(ids['course'])
        c.year = date.today().year
        db.session.add(Enrollment(student_id=sid, course_id=c.id, year=c.year, is_active=True,
                                  enrollment_date=date(c.year, 1, 1)))
        db.session.commit()
        return c.id, sid


def test_consumidores_no_entran(client, headers):
    for rol in ('apoderado', 'alumno'):
        assert client.get('/api/asistencia/cursos', headers=headers[rol]).status_code == 403


def test_marcar_y_leer(client, headers, curso_alumno):
    cid, sid = curso_alumno
    h = headers['admin']
    dia = _ultimo_dia_habil()
    r = client.put(f'/api/asistencia/cursos/{cid}', headers=h,
                   json={'marcas': [{'student_id': sid, 'fecha': dia.isoformat(), 'estado': 'P'}]})
    assert r.status_code == 200, r.get_json()
    r = client.put(f'/api/asistencia/cursos/{cid}', headers=h,
                   json={'marcas': [{'student_id': sid, 'fecha': dia.isoformat(), 'estado': 'A'}]})
    assert r.get_json()['guardadas'] == 1
    g = client.get(f'/api/asistencia/cursos/{cid}?mes={dia.month}', headers=h).get_json()
    fila = next(a for a in g['alumnos'] if a['id'] == sid)
    assert fila['marcas'][str(dia.day)] == 'A'

    client.put(f'/api/asistencia/cursos/{cid}', headers=h,
               json={'marcas': [{'student_id': sid, 'fecha': dia.isoformat(), 'estado': None}]})
    g = client.get(f'/api/asistencia/cursos/{cid}?mes={dia.month}', headers=h).get_json()
    assert str(dia.day) not in next(a for a in g['alumnos'] if a['id'] == sid)['marcas']


def test_fin_de_semana_y_futuro_rechazados(client, headers, curso_alumno):
    cid, sid = curso_alumno
    h = headers['admin']
    d = date.today()
    while d.weekday() != 6:
        d -= timedelta(days=1)
    r = client.put(f'/api/asistencia/cursos/{cid}', headers=h,
                   json={'marcas': [{'student_id': sid, 'fecha': d.isoformat(), 'estado': 'P'}]})
    assert r.status_code == 400
    f = date.today() + timedelta(days=7)
    if f.year == date.today().year:
        r = client.put(f'/api/asistencia/cursos/{cid}', headers=h,
                       json={'marcas': [{'student_id': sid, 'fecha': f.isoformat(), 'estado': 'P'}]})
        assert r.status_code == 400
