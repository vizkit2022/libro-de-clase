"""Certificado de alumno regular: numeración correlativa y contenido del PDF."""
from datetime import date
import io

import pytest
from pypdf import PdfReader

from conftest import create_user

pytest.importorskip('reportlab')
OUT = '/private/tmp/claude-501/s/119775996705/scratchpad/certificado_alumno_regular.pdf'


@pytest.fixture(scope='module')
def alumno(app, ids):
    from models import db, Enrollment, Course, School, StudentProfile
    sid = create_user(app, first_name='Tomás Gabriel', last_name='Álvarez Gutiérrez')
    with app.app_context():
        c = Course.query.get(ids['course'])
        colegio = School.query.get(c.school_id)
        colegio.rector = colegio.rector or 'Elba Edis Peñailillo Pérez'
        colegio.rbd = colegio.rbd or '9901-5'
        db.session.add(Enrollment(student_id=sid, course_id=c.id, year=c.year, is_active=True,
                                  enrollment_date=date(2026, 1, 15)))
        db.session.add(StudentProfile(student_id=sid, matricula_number='257'))
        db.session.commit()
    return sid


def _emitir(sid, headers, client, **extra):
    datos = {'jornada': 'Tarde de 14:00 a 19:00 hrs.', 'ciudad': 'Maipú', 'year': 2026,
             'matricula': '257', **extra}
    return client.post(f'/api/students/{sid}/certificados/alumno-regular', headers=headers, json=datos)


def test_valida_datos_y_numera_correlativo(client, headers, alumno):
    h = headers['admin']
    assert _emitir(alumno, h, client, jornada='').status_code == 400
    assert _emitir(alumno, h, client, ciudad='').status_code == 400
    assert _emitir(alumno, h, client, year=1999).status_code == 404

    r1 = _emitir(alumno, h, client)
    assert r1.status_code == 200, r1.get_data(as_text=True)
    assert r1.headers['X-Certificado-Numero'] == '1/2026'
    assert r1.data.startswith(b'%PDF')
    open(OUT, 'wb').write(r1.data)
    texto = PdfReader(io.BytesIO(r1.data)).pages[0].extract_text()
    assert 'CERTIFICADO DE ALUMNO REGULAR' in texto and 'N° 1/2026' in texto
    assert 'R.B.D. 9901-5' in texto  # el encabezado usa el RBD, no el RUT del colegio
    assert 'TOMÁS GABRIEL ÁLVAREZ GUTIÉRREZ' in texto.upper()
    assert 'RUN' in texto and 'AÑO “A”' in texto.upper()

    r2 = _emitir(alumno, h, client)
    assert r2.headers['X-Certificado-Numero'] == '2/2026'


def test_solo_quien_edita_la_ficha(client, headers, alumno):
    assert _emitir(alumno, headers['profesor'], client).status_code == 403
