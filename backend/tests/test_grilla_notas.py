"""Grilla de notas tipo planilla y lectura de la hoja con IA."""
import json

import pytest

from conftest import create_user


def test_leer_nota_acepta_lo_que_escribe_el_profesor():
    from routes.grades import leer_nota
    assert leer_nota('55') == 5.5
    assert leer_nota('6,5') == 6.5
    assert leer_nota('7') == 7.0
    assert leer_nota(4) == 4.0
    assert leer_nota('') is None
    assert leer_nota(None) is None
    assert leer_nota('mb') == 'MB' and leer_nota(' ONL ') == 'ONL' and leer_nota('No') == 'NO'
    for malo in ('0', '8', '75', 'abc', 'MBB', 'E'):
        with pytest.raises(ValueError):
            leer_nota(malo)


@pytest.fixture(scope='module')
def ctx(app):
    """Un curso con dos alumnos nuevos, una asignatura y un período."""
    from models import db, Course, CourseSubject, Enrollment, Period
    a1 = create_user(app, first_name='Ana', last_name='Aguirre')
    a2 = create_user(app, first_name='Bruno', last_name='Bravo')
    with app.app_context():
        cs = CourseSubject.query.first()
        curso = Course.query.get(cs.course_id)
        for a in (a1, a2):
            db.session.add(Enrollment(student_id=a, course_id=curso.id, year=curso.year, is_active=True))
        per = Period.query.filter_by(school_id=curso.school_id).first()
        db.session.commit()
        return {'cs': cs.id, 'per': per.id, 'a1': a1, 'a2': a2}


def _fila(grilla, sid):
    return next(a for a in grilla['alumnos'] if a['id'] == sid)


def test_guarda_celdas_en_su_columna(client, headers, ctx):
    body = {'course_subject_id': ctx['cs'], 'period_id': ctx['per'], 'celdas': [
        {'student_id': ctx['a1'], 'columna': 1, 'valor': '55'},
        {'student_id': ctx['a1'], 'columna': 3, 'valor': '6,2'},
        {'student_id': ctx['a2'], 'columna': 2, 'valor': 4},
    ]}
    r = client.put('/api/grades/grilla', json=body, headers=headers['profesor'])
    assert r.status_code == 200, r.get_data(as_text=True)
    g = r.get_json()
    assert g['columnas'] >= 3
    n1 = _fila(g, ctx['a1'])['notas']
    assert n1['1']['valor'] == 5.5 and n1['3']['valor'] == 6.2 and '2' not in n1
    assert _fila(g, ctx['a2'])['notas']['2']['valor'] == 4.0

    # Cambiar una, borrar otra; lo que no se envía no se toca
    r = client.put('/api/grades/grilla', json={'course_subject_id': ctx['cs'], 'period_id': ctx['per'], 'celdas': [
        {'student_id': ctx['a1'], 'columna': 1, 'valor': '7'},
        {'student_id': ctx['a1'], 'columna': 3, 'valor': ''},
    ]}, headers=headers['profesor'])
    n1 = _fila(r.get_json(), ctx['a1'])['notas']
    assert n1['1']['valor'] == 7.0 and '3' not in n1
    assert _fila(r.get_json(), ctx['a2'])['notas']['2']['valor'] == 4.0


def test_guarda_conceptos_y_no_promedian(client, headers, ctx):
    from models import Grade
    r = client.put('/api/grades/grilla', json={'course_subject_id': ctx['cs'], 'period_id': ctx['per'], 'celdas': [
        {'student_id': ctx['a2'], 'columna': 8, 'valor': 'mb'},
        {'student_id': ctx['a2'], 'columna': 9, 'valor': 'OL'},
    ]}, headers=headers['profesor'])
    assert r.status_code == 200, r.get_data(as_text=True)
    n2 = _fila(r.get_json(), ctx['a2'])['notas']
    assert n2['8']['valor'] == 'MB' and n2['9']['valor'] == 'OL'

    # Un concepto puede pasar a nota y al revés
    r = client.put('/api/grades/grilla', json={'course_subject_id': ctx['cs'], 'period_id': ctx['per'], 'celdas': [
        {'student_id': ctx['a2'], 'columna': 9, 'valor': '6'},
    ]}, headers=headers['profesor'])
    assert _fila(r.get_json(), ctx['a2'])['notas']['9']['valor'] == 6.0

    s = client.get(f"/api/grades/summary/student/{ctx['a2']}", headers=headers['profesor']).get_json()
    asig = next(x for x in s if any(g.get('concepto') == 'MB' for g in x['grades']))
    numeros = [g['value'] for g in asig['grades'] if g['value'] is not None]
    assert asig['average'] == round(sum(numeros) / len(numeros), 1)
    client.put('/api/grades/grilla', json={'course_subject_id': ctx['cs'], 'period_id': ctx['per'], 'celdas': [
        {'student_id': ctx['a2'], 'columna': 8, 'valor': ''}, {'student_id': ctx['a2'], 'columna': 9, 'valor': ''},
    ]}, headers=headers['profesor'])


