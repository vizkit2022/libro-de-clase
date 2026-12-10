from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required, get_jwt
from models import db, Grade, CourseSubject, Enrollment, User, Period
from sqlalchemy import func
from datetime import datetime, date
import re
from routes.access import (current_claims, allowed_student_ids, can_view_student, only_published, forbidden,
                           ensure_course_subject_open, ensure_course_open,
                           ensure_del_colegio, ensure_course_subject_del_colegio)

# Mismas reglas de visibilidad que el informe de personalidad (profesor: solo sus cursos)
from routes.personalidad import staff_required, _cursos_visibles, _matriculas, _estado

grades_bp = Blueprint('grades', __name__)

@grades_bp.route('/', methods=['GET'])
@jwt_required()
def get_grades():
    claims = get_jwt()
    me = current_claims()
    school_id = claims.get('school_id')
    student_id = request.args.get('student_id', type=int)
    course_subject_id = request.args.get('course_subject_id', type=int)
    period_id = request.args.get('period_id', type=int)

    query = Grade.query.join(User, Grade.student_id == User.id).filter(User.school_id == school_id)

    # Apoderado / alumno: solo sus alumnos y solo notas publicadas
    allowed = allowed_student_ids(me)
    if allowed is not None:
        if not allowed:
            return jsonify([]), 200
        query = query.filter(Grade.student_id.in_(allowed))
    if only_published(me):
        query = query.filter(Grade.is_published == True)

    if student_id:
        query = query.filter(Grade.student_id == student_id)
    if course_subject_id:
        query = query.filter(Grade.course_subject_id == course_subject_id)
    if period_id:
        query = query.filter(Grade.period_id == period_id)

    grades = query.order_by(Grade.created_at.desc()).all()
    return jsonify([g.to_dict() for g in grades]), 200

@grades_bp.route('/', methods=['POST'])
@jwt_required()
def create_grade():
    claims = get_jwt()
    if claims.get('role') not in ['admin', 'directivo', 'profesor']:
        return jsonify({'error': 'Sin permisos'}), 403
    data = request.get_json()
    creator_id = int(claims['sub'])
    sid = claims.get('school_id')
    ensure_del_colegio(User, data.get('student_id'), sid)
    ensure_course_subject_del_colegio(data.get('course_subject_id'), sid)
    ensure_del_colegio(Period, data.get('period_id'), sid)
    ensure_course_subject_open(data.get('course_subject_id'))

    grade = Grade(
        student_id=data['student_id'],
        course_subject_id=data['course_subject_id'],
        period_id=data['period_id'],
        value=float(data['value']),
        description=data.get('description'),
        grade_type=data.get('grade_type', 'nota'),
        created_by=creator_id
    )
    db.session.add(grade)
    db.session.commit()
    return jsonify(grade.to_dict()), 201

@grades_bp.route('/bulk', methods=['POST'])
@jwt_required()
def create_bulk_grades():
    """Calificar múltiples alumnos a la vez"""
    claims = get_jwt()
    if claims.get('role') not in ['admin', 'directivo', 'profesor']:
        return jsonify({'error': 'Sin permisos'}), 403
    data = request.get_json()
    creator_id = int(claims['sub'])
    grades_list = data.get('grades', [])
    sid = claims.get('school_id')
    ensure_course_subject_del_colegio(data.get('course_subject_id'), sid)
    ensure_del_colegio(Period, data.get('period_id'), sid)
    for g in grades_list:
        ensure_del_colegio(User, g.get('student_id'), sid)
    ensure_course_subject_open(data.get('course_subject_id'))
    created = []
    for g in grades_list:
        if g.get('value') is not None:
            published = bool(g.get('is_published', False))
            grade = Grade(
                student_id=g['student_id'],
                course_subject_id=data['course_subject_id'],
                period_id=data['period_id'],
                value=float(g['value']),
                description=g.get('description'),
                grade_type=data.get('grade_type', 'nota'),
                created_by=creator_id,
                is_published=published,
                published_at=datetime.utcnow() if published else None,
            )
            db.session.add(grade)
            created.append(grade)
    db.session.commit()
    return jsonify({'created': len(created), 'grades': [g.to_dict() for g in created]}), 201

