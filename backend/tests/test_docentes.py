"""Directivos y administradores también hacen clases: aparecen como docentes y pueden ser profesor jefe."""


def test_lista_docentes_incluye_admin_y_directivo(client, headers):
    r = client.get('/api/users/?role=docentes', headers=headers['admin'])
    assert r.status_code == 200
    roles = {u['role'] for u in r.get_json()}
    assert roles == {'profesor', 'directivo', 'admin'}


def test_filtro_profesor_sigue_igual(client, headers):
    r = client.get('/api/users/?role=profesor', headers=headers['admin'])
    assert {u['role'] for u in r.get_json()} == {'profesor'}


def test_directivo_puede_ser_profesor_jefe(client, headers, ids):
    docentes = client.get('/api/users/?role=docentes', headers=headers['admin']).get_json()
    directivo = next(u for u in docentes if u['role'] == 'directivo')
    r = client.put(f"/api/courses/{ids['course']}", headers=headers['admin'],
                   json={'head_teacher_id': directivo['id']})
    assert r.status_code == 200, r.get_data(as_text=True)
    cursos = client.get(f"/api/users/{directivo['id']}/courses", headers=headers['admin']).get_json()
    assert any(c['id'] == ids['course'] and c['is_head_teacher'] for c in cursos)