def test_importadas_toman_la_columna_de_su_descripcion(client, headers, ctx, app):
    from models import db, Grade
    with app.app_context():
        for k, v in ((1, 5.0), (4, 6.0)):   # le faltan la 2 y la 3
            db.session.add(Grade(student_id=ctx['a1'], course_subject_id=ctx['cs'], period_id=ctx['per'],
                                 value=v, description=f'Nota {k} · 16/04', columna=None))
        Grade.query.filter_by(student_id=ctx['a1'], course_subject_id=ctx['cs'], period_id=ctx['per'])\
            .filter(Grade.description.is_(None)).delete()
        db.session.commit()
    g = client.get(f"/api/grades/grilla?course_subject_id={ctx['cs']}&period_id={ctx['per']}",
                   headers=headers['profesor']).get_json()
    n1 = _fila(g, ctx['a1'])['notas']
    assert n1['1']['valor'] == 5.0 and n1['4']['valor'] == 6.0 and '2' not in n1


def test_rechaza_notas_fuera_de_rango_sin_guardar_nada(client, headers, ctx):
    r = client.put('/api/grades/grilla', json={'course_subject_id': ctx['cs'], 'period_id': ctx['per'], 'celdas': [
        {'student_id': ctx['a2'], 'columna': 5, 'valor': '6'},
        {'student_id': ctx['a2'], 'columna': 6, 'valor': '9'},
    ]}, headers=headers['profesor'])
    assert r.status_code == 400
    g = client.get(f"/api/grades/grilla?course_subject_id={ctx['cs']}&period_id={ctx['per']}",
                   headers=headers['profesor']).get_json()
    assert '5' not in _fila(g, ctx['a2'])['notas']


def test_rechaza_alumno_de_otro_curso(client, headers, ctx, app):
    otro = create_user(app, first_name='Zoe', last_name='Externa')
    r = client.put('/api/grades/grilla', json={'course_subject_id': ctx['cs'], 'period_id': ctx['per'], 'celdas': [
        {'student_id': otro, 'columna': 1, 'valor': '6'}]}, headers=headers['profesor'])
    assert r.status_code == 400


def test_notas_antiguas_toman_columna_en_orden(app, client, headers, ctx):
    from models import db, Grade
    with app.app_context():
        for v in (3.0, 3.5):
            db.session.add(Grade(student_id=ctx['a2'], course_subject_id=ctx['cs'],
                                 period_id=ctx['per'], value=v, grade_type='nota'))
        db.session.commit()
    g = client.get(f"/api/grades/grilla?course_subject_id={ctx['cs']}&period_id={ctx['per']}",
                   headers=headers['admin']).get_json()
    notas = _fila(g, ctx['a2'])['notas']
    # La 2 ya estaba ocupada: las antiguas llenan la 1 y la 3
    assert notas['1']['valor'] == 3.0 and notas['2']['valor'] == 4.0 and notas['3']['valor'] == 3.5


def test_apoderado_y_alumno_no_ven_la_grilla(client, headers, ctx):
    url = f"/api/grades/grilla?course_subject_id={ctx['cs']}&period_id={ctx['per']}"
    for rol in ('apoderado', 'alumno'):
        assert client.get(url, headers=headers[rol]).status_code == 403


class _Respuesta:
    def __init__(self, texto):
        self.content = [type('B', (), {'text': texto})()]


class _ClienteFalso:
    def __init__(self, texto):
        self.texto = texto
        self.prompt = None
        self.messages = self

    def create(self, **kw):
        self.prompt = kw['messages'][0]['content'][1]['text']
        return _Respuesta(self.texto)


def test_escanear_asocia_filas_a_la_lista(client, headers, ctx, monkeypatch, app):
    from servicios import ia
    with app.app_context():
        from models import CourseSubject
        from routes.grades import _alumnos_activos
        lista = _alumnos_activos(CourseSubject.query.get(ctx['cs']).course)
        n_ana = next(i for i, a in enumerate(lista, 1) if a.id == ctx['a1'])
    falso = _ClienteFalso('```json\n' + json.dumps({
        'filas': [{'numero': n_ana, 'nombre_leido': 'Aguire A.', 'notas': ['55', None, 9, 6.1]},
                  {'numero': None, 'nombre_leido': 'Borroso', 'notas': [5]}],
        'dudosas': [{'numero': n_ana, 'columna': 4, 'motivo': 'poco claro'}],
        'observaciones': 'ok'}) + '\n```')
    monkeypatch.setattr(ia, 'cliente', lambda: falso)
    r = client.post('/api/grades/escanear', json={'course_subject_id': ctx['cs'], 'image': 'AAAA'},
                    headers=headers['profesor'])
    assert r.status_code == 200, r.get_data(as_text=True)
    d = r.get_json()
    assert 'Aguirre, Ana' in falso.prompt
    assert d['filas'][0]['student_id'] == ctx['a1']
    assert d['filas'][0]['notas'] == [5.5, None, None, 6.1]   # el 9 no es nota
    assert d['filas'][1]['student_id'] is None
    assert d['dudosas'][0] == {'student_id': ctx['a1'], 'columna': 4, 'motivo': 'poco claro'}


def test_escanear_sin_ia_configurada(client, headers, ctx, monkeypatch):
    from servicios import ia
    monkeypatch.setattr(ia, 'cliente', lambda: None)
    r = client.post('/api/grades/escanear', json={'course_subject_id': ctx['cs'], 'image': 'AAAA'},
                    headers=headers['profesor'])
    assert r.status_code == 503
