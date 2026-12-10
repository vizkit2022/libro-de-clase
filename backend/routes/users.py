from flask import Blueprint, request, jsonify, Response
from flask_jwt_extended import jwt_required, get_jwt
from models import db, User, School, StudentGuardian, Course, CourseSubject, Enrollment
from sqlalchemy import or_
from functools import wraps
import base64
import re
from routes.access import current_claims, allowed_student_ids, can_view_student, forbidden, ensure_del_colegio

users_bp = Blueprint('users', __name__)

# Deliberadamente laxa: valida la forma, no la existencia. Una regla estricta
# rechaza correos institucionales perfectamente válidos.
EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')

# Lo que un colegio puede asignar. super_admin queda fuera a propósito: da acceso
# a todos los colegios y solo se crea desde el panel del super admin.
ROLES_DEL_COLEGIO = ('admin', 'directivo', 'profesor', 'apoderado', 'alumno')

def require_roles(*roles):
    def decorator(f):
        @wraps(f)
        def decorated(*args, **kwargs):
            claims = get_jwt()
            if claims.get('role') not in roles:
                return jsonify({'error': 'Sin permisos'}), 403
            return f(*args, **kwargs)
        return decorated
    return decorator

ROLES_DOCENTES = ('profesor', 'directivo', 'admin')


@users_bp.route('/', methods=['GET'])
@jwt_required()
def get_users():
    claims = get_jwt()
    school_id = claims.get('school_id')
    # Apoderados y alumnos no pueden listar usuarios del colegio
    if claims.get('role') in ('apoderado', 'alumno'):
        return forbidden()
    role_filter = request.args.get('role')
    query = User.query.filter_by(school_id=school_id)
    if role_filter == 'docentes':
        # Quienes pueden hacer clases o ser profesor jefe: directivos y administradores también
        query = query.filter(User.role.in_(ROLES_DOCENTES))
    elif role_filter:
        query = query.filter_by(role=role_filter)
    users = query.order_by(User.last_name).all()
    return jsonify([u.to_dict() for u in users]), 200

@users_bp.route('/<int:user_id>', methods=['GET'])
@jwt_required()
def get_user(user_id):
    claims = get_jwt()
    me = current_claims()
    school_id = claims.get('school_id')
    # Apoderado: solo él mismo o sus alumnos. Alumno: solo él mismo.
    allowed = allowed_student_ids(me)
    if allowed is not None and user_id != me['user_id'] and user_id not in allowed:
        return forbidden()
    user = User.query.filter_by(id=user_id, school_id=school_id).first_or_404()
    return jsonify(user.to_dict()), 200

@users_bp.route('/', methods=['POST'])
@jwt_required()
@require_roles('admin', 'directivo')
def create_user():
    claims = get_jwt()
    school_id = claims.get('school_id')
    data = request.get_json()

    if data.get('role', 'alumno') not in ROLES_DEL_COLEGIO:
        return jsonify({'error': 'Rol no válido'}), 400

    correo = (data.get('email') or '').strip().lower()
    if not correo:
        return jsonify({'error': 'El correo es obligatorio'}), 400
    if not EMAIL_RE.match(correo):
        return jsonify({'error': f'«{correo}» no parece un correo válido'}), 400
    if User.query.filter_by(email=correo).first():
        return jsonify({'error': f'El correo {correo} ya está registrado'}), 400

    user = User(
        school_id=school_id,
        email=correo,
        first_name=data['first_name'],
        last_name=data['last_name'],
        rut=data.get('rut'),
        phone=data.get('phone'),
        address=data.get('address'),
        gender=data.get('gender'),
        role=data.get('role', 'alumno'),
        is_active=data.get('is_active', True)
    )
    if data.get('birth_date'):
        from datetime import date
        user.birth_date = date.fromisoformat(data['birth_date'])
    user.set_password(data.get('password', 'Colegio2024!'))
    db.session.add(user)
    db.session.commit()
    return jsonify(user.to_dict()), 201