def _nota_del_colegio(grade_id, school_id):
    return Grade.query.join(User, Grade.student_id == User.id).filter(
        Grade.id == grade_id, User.school_id == school_id).first_or_404()


@grades_bp.route('/<int:grade_id>', methods=['PUT'])
@jwt_required()
def update_grade(grade_id):
    claims = get_jwt()
    if claims.get('role') not in ['admin', 'directivo', 'profesor']:
        return jsonify({'error': 'Sin permisos'}), 403
    grade = _nota_del_colegio(grade_id, claims.get('school_id'))
    ensure_course_open(grade.course_subject.course if grade.course_subject else None)
    data = request.get_json()
    if 'value' in data:
        grade.value = float(data['value'])
    if 'description' in data:
        grade.description = data['description']
    if 'is_published' in data:
        grade.is_published = bool(data['is_published'])
        grade.published_at = datetime.utcnow() if grade.is_published else None
    db.session.commit()
    return jsonify(grade.to_dict()), 200

@grades_bp.route('/<int:grade_id>', methods=['DELETE'])
@jwt_required()
def delete_grade(grade_id):
    claims = get_jwt()
    if claims.get('role') not in ['admin', 'directivo', 'profesor']:
        return jsonify({'error': 'Sin permisos'}), 403
    grade = _nota_del_colegio(grade_id, claims.get('school_id'))
    ensure_course_open(grade.course_subject.course if grade.course_subject else None)
    db.session.delete(grade)
    db.session.commit()
    return jsonify({'message': 'Calificación eliminada'}), 200

@grades_bp.route('/summary/student/<int:student_id>', methods=['GET'])
@jwt_required()
def student_grade_summary(student_id):
    """Resumen de notas por asignatura para un alumno"""
    me = current_claims()
    if not can_view_student(me, student_id):
        return forbidden()
    if me['school_id']:
        ensure_del_colegio(User, student_id, me['school_id'])
    period_id = request.args.get('period_id', type=int)
    query = Grade.query.filter_by(student_id=student_id)
    if only_published(me):
        query = query.filter(Grade.is_published == True)
    if period_id:
        query = query.filter_by(period_id=period_id)
    grades = query.all()

    # Agrupar por asignatura
    by_subject = {}
    for g in grades:
        subj_name = g.course_subject.subject.name if g.course_subject and g.course_subject.subject else 'Sin asignatura'
        subj_id = g.course_subject.subject_id if g.course_subject else 0
        if subj_id not in by_subject:
            by_subject[subj_id] = {'subject_name': subj_name, 'grades': [], 'average': 0}
        by_subject[subj_id]['grades'].append(g.to_dict())

    for subj_id, data in by_subject.items():
        values = [g['value'] for g in data['grades'] if g['value'] is not None]
        data['average'] = round(sum(values) / len(values), 1) if values else 0
        data['count'] = len(values)

    return jsonify(list(by_subject.values())), 200


# ── Publicación de notas ─────────────────────────────────────────────
# Las notas recién ingresadas quedan como "no publicadas": solo las ve el equipo
# docente. Cuando el profesor publica, pasan a ser visibles para apoderados y alumnos.

def _ensure_grades_open(grades):
    """409 si alguna de las notas pertenece a un curso de un año cerrado."""
    vistos = set()
    for g in grades:
        cs = g.course_subject
        if cs and cs.course_id not in vistos:
            vistos.add(cs.course_id)
            ensure_course_open(cs.course)


def _publish_query(data, school_id):
    """Construye la consulta de notas a (des)publicar según los filtros recibidos."""
    q = Grade.query.join(User, Grade.student_id == User.id).filter(User.school_id == school_id)
    grade_ids = data.get('grade_ids')
    if grade_ids:
        return q.filter(Grade.id.in_([int(g) for g in grade_ids]))
    has_filter = False
    for key, col in (('course_subject_id', Grade.course_subject_id),
                     ('period_id', Grade.period_id),
                     ('student_id', Grade.student_id)):
        if data.get(key):
            q = q.filter(col == int(data[key]))
            has_filter = True
    return q if has_filter else None


