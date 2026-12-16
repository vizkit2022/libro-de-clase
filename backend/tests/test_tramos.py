"""Tramos por alumnos matriculados: catálogo, cálculo del monto y colegios existentes intactos."""
import uuid

import pytest

from conftest import login
from models import db, PlanCatalogo, School, User, Course, Enrollment
from routes import sitio
from servicios import tramos

UF = 40000.0


@pytest.fixture(autouse=True)
def uf_fija(monkeypatch):
    sitio._UF_CACHE.update({'dia': None, 'valor': None, 'fecha': None})
    monkeypatch.setattr(sitio, '_UF_FUENTES', (('fija', lambda: (UF, '2026-11-05')),))


@pytest.fixture
def sa(client):
    return login(client, 'superadmin@sistema.cl', 'super123')


def nuevo_colegio(client):
    correo = f'c{uuid.uuid4().hex[:8]}@ejemplo.cl'
    r = client.post('/api/registro', json={'nombre': 'Ana', 'apellido': 'Rojas', 'email': correo,
                                           'password': 'clave-larga-1'})
    h = {'Authorization': f"Bearer {r.get_json()['access_token']}"}
    r = client.post('/api/registro/colegio', headers=h, json={'nombre': 'Colegio Tramos'})
    return {'Authorization': f"Bearer {r.get_json()['access_token']}"}, r.get_json()['school']['id']


def sumar_usuarios(app, school_id, n, dominio='ejemplo.cl', rol='profesor'):
    with app.app_context():
        for _ in range(n):
            u = User(school_id=school_id, email=f'd{uuid.uuid4().hex[:10]}@{dominio}',
                     first_name='D', last_name='E', role=rol, is_active=True)
            u.set_password('x' * 8)
            db.session.add(u)
        db.session.commit()


def sumar_alumnos(app, school_id, n, dominio='ejemplo.cl', anio=2026, status='activo'):
    with app.app_context():
        c = Course.query.filter_by(school_id=school_id, year=anio).first()
        if c is None:
            c = Course(school_id=school_id, name='1° Básico', year=anio)
            db.session.add(c); db.session.flush()
        for _ in range(n):
            u = User(school_id=school_id, email=f'a{uuid.uuid4().hex[:10]}@{dominio}',
                     first_name='A', last_name='L', role='alumno', is_active=True,
                     password_hash='sin-clave')   # sin hash real: son cientos de alumnos
            db.session.add(u); db.session.flush()
            db.session.add(Enrollment(student_id=u.id, course_id=c.id, year=anio,
                                      status=status, is_active=status == 'activo'))
        db.session.commit()


def test_siembra_los_cinco_tramos_sin_superponerse(app):
    with app.app_context():
        filas = PlanCatalogo.query.filter(PlanCatalogo.monto_uf.isnot(None))\
            .order_by(PlanCatalogo.usuarios_min).all()
        assert [(p.usuarios_min, p.usuarios_max, p.monto_uf) for p in filas] == [
            (1, 100, 1.3), (101, 200, 2.0), (201, 350, 3.0), (351, 500, 4.0), (501, 800, 5.5)]
        assert PlanCatalogo.vigente().dias_prueba == 30


@pytest.mark.parametrize('n,uf', [(1, 1.3), (100, 1.3), (101, 2.0), (180, 2.0), (200, 2.0),
                                  (201, 3.0), (350, 3.0), (351, 4.0), (500, 4.0), (501, 5.5), (800, 5.5)])
def test_limites_de_cada_tramo(app, n, uf):
    with app.app_context():
        assert PlanCatalogo.tramo_para(n).monto_uf == uf


def test_colegio_nuevo_paga_su_tramo_y_sube_con_sus_alumnos(client, app):
    h, sid = nuevo_colegio(client)
    plan = client.get('/api/payments/plan', headers=h).get_json()
    assert plan['plan']['monto'] == 52000 and plan['plan']['uf'] == 1.3
    assert plan['tramo']['usuarios'] == 0

    sumar_alumnos(app, sid, 180)    # como Franz Liszt: 2 UF
    plan = client.get('/api/payments/plan', headers=h).get_json()
    assert plan['plan']['monto'] == 80000 and plan['tramo']['usuarios'] == 180


