"""Enviar la ficha de matrícula por correo: solo a correos de la ficha del alumno."""
from datetime import date

import pytest

from conftest import create_user

pytest.importorskip('reportlab')


@pytest.fixture(scope='module')
def alumno(app, ids):
    from models import db, Enrollment, Course, StudentFamilyMember
    sid = create_user(app, first_name='Emma Luz', last_name='Ávalos Pérez')
    with app.app_context():
        c = Course.query.get(ids['course'])
        db.session.add(Enrollment(student_id=sid, course_id=c.id, year=c.year, is_active=True,
                                  enrollment_date=date(2026, 3, 1)))
        db.session.add(StudentFamilyMember(student_id=sid, first_name='Ana', last_name='Pérez',
                                           relationship='Madre', guardian_role='titular',
                                           email='ana.perez@example.com'))
        db.session.add(StudentFamilyMember(student_id=sid, first_name='Luis', last_name='Ávalos',
                                           relationship='Padre', email='luis@example.com'))
        db.session.add(StudentFamilyMember(student_id=sid, first_name='Sin', last_name='Correo',
                                           relationship='Abuelo/a'))
        db.session.commit()
    return sid


@pytest.fixture
def enviados(monkeypatch):
    from servicios import correo
    lista = []
    monkeypatch.setenv('RESEND_API_KEY', 'prueba')

    def falso(destino, asunto, html, texto, adjuntos=None, responder_a=None):
        lista.append({'destino': destino, 'asunto': asunto, 'adjuntos': adjuntos})
        return True, None
    monkeypatch.setattr(correo, 'enviar_correo_con_motivo', falso)
    return lista


def test_lista_solo_correos_de_la_ficha(client, headers, alumno, enviados):
    r = client.get(f'/api/matricula/alumnos/{alumno}/correos', headers=headers['admin'])
    assert r.status_code == 200
    d = r.get_json()
    assert d['configurado'] is True
    assert [c['email'] for c in d['correos']] == ['ana.perez@example.com', 'luis@example.com']
    assert d['correos'][0]['titular'] is True


def test_envia_ficha_y_comprobante(client, headers, alumno, enviados):
    h = headers['admin']
    clave = client.get(f'/api/matricula/alumnos/{alumno}/correos', headers=h).get_json()['correos'][1]['clave']
    r = client.post(f'/api/matricula/alumnos/{alumno}/enviar-ficha', headers=h,
                    json={'clave': clave, 'comprobante': True})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()['enviado_a'] == 'luis@example.com'
    assert len(enviados) == 1
    adj = enviados[0]['adjuntos']
    assert len(adj) == 2 and all(b.startswith(b'%PDF') for _n, b in adj)
    hist = client.get(f'/api/matricula/alumnos/{alumno}/historial', headers=h).get_json()
    assert 'ficha_enviada' in str(hist)


def test_no_envia_a_un_correo_cualquiera(client, headers, alumno, enviados):
    r = client.post(f'/api/matricula/alumnos/{alumno}/enviar-ficha', headers=headers['admin'],
                    json={'clave': 'otro@malo.com'})
    assert r.status_code == 400
    assert not enviados


def test_envia_a_otro_correo_escrito(client, headers, alumno, enviados):
    r = client.post(f'/api/matricula/alumnos/{alumno}/enviar-ficha', headers=headers['admin'],
                    json={'clave': 'otro', 'email': ' prueba@example.com ', 'comprobante': False})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()['enviado_a'] == 'prueba@example.com'
    assert enviados[0]['destino'] == 'prueba@example.com'
    assert len(enviados[0]['adjuntos']) == 1


def test_otro_correo_invalido(client, headers, alumno, enviados):
    for malo in ('', 'sin-arroba', 'a@b'):
        r = client.post(f'/api/matricula/alumnos/{alumno}/enviar-ficha', headers=headers['admin'],
                        json={'clave': 'otro', 'email': malo})
        assert r.status_code == 400
    assert not enviados


def test_profesor_no_envia(client, headers, alumno, enviados):
    r = client.post(f'/api/matricula/alumnos/{alumno}/enviar-ficha', headers=headers['profesor'],
                    json={'clave': 'f1'})
    assert r.status_code == 403
    assert not enviados


def test_sin_correo_configurado(client, headers, alumno, monkeypatch):
    monkeypatch.delenv('RESEND_API_KEY', raising=False)
    r = client.post(f'/api/matricula/alumnos/{alumno}/enviar-ficha', headers=headers['admin'],
                    json={'clave': 'f1'})
    assert r.status_code == 503