@grades_bp.route('/publish', methods=['POST'])
@jwt_required()
def publish_grades():
    """Publica notas. Body: { grade_ids: [...] } o { course_subject_id, period_id, student_id } (cualquier combinación)."""
    claims = get_jwt()
    if claims.get('role') not in ['admin', 'directivo', 'profesor']:
        return forbidden()
    data = request.get_json() or {}
    q = _publish_query(data, claims.get('school_id'))
    if q is None:
        return jsonify({'error': 'Indica grade_ids o algún filtro (course_subject_id, period_id, student_id)'}), 400
    now = datetime.utcnow()
    count = 0
    pendientes = q.filter(Grade.is_published == False).all()
    _ensure_grades_open(pendientes)
    for g in pendientes:
        g.is_published = True
        g.published_at = now
        count += 1
    db.session.commit()
    return jsonify({'published': count}), 200


@grades_bp.route('/unpublish', methods=['POST'])
@jwt_required()
def unpublish_grades():
    """Retira la publicación de notas (mismos filtros que /publish)."""
    claims = get_jwt()
    if claims.get('role') not in ['admin', 'directivo', 'profesor']:
        return forbidden()
    data = request.get_json() or {}
    q = _publish_query(data, claims.get('school_id'))
    if q is None:
        return jsonify({'error': 'Indica grade_ids o algún filtro (course_subject_id, period_id, student_id)'}), 400
    count = 0
    publicadas = q.filter(Grade.is_published == True).all()
    _ensure_grades_open(publicadas)
    for g in publicadas:
        g.is_published = False
        g.published_at = None
        count += 1
    db.session.commit()
    return jsonify({'unpublished': count}), 200


# ── Resumen de notas por curso y alumno (mapa del colegio) ───────────────

def nota_a_puntaje(nota):
    """Lleva una nota chilena (1,0 a 7,0) a 0-100, con el 4,0 en 50 y el 7,0
    en 100, para sumarla con los demás criterios del mapa del colegio."""
    if nota is None:
        return None
    n = max(1.0, min(7.0, nota))
    p = (n - 1) / 3 * 50 if n < 4 else 50 + (n - 4) / 3 * 50
    return round(p)


def _promedio(vs):
    vs = [v for v in vs if v is not None]
    return sum(vs) / len(vs) if vs else None


@grades_bp.route('/resumen', methods=['GET'])
@jwt_required()
@staff_required
def resumen_notas():
    """Promedio de notas del año por curso y por alumno.

    El promedio del alumno es el de sus promedios por asignatura; el del
    curso, el de sus alumnos con notas. Cada uno va como nota (1-7) y como
    puntaje 0-100 (ver nota_a_puntaje)."""
    year = request.args.get('year', date.today().year, type=int)
    cursos = _cursos_visibles(year)
    ids = [c.id for c in cursos]
    filas = []
    nombre_asig = {}
    if ids:
        filas = db.session.query(Grade.student_id, CourseSubject.course_id,
                                 CourseSubject.id, Grade.value)\
            .join(CourseSubject, Grade.course_subject_id == CourseSubject.id)\
            .filter(CourseSubject.course_id.in_(ids)).all()
        nombre_asig = {cs.id: (cs.subject.name if cs.subject else 'Asignatura')
                       for cs in CourseSubject.query.filter(CourseSubject.course_id.in_(ids)).all()}
    # {(curso, alumno): {asignatura: [notas]}}
    notas = {}
    for st, cid, csid, valor in filas:
        if valor is None or not 1 <= valor <= 7:
            continue
        notas.setdefault((cid, st), {}).setdefault(csid, []).append(valor)

    out = []
    for c in cursos:
        alumnos = []
        for m in _matriculas(c):
            if _estado(m) != 'activo':
                continue
            por_asig = notas.get((c.id, m.student_id), {})
            prom = _promedio([_promedio(vs) for vs in por_asig.values()])
            alumnos.append({
                'id': m.student_id, 'nombre': m.student.first_name,
                'apellido': m.student.last_name,
                'nota': round(prom, 1) if prom is not None else None,
                'puntaje': nota_a_puntaje(prom),
                # Promedio por asignatura, de la más baja a la más alta
                'asignaturas': sorted(
                    ({'nombre': nombre_asig.get(csid, 'Asignatura'),
                      'nota': round(_promedio(vs), 1), 'notas': len(vs)}
                     for csid, vs in por_asig.items()), key=lambda x: x['nota']),
            })
        prom_c = _promedio([a['nota'] for a in alumnos])
        out.append({
            'id': c.id, 'nombre': c.name,
            'nota': round(prom_c, 1) if prom_c is not None else None,
            'puntaje': nota_a_puntaje(prom_c),
            'evaluados': sum(1 for a in alumnos if a['nota'] is not None),
            'alumnos': alumnos,
        })
    return jsonify({'year': year, 'cursos': out}), 200