@users_bp.route('/<int:user_id>', methods=['PUT'])
@jwt_required()
def update_user(user_id):
    claims = get_jwt()
    school_id = claims.get('school_id')
    current_user_id = int(get_jwt()['sub'] if 'sub' in get_jwt() else 0)

    # Solo admin/directivo editan a otros. Apoderado/alumno: solo su propia contraseña/teléfono.
    if current_user_id != user_id and claims.get('role') not in ('admin', 'directivo'):
        return forbidden()

    user = User.query.filter_by(id=user_id, school_id=school_id).first_or_404()
    data = request.get_json()

    if claims.get('role') in ('apoderado', 'alumno'):
        editable = ['phone', 'avatar_url']
    else:
        editable = ['first_name', 'last_name', 'rut', 'phone', 'address', 'gender', 'avatar_url']
    for field in editable:
        if field in data:
            setattr(user, field, data[field])

    # El correo es la credencial de entrada, así que se trata aparte: hay que
    # normalizarlo, comprobar que no esté tomado y dejar que solo lo cambie
    # quien administra o la propia persona. Antes el formulario lo mostraba
    # editable y el backend lo ignoraba en silencio.
    if 'email' in data:
        nuevo = (data['email'] or '').strip().lower()
        if nuevo and nuevo != (user.email or '').lower():
            puede = (claims.get('role') in ('admin', 'directivo')
                     or current_user_id == user.id)
            if not puede:
                return jsonify({'error': 'No puedes cambiar el correo de otra '
                                         'persona'}), 403
            if not EMAIL_RE.match(nuevo):
                return jsonify({'error': f'«{nuevo}» no parece un correo válido'}), 400
            if len(nuevo) > 120:
                return jsonify({'error': 'El correo es demasiado largo '
                                         f'({len(nuevo)} de 120 caracteres)'}), 400
            tomado = User.query.filter(User.email == nuevo,
                                       User.id != user.id).first()
            if tomado:
                return jsonify({'error': f'El correo {nuevo} ya está en uso '
                                         'por otra persona'}), 400
            user.email = nuevo
            # El correo nuevo no está comprobado: si su dueño entra con Google, la
            # clave de esta cuenta no debe sobrevivir (ver routes/registro.py)
            user.email_verificado = False

    if 'birth_date' in data and data['birth_date'] and claims.get('role') in ('admin', 'directivo', 'profesor'):
        from datetime import date
        user.birth_date = date.fromisoformat(data['birth_date'])
    if 'role' in data and claims.get('role') in ['admin', 'directivo']:
        if data['role'] not in ROLES_DEL_COLEGIO:
            return jsonify({'error': 'Rol no válido'}), 400
        user.role = data['role']
    if 'is_active' in data and claims.get('role') in ['admin', 'directivo']:
        user.is_active = data['is_active']
    if 'password' in data and data['password']:
        user.set_password(data['password'])

    db.session.commit()
    return jsonify(user.to_dict()), 200

@users_bp.route('/<int:user_id>', methods=['DELETE'])
@jwt_required()
@require_roles('admin')
def delete_user(user_id):
    claims = get_jwt()
    school_id = claims.get('school_id')
    user = User.query.filter_by(id=user_id, school_id=school_id).first_or_404()
    user.is_active = False
    db.session.commit()
    return jsonify({'message': 'Usuario desactivado'}), 200

# ── Profesor ↔ Cursos ────────────────────────────────────────────────

@users_bp.route('/<int:user_id>/courses', methods=['GET'])
@jwt_required()
def get_teacher_courses(user_id):
    """Devuelve los cursos de un profesor: donde es profesor jefe + donde enseña asignaturas."""
    claims = get_jwt()
    school_id = claims.get('school_id')
    current_user_id = int(claims.get('sub', 0))
    current_role = claims.get('role')

    # El profesor solo puede ver sus propios cursos; admin/directivo pueden ver de cualquiera
    if current_role == 'profesor' and current_user_id != user_id:
        return jsonify({'error': 'Sin permisos'}), 403
    if current_role in ('apoderado', 'alumno'):
        return forbidden()

    # Cursos donde es profesor jefe O imparte asignaturas
    subject_course_ids = db.session.query(CourseSubject.course_id).filter_by(teacher_id=user_id).subquery()
    courses = Course.query.filter(
        Course.school_id == school_id,
        Course.is_active == True,
        or_(
            Course.head_teacher_id == user_id,
            Course.id.in_(subject_course_ids)
        )
    ).order_by(Course.level, Course.letter).all()

    result = []
    for c in courses:
        data = c.to_dict()
        data['is_head_teacher'] = (c.head_teacher_id == user_id)
        # Asignaturas que imparte este profesor en el curso
        my_subjects = [cs.to_dict() for cs in c.course_subjects if cs.teacher_id == user_id]
        data['my_subjects'] = my_subjects
        # Alumnos activos del curso
        data['students'] = [e.to_dict() for e in c.enrollments if e.is_active]
        result.append(data)
    return jsonify(result), 200


@users_bp.route('/<int:user_id>/set-head-teacher', methods=['POST'])
@jwt_required()
@require_roles('admin', 'directivo')
def set_head_teacher(user_id):
    """Marca o desmarca a un profesor como profesor jefe de un curso."""
    claims = get_jwt()
    school_id = claims.get('school_id')
    data = request.get_json()
    course_id = data.get('course_id')
    is_head = data.get('is_head_teacher', True)

    course = Course.query.filter_by(id=course_id, school_id=school_id).first_or_404()
    ensure_del_colegio(User, user_id, school_id)
    if is_head:
        course.head_teacher_id = user_id
    else:
        if course.head_teacher_id == user_id:
            course.head_teacher_id = None
    db.session.commit()
    return jsonify({'message': 'Actualizado', 'course': course.to_dict()}), 200


# ── Apoderado ↔ Alumnos ──────────────────────────────────────────────