def test_solo_cuentan_alumnos_con_matricula_vigente_del_ultimo_anio(client, app):
    h, sid = nuevo_colegio(client)
    sumar_usuarios(app, sid, 5)                       # docentes: no cuentan
    sumar_usuarios(app, sid, 5, rol='apoderado')
    sumar_usuarios(app, sid, 5, rol='alumno')         # sin matrícula
    sumar_alumnos(app, sid, 5, dominio='ejemplo.invalid')
    sumar_alumnos(app, sid, 4, status='retirado')
    sumar_alumnos(app, sid, 9, anio=2025)             # año anterior
    sumar_alumnos(app, sid, 3)
    assert client.get('/api/payments/plan', headers=h).get_json()['tramo']['usuarios'] == 3


def test_mas_de_800_alumnos_pasa_a_plan_especial(client, app):
    h, sid = nuevo_colegio(client)
    sumar_alumnos(app, sid, 801)
    d = client.get('/api/payments/plan', headers=h).get_json()
    assert d['tramo']['sobre_limite'] is True and d['plan']['monto'] is None
    assert client.post('/api/payments/plan/suscribir', headers=h).status_code == 400


def test_sin_uf_no_se_puede_suscribir(client, app, monkeypatch):
    h, _ = nuevo_colegio(client)
    def falla():
        raise ValueError('sin servicio')
    monkeypatch.setattr(sitio, '_UF_FUENTES', (('rota', falla),))
    assert client.post('/api/payments/plan/suscribir', headers=h).status_code == 503


def test_colegio_antiguo_no_cambia(client, app, sa):
    with app.app_context():
        s = School.query.filter_by(name='Colegio San Patricio').first()
        s.plan_monto, s.plan_nombre = 99000, 'Plan acordado'
        db.session.commit()
    h = login(client, 'admin@sanpatricio.cl', 'admin123')
    d = client.get('/api/payments/plan', headers=h).get_json()
    assert d['plan']['monto'] == 99000 and d['plan']['nombre'] == 'Plan acordado'
    assert d['tramo'] is None


def test_super_admin_fija_un_tramo_y_vuelve_a_automatico(client, app, sa):
    h, sid = nuevo_colegio(client)
    with app.app_context():
        plan_id = PlanCatalogo.tramo_para(600).id
    ruta = f'/api/super-admin/schools/{sid}/aplicar-plan'
    d = client.post(ruta, headers=sa, json={'plan_id': plan_id}).get_json()
    assert d['plan']['monto'] == 220000 and d['tramo'] is None

    d = client.post(ruta, headers=sa, json={'automatico': True}).get_json()
    assert d['plan']['monto'] == 52000 and d['tramo']['usuarios'] == 0


@pytest.mark.parametrize('campos', [
    {'monto_uf': 1.0},                                               # faltan los usuarios
    {'monto_uf': 1.0, 'usuarios_min': 50, 'usuarios_max': 45},       # al revés
    {'monto_uf': 1.0, 'usuarios_min': 700, 'usuarios_max': 900},     # se superpone
    {'monto_uf': 0, 'usuarios_min': 801, 'usuarios_max': 1000},
    {'monto_uf': 1.0, 'usuarios_min': 801, 'usuarios_max': 1000, 'monto': 1000},  # dos precios
    {'monto_uf': 1.0, 'usuarios_min': 801, 'usuarios_max': 1000, 'frecuencia': 'anual'},
])
def test_valida_tramos(client, sa, campos):
    r = client.post('/api/super-admin/planes', headers=sa, json={'nombre': 'Otro', **campos})
    assert r.status_code == 400


def test_crea_un_tramo_nuevo(client, sa, app):
    r = client.post('/api/super-admin/planes', headers=sa, json={
        'nombre': '801 a 1000 alumnos', 'monto_uf': 8, 'usuarios_min': 801, 'usuarios_max': 1000})
    assert r.status_code == 201
    with app.app_context():
        assert PlanCatalogo.tramo_para(900).monto_uf == 8