# ── Grilla de notas (ingreso tipo planilla) ──────────────────────────────
# Cada nota vive en una columna fija (N1, N2…) por alumno, asignatura y
# período. La grilla se guarda celda a celda: lo que no se envía no se toca.

MAX_COLUMNAS = 30


# Conceptuales y formativas: se registran tal cual y no entran en promedios.
CONCEPTOS = {
    'MB': 'Muy Bueno', 'B': 'Bueno', 'S': 'Suficiente', 'I': 'Insuficiente',
    'OL': 'Objetivo Logrado', 'OD': 'Objetivo en Desarrollo',
    'ONL': 'Objetivo no Logrado', 'NO': 'No Observado',
}


def leer_nota(valor):
    """Interpreta lo que escribe el profesor: «55» → 5.5, «6,5» → 6.5, «7» → 7.0,
    «mb» → 'MB'.

    Devuelve None si la celda va vacía, un float si es nota, el código si es un
    concepto, y lanza ValueError si no es ni nota de 1,0 a 7,0 ni concepto."""
    if valor is None:
        return None
    if isinstance(valor, (int, float)):
        n = float(valor)
    else:
        t = str(valor).strip().replace(',', '.')
        if t == '':
            return None
        if t.upper() in CONCEPTOS:
            return t.upper()
        if t.isdigit() and len(t) == 2:      # «55» = 5,5 (así se escribe rápido)
            t = t[0] + '.' + t[1]
        n = float(t)
    n = round(n, 1)
    if not 1.0 <= n <= 7.0:
        raise ValueError('fuera de rango')
    return n


def _staff(claims):
    return claims.get('role') in ('admin', 'directivo', 'profesor')


def _alumnos_activos(course):
    filas = [e for e in course.enrollments if e.is_active and e.student]
    filas.sort(key=lambda e: ((e.student.last_name or '').lower(),
                              (e.student.first_name or '').lower()))
    return [e.student for e in filas]


def _contexto_grilla(claims, course_subject_id, period_id):
    sid = claims.get('school_id')
    cs = ensure_course_subject_del_colegio(course_subject_id, sid)
    if cs is None:
        return None, None
    ensure_del_colegio(Period, period_id, sid)
    return cs, int(period_id)


def _columna_de_descripcion(desc):
    m = re.match(r'Nota (\d+)\b', desc or '')
    k = int(m.group(1)) if m else None
    return k if k and 1 <= k <= MAX_COLUMNAS else None


def _grilla(cs, period_id):
    notas = Grade.query.filter_by(course_subject_id=cs.id, period_id=period_id)\
        .order_by(Grade.id).all()
    cambio = False
    # Las importadas traen «Nota k» en la descripción: esa es su columna,
    # aunque al alumno le falten notas anteriores.
    usadas_desc = {}
    for g in notas:
        k = _columna_de_descripcion(g.description) if not g.columna else None
        if k and k not in usadas_desc.setdefault(g.student_id, set()):
            g.columna = k
            usadas_desc[g.student_id].add(k)
            cambio = True
    # Las demás sin columna (anteriores a la grilla) toman la primera libre
    # de su alumno, en el orden en que se ingresaron.
    ocupadas = {}
    for g in notas:
        if g.columna:
            ocupadas.setdefault(g.student_id, set()).add(g.columna)
    for g in notas:
        if not g.columna:
            usadas = ocupadas.setdefault(g.student_id, set())
            c = 1
            while c in usadas:
                c += 1
            g.columna = c
            usadas.add(c)
            cambio = True
    if cambio:
        db.session.commit()

    por_alumno = {}
    for g in notas:
        por_alumno.setdefault(g.student_id, {})[str(g.columna)] = {
            'id': g.id, 'valor': g.concepto or g.value, 'publicada': bool(g.is_published)}
    columnas = max([g.columna for g in notas] or [0])
    curso = cs.course
    return {
        'course_subject_id': cs.id, 'period_id': period_id,
        'curso': curso.name if curso else None,
        'asignatura': cs.subject.name if cs.subject else None,
        'columnas': columnas,
        'alumnos': [{
            'id': a.id, 'nombre': a.first_name, 'apellido': a.last_name,
            'notas': por_alumno.get(a.id, {}),
        } for a in _alumnos_activos(curso)] if curso else [],
    }


