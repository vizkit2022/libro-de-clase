"""Comprobante de matrícula: una hoja horizontal con comprobante + encuesta de religión."""
import re
from datetime import date

import pytest

from conftest import create_user

pytest.importorskip('reportlab')


@pytest.fixture(scope='module')
def alumno(app, ids):
    from models import (db, Enrollment, Course, StudentProfile, StudentFamilyMember,
                        StudentAuthorization, AuthorizationTemplate, ensure_authorization_templates)
    sid = create_user(app, first_name='Antonella Solange', last_name='Aguilera Barrera')
    with app.app_context():
        c = Course.query.get(ids['course'])
        db.session.add(Enrollment(student_id=sid, course_id=c.id, year=c.year, is_active=True,
                                  enrollment_date=date(2026, 1, 15)))
        db.session.add(StudentProfile(student_id=sid, religion='Católica', matricula_number='784'))
        db.session.add(StudentFamilyMember(student_id=sid, first_name='Carolina',
                                           last_name='Barrera', relationship='Madre',
                                           guardian_role='titular'))
        ensure_authorization_templates(c.school_id)
        t = AuthorizationTemplate.query.filter_by(school_id=c.school_id, key='religion').first()
        if t:
            db.session.add(StudentAuthorization(student_id=sid, template_id=t.id,
                                                title=t.title, status='autorizado'))
        db.session.commit()
    return sid


def test_una_hoja_horizontal(client, headers, alumno):
    r = client.get(f'/api/matricula/alumnos/{alumno}/comprobante.pdf', headers=headers['admin'])
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    pdf = r.data
    assert pdf.startswith(b'%PDF')
    assert len(re.findall(rb'/Type\s*/Page[^s]', pdf)) == 1
    caja = re.search(rb'/MediaBox\s*\[\s*0 0 ([\d.]+) ([\d.]+)', pdf)
    assert float(caja.group(1)) > float(caja.group(2))   # más ancha que alta


def test_opcion_de_religion_desde_la_ficha():
    from servicios.ficha_matricula_pdf import _opcion_religion
    assert _opcion_religion('autorizado', 'Católica') == 'catolica'
    assert _opcion_religion('autorizado', 'Evangélica') == 'evangelica'
    assert _opcion_religion('autorizado', 'Judía') == 'otra'
    assert _opcion_religion('rechazado', 'Católica') == 'ninguna'
    assert _opcion_religion('', None) is None