@users_bp.route('/<int:user_id>/students', methods=['GET'])
@jwt_required()
def get_guardian_students(user_id):
    claims = get_jwt()
    school_id = claims.get('school_id')
    current_user_id = int(claims.get('sub', 0))
    current_role = claims.get('role')

    # El apoderado solo puede ver sus propios alumnos; el alumno no usa este endpoint
    if current_role == 'apoderado' and current_user_id != user_id:
        return jsonify({'error': 'Sin permisos'}), 403
    if current_role == 'alumno':
        return jsonify({'error': 'Sin permisos'}), 403

    relations = StudentGuardian.query.filter_by(guardian_id=user_id).all()
    students = []
    for r in relations:
        s = User.query.filter_by(id=r.student_id, school_id=school_id).first()
        if s:
            d = s.to_dict()
            d['relationship'] = r.relationship
            enr = Enrollment.query.filter_by(student_id=s.id, is_active=True).order_by(Enrollment.year.desc()).first()
            d['course_id'] = enr.course_id if enr else None
            d['course_name'] = enr.course.name if enr and enr.course else None
            students.append(d)
    return jsonify(students), 200

@users_bp.route('/<int:user_id>/students', methods=['POST'])
@jwt_required()
@require_roles('admin', 'directivo')
def set_guardian_students(user_id):
    """Reemplaza todos los alumnos asignados al apoderado."""
    claims = get_jwt()
    school_id = claims.get('school_id')
    data = request.get_json()
    student_ids = data.get('student_ids', [])

    # Verificar que el usuario es apoderado
    guardian = User.query.filter_by(id=user_id, school_id=school_id, role='apoderado').first_or_404()

    # Borrar relaciones anteriores
    StudentGuardian.query.filter_by(guardian_id=user_id).delete()

    # Crear nuevas relaciones
    for sid in student_ids:
        student = User.query.filter_by(id=sid, school_id=school_id, role='alumno').first()
        if student:
            rel = StudentGuardian(
                guardian_id=user_id,
                student_id=sid,
                relationship=data.get('relationship', 'apoderado')
            )
            db.session.add(rel)

    db.session.commit()
    return jsonify({'message': f'{len(student_ids)} alumno(s) asignado(s)'}), 200


# ── Foto de perfil ────────────────────────────────────────────────────────

@users_bp.route('/<int:user_id>/photo', methods=['GET'])
@jwt_required(locations=['headers', 'query_string'])
def get_user_photo(user_id):
    """Sirve la foto de perfil como imagen binaria.

    Requiere JWT (header Authorization o ?token=<jwt> para usar en <img src>).
    Solo usuarios del mismo colegio; apoderado/alumno solo su propia foto o la
    de sus alumnos vinculados.
    """
    claims = current_claims()
    user = User.query.filter_by(id=user_id).first()
    if not user or (claims['role'] != 'super_admin' and user.school_id != claims['school_id']):
        return jsonify({'error': 'Sin foto'}), 404
    if claims['role'] in ('apoderado', 'alumno') and user_id != claims['user_id'] \
            and not can_view_student(claims, user_id):
        return forbidden()
    if not user.photo:
        return jsonify({'error': 'Sin foto'}), 404

    try:
        # El photo viene como data URL: "data:image/jpeg;base64,/9j/..."
        if ',' in user.photo:
            header, b64data = user.photo.split(',', 1)
            # Extraer content-type: "data:image/jpeg;base64" → "image/jpeg"
            mime = header.replace('data:', '').replace(';base64', '')
        else:
            b64data = user.photo
            mime = 'image/jpeg'

        img_bytes = base64.b64decode(b64data)
        return Response(
            img_bytes,
            mimetype=mime,
            headers={
                'Cache-Control': 'private, max-age=3600',  # nunca en caches compartidos
                'Content-Length': str(len(img_bytes))
            }
        )
    except Exception:
        return jsonify({'error': 'Error al procesar foto'}), 500


@users_bp.route('/<int:user_id>/photo', methods=['PUT'])
@jwt_required()
def update_user_photo(user_id):
    """Actualiza la foto de perfil. Acepta base64 data URL."""
    claims = get_jwt()
    school_id = claims.get('school_id')
    current_user_id = int(claims.get('sub', 0))
    current_role = claims.get('role')

    # Solo admin/directivo puede cambiar foto de otros. Cualquiera puede cambiar la suya.
    if current_user_id != user_id and current_role not in ('admin', 'directivo'):
        return jsonify({'error': 'Sin permisos'}), 403

    user = User.query.filter_by(id=user_id, school_id=school_id).first_or_404()
    data = request.get_json()
    photo = data.get('photo')

    if photo is None:
        # Eliminar foto
        user.photo = None
    else:
        # Validar tamaño máximo (~2MB en base64 ≈ ~1.5MB de imagen)
        if len(photo) > 2_500_000:
            return jsonify({'error': 'La foto es demasiado grande (máx 2MB)'}), 400
        user.photo = photo

    db.session.commit()
    return jsonify({'message': 'Foto actualizada', 'has_photo': bool(user.photo)}), 200