@grades_bp.route('/grilla', methods=['GET'])
@jwt_required()
def ver_grilla():
    claims = get_jwt()
    if not _staff(claims):
        return forbidden()
    cs, period_id = _contexto_grilla(claims, request.args.get('course_subject_id', type=int),
                                     request.args.get('period_id', type=int))
    if cs is None or not period_id:
        return jsonify({'error': 'Indica asignatura y período'}), 400
    return jsonify(_grilla(cs, period_id)), 200


@grades_bp.route('/grilla', methods=['PUT'])
@jwt_required()
def guardar_grilla():
    """Body: { course_subject_id, period_id, celdas: [{student_id, columna, valor}] }.
    valor vacío o null borra la nota de esa celda."""
    claims = get_jwt()
    if not _staff(claims):
        return forbidden()
    data = request.get_json() or {}
    cs, period_id = _contexto_grilla(claims, data.get('course_subject_id'), data.get('period_id'))
    if cs is None or not period_id:
        return jsonify({'error': 'Indica asignatura y período'}), 400
    ensure_course_open(cs.course)

    alumnos = {a.id for a in _alumnos_activos(cs.course)}
    celdas = []
    errores = []
    for c in data.get('celdas') or []:
        try:
            st = int(c.get('student_id'))
            col = int(c.get('columna'))
        except (TypeError, ValueError):
            errores.append({'celda': c, 'error': 'Celda inválida'})
            continue
        if st not in alumnos:
            errores.append({'celda': c, 'error': 'El alumno no está en el curso'})
            continue
        if not 1 <= col <= MAX_COLUMNAS:
            errores.append({'celda': c, 'error': f'Máximo {MAX_COLUMNAS} notas'})
            continue
        try:
            valor = leer_nota(c.get('valor'))
        except ValueError:
            errores.append({'celda': c, 'error': 'La nota debe ir de 1,0 a 7,0 o ser un concepto '
                                                 '(MB, B, S, I, OL, OD, ONL, NO)'})
            continue
        celdas.append((st, col, valor))
    if errores:
        return jsonify({'error': 'Hay notas que no se pueden guardar', 'detalle': errores}), 400

    _grilla(cs, period_id)   # asegura que las notas antiguas tengan columna
    existentes = {(g.student_id, g.columna): g for g in
                  Grade.query.filter_by(course_subject_id=cs.id, period_id=period_id).all()}
    autor = int(claims['sub'])
    for st, col, valor in celdas:
        g = existentes.get((st, col))
        if valor is None:
            if g is not None:
                db.session.delete(g)
                existentes.pop((st, col))
        else:
            nota, concepto = (None, valor) if isinstance(valor, str) else (valor, None)
            if g is None:
                g = Grade(student_id=st, course_subject_id=cs.id, period_id=period_id,
                          value=nota, concepto=concepto, columna=col, grade_type='nota',
                          created_by=autor)
                db.session.add(g)
                existentes[(st, col)] = g
            elif (g.value, g.concepto) != (nota, concepto):
                g.value, g.concepto = nota, concepto
    db.session.commit()
    return jsonify(_grilla(cs, period_id)), 200


_PROMPT_ESCANEO = """Esta es una foto de la hoja de notas de un libro de clases de un colegio chileno.
Asignatura: {asignatura}. Curso: {curso}.

Esta es la lista oficial de alumnos del curso, numerada:
{lista}

Lee la tabla de calificaciones de la foto. Para cada fila con notas, identifica a
qué alumno de la lista corresponde (por nombre o por número de lista; los
apellidos pueden venir abreviados o con faltas de ortografía) y transcribe sus
notas en el mismo orden de columnas en que aparecen (de izquierda a derecha).

Reglas:
- Las notas van de 1,0 a 7,0. Si ves «55» o «5 5» es 5,5. Si ves «7» es 7,0.
- Una celda vacía, tachada o ilegible va como null para conservar la posición.
- No inventes notas. Si no estás seguro de una, ponla igual y agrégala a "dudosas".
- No incluyas promedios ni columnas de promedio final.

Responde SOLO con JSON válido con esta forma:
{{
  "filas": [
    {{"numero": 1, "nombre_leido": "texto del nombre como aparece", "notas": [5.5, 6.0, null, 4.2]}}
  ],
  "dudosas": [{{"numero": 1, "columna": 3, "motivo": "el número es poco claro"}}],
  "observaciones": "comentarios sobre la foto o la lectura"
}}
Si una fila no calza con nadie de la lista, pon "numero": null."""


@grades_bp.route('/escanear', methods=['POST'])
@jwt_required()
def escanear_notas():
    """Lee con IA una foto de la hoja de notas y devuelve una propuesta por
    alumno. No guarda nada: el profesor la revisa y la pasa a la grilla."""
    from servicios import ia
    import json as _json

    claims = get_jwt()
    if not _staff(claims):
        return forbidden()
    data = request.get_json() or {}
    cs = ensure_course_subject_del_colegio(data.get('course_subject_id'), claims.get('school_id'))
    if cs is None:
        return jsonify({'error': 'Indica la asignatura'}), 400
    imagen = data.get('image')
    tipo = (data.get('image_type') or 'jpeg').lower()
    if tipo not in ('jpeg', 'png', 'webp', 'gif'):
        tipo = 'jpeg'
    if not imagen:
        return jsonify({'error': 'Falta la foto'}), 400

    client = ia.cliente()
    if client is None:
        return jsonify({'error': 'La lectura con IA no está configurada en el servidor '
                                 '(falta ANTHROPIC_API_KEY).'}), 503

    alumnos = _alumnos_activos(cs.course)
    lista = '\n'.join(f'{i}. {a.last_name}, {a.first_name}' for i, a in enumerate(alumnos, 1))
    prompt = _PROMPT_ESCANEO.format(
        asignatura=cs.subject.name if cs.subject else '—',
        curso=cs.course.name if cs.course else '—', lista=lista or '(sin alumnos)')
    try:
        r = client.messages.create(
            model=ia.modelo_vision(), max_tokens=4096,
            messages=[{'role': 'user', 'content': [
                {'type': 'image', 'source': {'type': 'base64',
                                             'media_type': f'image/{tipo}', 'data': imagen}},
                {'type': 'text', 'text': prompt}]}])
        leido = _json.loads(ia.limpiar_json(r.content[0].text))
    except (ValueError, KeyError, IndexError, TypeError):
        return jsonify({'error': 'No se pudo leer la hoja. Prueba con una foto más nítida, '
                                 'derecha y con buena luz.'}), 422
    except Exception as e:
        return jsonify({'error': ia.explicar_error(e)}), 502

    filas = []
    for f in leido.get('filas') or []:
        try:
            num = int(f.get('numero')) if f.get('numero') is not None else None
        except (TypeError, ValueError):
            num = None
        alumno = alumnos[num - 1] if num and 1 <= num <= len(alumnos) else None
        notas = []
        for v in (f.get('notas') or [])[:MAX_COLUMNAS]:
            try:
                notas.append(leer_nota(v))
            except (ValueError, TypeError):
                notas.append(None)
        filas.append({'student_id': alumno.id if alumno else None,
                      'nombre_leido': str(f.get('nombre_leido') or '')[:120],
                      'numero': num, 'notas': notas})
    dudosas = []
    for d in leido.get('dudosas') or []:
        try:
            num = int(d.get('numero'))
            alumno = alumnos[num - 1] if 1 <= num <= len(alumnos) else None
            dudosas.append({'student_id': alumno.id if alumno else None,
                            'columna': int(d.get('columna')),
                            'motivo': str(d.get('motivo') or '')[:200]})
        except (TypeError, ValueError, AttributeError):
            continue
    return jsonify({'filas': filas, 'dudosas': dudosas,
                    'observaciones': str(leido.get('observaciones') or '')[:500]}), 200
