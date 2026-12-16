from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime

db = SQLAlchemy()

# Roles que cuentan para el cobro: el plan se calcula sobre quienes
# administran, no sobre la matrícula. Alumnos y apoderados no suman.
ROLES_FACTURABLES = ('admin', 'directivo', 'profesor')

# Hash que ninguna clave puede satisfacer: check_password_hash devuelve False
# porque no tiene el formato método$sal$hash. Para cuentas que entran con Google,
# datos de ejemplo y personas importadas que aún no tienen acceso.
CLAVE_INUTILIZABLE = '!'


class School(db.Model):
    __tablename__ = 'schools'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    rut = db.Column(db.String(20), unique=True)
    address = db.Column(db.String(300))
    phone = db.Column(db.String(50))   # 20 se queda corto con prefijo y anexo
    email = db.Column(db.String(100))
    website = db.Column(db.String(200))
    rector = db.Column(db.String(200))
    # Bajada institucional: sostenedor, congregación o red a la que pertenece.
    # Sale bajo el nombre del colegio en los informes.
    subtitulo = db.Column(db.String(200))
    # Rol Base de Datos (RBD) del establecimiento y resolución de reconocimiento oficial.
    # La resolución sale en el certificado anual de estudio.
    rbd = db.Column(db.String(20))
    resolucion = db.Column(db.String(200))
    logo_url = db.Column(db.Text)   # data URL base64: no cabe en VARCHAR
    primary_color = db.Column(db.String(7), default='#2563EB')
    secondary_color = db.Column(db.String(7), default='#1E40AF')
    accent_color = db.Column(db.String(7), default='#3B82F6')
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    # Plan: free | paid
    plan = db.Column(db.String(20), default='free')
    # Estado del plan: active | inactive | trial | expired
    plan_status = db.Column(db.String(20), default='active')
    subscription_expires_at = db.Column(db.DateTime, nullable=True)
    # Plan comercial que define el super admin. Se cobra con una suscripción
    # de Mercado Pago (un preapproval_plan por colegio) que empieza a cobrar
    # cuando termina la prueba.
    plan_nombre = db.Column(db.String(100))
    plan_monto = db.Column(db.Integer)                 # CLP por período
    plan_uf = db.Column(db.Float)                      # UF del tramo, si viene de uno
    plan_automatico = db.Column(db.Boolean, default=False)   # el tramo sigue a sus usuarios
    plan_frecuencia = db.Column(db.String(10))         # mensual | anual
    trial_ends_at = db.Column(db.Date)                 # último día de prueba
    mp_plan_id = db.Column(db.String(64))
    mp_init_point = db.Column(db.Text)

    # Puesta en marcha. El avance de cada paso se calcula mirando los datos
    # reales (si hay cursos, si hay asignaturas...), así que acá solo se
    # guarda lo que no se puede deducir: qué año se está configurando y
    # cuándo el colegio dio el proceso por cerrado.
    onboarding_year = db.Column(db.Integer)
    onboarding_cerrado_at = db.Column(db.DateTime)

    # Autoregistro. NULL = colegio creado por el super admin: nunca se le aplica
    # el bloqueo por prueba vencida.
    origen = db.Column(db.String(20))                  # NULL | autoregistro
    tiene_demo = db.Column(db.Boolean, default=False)  # hay datos de ejemplo cargados
    comuna = db.Column(db.String(100))
    tipo_establecimiento = db.Column(db.String(50))
    cantidad_alumnos_aprox = db.Column(db.Integer)

    users = db.relationship('User', backref='school', lazy=True)
    courses = db.relationship('Course', backref='school', lazy=True)
    periods = db.relationship('Period', backref='school', lazy=True)
    subjects = db.relationship('Subject', backref='school', lazy=True)
    subscriptions = db.relationship('Subscription', backref='school', lazy=True)

    def contar_facturables(self):
        """Docentes y administradores activos: la base del plan."""
        return sum(1 for u in (self.users or [])
                   if u.role in ROLES_FACTURABLES and u.is_active)

    def contar_por_rol(self):
        conteo = {}
        for u in (self.users or []):
            if u.is_active:
                conteo[u.role] = conteo.get(u.role, 0) + 1
        return conteo

    def to_dict(self):
        return {
            'id': self.id, 'name': self.name, 'rut': self.rut,
            'address': self.address, 'phone': self.phone, 'email': self.email,
            'website': self.website, 'rector': self.rector,
            'subtitulo': self.subtitulo,
            'rbd': self.rbd, 'resolucion': self.resolucion,
            'logo_url': self.logo_url, 'primary_color': self.primary_color,
            'secondary_color': self.secondary_color, 'accent_color': self.accent_color,
            'is_active': self.is_active,
            'plan': self.plan, 'plan_status': self.plan_status,
            'subscription_expires_at': self.subscription_expires_at.isoformat() if self.subscription_expires_at else None,
            'plan_nombre': self.plan_nombre, 'plan_monto': self.plan_monto,
            'plan_uf': self.plan_uf, 'plan_automatico': bool(self.plan_automatico),
            'plan_frecuencia': self.plan_frecuencia,
            'trial_ends_at': self.trial_ends_at.isoformat() if self.trial_ends_at else None,
            'mp_plan_id': self.mp_plan_id,
            'user_count': self.contar_facturables(),
            'usuarios_por_rol': self.contar_por_rol(),
            'onboarding_year': self.onboarding_year,
            'onboarding_cerrado_at': (self.onboarding_cerrado_at.isoformat()
                                      if self.onboarding_cerrado_at else None),
            'origen': self.origen, 'tiene_demo': bool(self.tiene_demo),
            'comuna': self.comuna, 'tipo_establecimiento': self.tipo_establecimiento,
            'cantidad_alumnos_aprox': self.cantidad_alumnos_aprox,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }


class User(db.Model):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True)
    # nullable=True para que super_admin no necesite school
    school_id = db.Column(db.Integer, db.ForeignKey('schools.id'), nullable=True)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)
    first_name = db.Column(db.String(100), nullable=False)
    last_name = db.Column(db.String(100), nullable=False)
    rut = db.Column(db.String(20))
    phone = db.Column(db.String(50))   # 20 se queda corto con prefijo y anexo
    address = db.Column(db.String(300))
    birth_date = db.Column(db.Date)
    gender = db.Column(db.String(10))
    avatar_url = db.Column(db.String(500))
    photo = db.Column(db.Text)         # base64 data URL de la foto de perfil
    # Roles: super_admin, admin, directivo, profesor, apoderado, alumno
    role = db.Column(db.String(20), nullable=False, default='alumno')
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    last_login = db.Column(db.DateTime)
    # Clave temporal entregada por el asistente de puesta en marcha. Mientras
    # esté en True, la plataforma le pide a la persona que la cambie.
    debe_cambiar_clave = db.Column(db.Boolean, default=False)
    # Cuándo se le generó la última clave para entregar. No guardamos la clave
    # en sí: si el colegio la pierde, se genera otra.
    clave_entregada_at = db.Column(db.DateTime)
    # Registro propio. origen_registro NULL = cuenta creada por el colegio o el
    # super admin; password | google = se registró sola.
    email_verificado = db.Column(db.Boolean, default=False)
    google_sub = db.Column(db.String(255), unique=True, index=True)
    origen_registro = db.Column(db.String(20))

    def set_password(self, password):
        self.password_hash = generate_password_hash(password, method='pbkdf2:sha256')

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def to_dict(self):
        return {
            'id': self.id, 'school_id': self.school_id,
            'email': self.email, 'first_name': self.first_name,
            'last_name': self.last_name, 'full_name': f"{self.first_name} {self.last_name}",
            'rut': self.rut, 'phone': self.phone, 'address': self.address,
            'birth_date': self.birth_date.isoformat() if self.birth_date else None,
            'gender': self.gender, 'avatar_url': self.avatar_url,
            'has_photo': bool(self.photo),
            'role': self.role, 'is_active': self.is_active,
            'debe_cambiar_clave': bool(self.debe_cambiar_clave),
            'clave_entregada_at': (self.clave_entregada_at.isoformat()
                                   if self.clave_entregada_at else None),
            'email_verificado': bool(self.email_verificado),
            'origen_registro': self.origen_registro,
            'created_at': self.created_at.isoformat() if self.created_at else None
        }


class Period(db.Model):
    __tablename__ = 'periods'
    id = db.Column(db.Integer, primary_key=True)
    school_id = db.Column(db.Integer, db.ForeignKey('schools.id'), nullable=False)
    name = db.Column(db.String(100), nullable=False)
    # Tipos: anual, semestral, trimestral, mensual
    period_type = db.Column(db.String(20), nullable=False)
    year = db.Column(db.Integer, nullable=False)
    number = db.Column(db.Integer, default=1)
    start_date = db.Column(db.Date)
    end_date = db.Column(db.Date)
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {
            'id': self.id, 'school_id': self.school_id, 'name': self.name,
            'period_type': self.period_type, 'year': self.year, 'number': self.number,
            'start_date': self.start_date.isoformat() if self.start_date else None,
            'end_date': self.end_date.isoformat() if self.end_date else None,
            'is_active': self.is_active
        }


class Subject(db.Model):
    __tablename__ = 'subjects'
    id = db.Column(db.Integer, primary_key=True)
    school_id = db.Column(db.Integer, db.ForeignKey('schools.id'), nullable=False)
    name = db.Column(db.String(200), nullable=False)
    code = db.Column(db.String(20))
    ministry_code = db.Column(db.String(20))
    description = db.Column(db.Text)
    color = db.Column(db.String(7), default='#6366F1')
    is_active = db.Column(db.Boolean, default=True)

    def to_dict(self):
        return {
            'id': self.id, 'school_id': self.school_id, 'name': self.name,
            'code': self.code, 'ministry_code': self.ministry_code,
            'description': self.description, 'color': self.color, 'is_active': self.is_active
        }


class Course(db.Model):
    __tablename__ = 'courses'
    id = db.Column(db.Integer, primary_key=True)
    school_id = db.Column(db.Integer, db.ForeignKey('schools.id'), nullable=False)
    name = db.Column(db.String(100), nullable=False)
    level = db.Column(db.String(50))
    letter = db.Column(db.String(5))
    year = db.Column(db.Integer)
    head_teacher_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    description = db.Column(db.Text)
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    head_teacher = db.relationship('User', foreign_keys=[head_teacher_id])
    enrollments = db.relationship('Enrollment', backref='course', lazy=True)
    course_subjects = db.relationship('CourseSubject', backref='course', lazy=True)

    def to_dict(self):
        return {
            'id': self.id, 'school_id': self.school_id, 'name': self.name,
            'level': self.level, 'letter': self.letter, 'year': self.year,
            'head_teacher_id': self.head_teacher_id,
            'head_teacher': self.head_teacher.to_dict() if self.head_teacher else None,
            'description': self.description, 'is_active': self.is_active,
            'student_count': len(self.enrollments)
        }


class Enrollment(db.Model):
    __tablename__ = 'enrollments'
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    course_id = db.Column(db.Integer, db.ForeignKey('courses.id'), nullable=False)
    year = db.Column(db.Integer)
    is_active = db.Column(db.Boolean, default=True)
    enrolled_at = db.Column(db.DateTime, default=datetime.utcnow)
    # Estado de la matrícula. Invariante: is_active == (status == 'activo').
    # activo | por_confirmar | retirado | trasladado | no_continua | egresado
    status = db.Column(db.String(20), default='activo')
    enrollment_date = db.Column(db.Date)          # fecha de matrícula
    withdrawal_date = db.Column(db.Date)
    withdrawal_reason = db.Column(db.Text)
    confirmed_at = db.Column(db.DateTime)
    promoted_from_id = db.Column(db.Integer)      # matrícula de origen (año anterior)

    student = db.relationship('User', foreign_keys=[student_id])

    def to_dict(self):
        return {
            'id': self.id, 'student_id': self.student_id, 'course_id': self.course_id,
            'year': self.year, 'is_active': self.is_active,
            'status': self.status or ('activo' if self.is_active else 'retirado'),
            'enrollment_date': self.enrollment_date.isoformat() if self.enrollment_date else None,
            'withdrawal_date': self.withdrawal_date.isoformat() if self.withdrawal_date else None,
            'withdrawal_reason': self.withdrawal_reason,
            'confirmed_at': self.confirmed_at.isoformat() if self.confirmed_at else None,
            'promoted_from_id': self.promoted_from_id,
            'student': self.student.to_dict() if self.student else None
        }


ENROLLMENT_STATUSES = ('activo', 'por_confirmar', 'retirado', 'trasladado', 'no_continua', 'egresado')


def _sync_enrollment_flags(session, _ctx, _instances):
    """Mantiene is_active == (status == 'activo') en toda matrícula que se guarde.

    Si el código cambió `status`, manda el estado. Si solo cambió `is_active`
    (rutas antiguas), el estado se ajusta: activar → 'activo'; desactivar una
    matrícula activa → 'retirado'.
    """
    from sqlalchemy import inspect as _inspect
    from datetime import date as _d
    for obj in list(session.new) + list(session.dirty):
        if not isinstance(obj, Enrollment):
            continue
        st = _inspect(obj)
        status_changed = st.attrs.status.history.has_changes()
        active_changed = st.attrs.is_active.history.has_changes()
        if obj in session.new:
            if obj.status is None:
                obj.status = 'activo' if obj.is_active in (None, True) else 'retirado'
            obj.is_active = (obj.status == 'activo')
            if obj.enrollment_date is None and obj.status == 'activo':
                obj.enrollment_date = _d.today()
            continue
        if status_changed:
            obj.is_active = (obj.status == 'activo')
        elif active_changed:
            if obj.is_active:
                obj.status = 'activo'
            elif obj.status in (None, 'activo'):
                obj.status = 'retirado'


class AcademicYear(db.Model):
    """Año académico de un colegio. Cerrado = solo lectura."""
    __tablename__ = 'academic_years'
    __table_args__ = (db.UniqueConstraint('school_id', 'year', name='uq_academic_year_school_year'),)
    id = db.Column(db.Integer, primary_key=True)
    school_id = db.Column(db.Integer, db.ForeignKey('schools.id'), nullable=False, index=True)
    year = db.Column(db.Integer, nullable=False)
    status = db.Column(db.String(20), default='abierto', nullable=False)   # abierto | cerrado
    created_from_year = db.Column(db.Integer)
    closed_at = db.Column(db.DateTime)
    closed_by = db.Column(db.Integer, db.ForeignKey('users.id'))
    reopened_at = db.Column(db.DateTime)
    reopened_by = db.Column(db.Integer, db.ForeignKey('users.id'))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    closer = db.relationship('User', foreign_keys=[closed_by])
    reopener = db.relationship('User', foreign_keys=[reopened_by])


class StudentHistory(db.Model):
    """Bitácora de la vida escolar del alumno (matrícula, retiros, promociones, ficha)."""
    __tablename__ = 'student_history'
    id = db.Column(db.Integer, primary_key=True)
    school_id = db.Column(db.Integer, db.ForeignKey('schools.id'), index=True)
    student_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    year = db.Column(db.Integer)
    # matricula | importacion | retiro | cambio_curso | promocion | confirmacion | repite |
    # no_continua | egreso | reincorporacion | ficha_editada
    event = db.Column(db.String(30), nullable=False)
    description = db.Column(db.Text)
    details = db.Column(db.Text)                  # JSON
    course_id = db.Column(db.Integer, db.ForeignKey('courses.id'))
    from_course_id = db.Column(db.Integer, db.ForeignKey('courses.id'))
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'))   # actor (None = sistema)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)

    course = db.relationship('Course', foreign_keys=[course_id])
    from_course = db.relationship('Course', foreign_keys=[from_course_id])
    actor = db.relationship('User', foreign_keys=[user_id])

    def get_details(self):
        import json
        try:
            return json.loads(self.details) if self.details else None
        except Exception:
            return None


def log_student_event(student_id, event, description, school_id, year=None, course_id=None,
                      from_course_id=None, details=None, user_id=None):
    """Registra un evento en el historial del alumno. No hace commit."""
    import json
    if details is not None and not isinstance(details, str):
        details = json.dumps(details, ensure_ascii=False, default=str)
    h = StudentHistory(student_id=student_id, event=event, description=description,
                       school_id=school_id, year=year, course_id=course_id,
                       from_course_id=from_course_id, details=details, user_id=user_id or None)
    db.session.add(h)
    return h


class AuditLog(db.Model):
    """
    Historial de accesos y cambios de toda la plataforma (auditoría).

    A diferencia de StudentHistory (vida escolar de un alumno), registra cada
    inicio de sesión, cada request que modifica datos y cada descarga de
    archivos. Lo escribe servicios/auditoria.py con una conexión propia, fuera
    de la sesión de la request.
    """
    __tablename__ = 'audit_logs'
    __table_args__ = (
        db.Index('ix_audit_logs_school_created', 'school_id', 'created_at'),
    )
    id = db.Column(db.Integer, primary_key=True)
    school_id = db.Column(db.Integer, nullable=True)      # None: super_admin / anónimo
    user_id = db.Column(db.Integer, nullable=True)
    user_name = db.Column(db.String(200))
    user_email = db.Column(db.String(200))
    role = db.Column(db.String(30))
    # login | login_fallido | logout | crear | editar | eliminar | descargar | importar | accion
    event = db.Column(db.String(20), nullable=False)
    method = db.Column(db.String(10))
    path = db.Column(db.String(500))
    endpoint = db.Column(db.String(120))
    status_code = db.Column(db.Integer)
    entity = db.Column(db.String(60))
    entity_id = db.Column(db.Integer)
    description = db.Column(db.Text)
    details = db.Column(db.Text)                          # JSON saneado
    ip = db.Column(db.String(64))
    user_agent = db.Column(db.String(300))
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)

    def get_details(self):
        import json
        try:
            return json.loads(self.details) if self.details else None
        except Exception:
            return None

    def to_dict(self):
        return {
            'id': self.id, 'school_id': self.school_id,
            'user_id': self.user_id, 'user_name': self.user_name,
            'user_email': self.user_email, 'role': self.role,
            'event': self.event, 'method': self.method, 'path': self.path,
            'endpoint': self.endpoint, 'status_code': self.status_code,
            'ok': self.status_code is None or self.status_code < 400,
            'entity': self.entity, 'entity_id': self.entity_id,
            'description': self.description, 'details': self.get_details(),
            'ip': self.ip, 'user_agent': self.user_agent,
            # Se guarda en UTC: la «Z» deja que el navegador la muestre en hora local
            'created_at': (self.created_at.isoformat() + 'Z') if self.created_at else None,
        }


class CourseSubject(db.Model):
    __tablename__ = 'course_subjects'
    id = db.Column(db.Integer, primary_key=True)
    course_id = db.Column(db.Integer, db.ForeignKey('courses.id'), nullable=False)
    subject_id = db.Column(db.Integer, db.ForeignKey('subjects.id'), nullable=False)
    teacher_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    hours_per_week = db.Column(db.Integer, default=2)

    subject = db.relationship('Subject', foreign_keys=[subject_id])
    teacher = db.relationship('User', foreign_keys=[teacher_id])

    def to_dict(self):
        return {
            'id': self.id, 'course_id': self.course_id, 'subject_id': self.subject_id,
            'teacher_id': self.teacher_id,
            'subject': self.subject.to_dict() if self.subject else None,
            'teacher': self.teacher.to_dict() if self.teacher else None,
            'hours_per_week': self.hours_per_week
        }


class StudentGuardian(db.Model):
    __tablename__ = 'student_guardians'
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    guardian_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    relationship = db.Column(db.String(50))

    student = db.relationship('User', foreign_keys=[student_id])
    guardian = db.relationship('User', foreign_keys=[guardian_id])

    def to_dict(self):
        return {
            'id': self.id, 'student_id': self.student_id, 'guardian_id': self.guardian_id,
            'relationship': self.relationship,
            'student': self.student.to_dict() if self.student else None,
            'guardian': self.guardian.to_dict() if self.guardian else None,
        }


class Grade(db.Model):
    __tablename__ = 'grades'
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    course_subject_id = db.Column(db.Integer, db.ForeignKey('course_subjects.id'), nullable=False)
    period_id = db.Column(db.Integer, db.ForeignKey('periods.id'), nullable=False)
    # Nota de 1,0 a 7,0. Va vacía cuando la evaluación es un concepto.
    value = db.Column(db.Float)
    # Concepto en vez de nota: MB, B, S, I (conceptuales) u OL, OD, ONL, NO
    # (formativas). No entra en promedios.
    concepto = db.Column(db.String(4))
    description = db.Column(db.String(200))
    grade_type = db.Column(db.String(50), default='nota')
    # Columna de la grilla (N1, N2…). Las notas antiguas llegan en NULL y se
    # ordenan por id la primera vez que se abre la grilla.
    columna = db.Column(db.Integer)
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    # Publicación: el apoderado/alumno solo ve notas publicadas por el profesor
    is_published = db.Column(db.Boolean, default=False, nullable=False)
    published_at = db.Column(db.DateTime)

    student = db.relationship('User', foreign_keys=[student_id])
    course_subject = db.relationship('CourseSubject', foreign_keys=[course_subject_id])
    period = db.relationship('Period', foreign_keys=[period_id])

    def to_dict(self):
        return {
            'id': self.id, 'student_id': self.student_id,
            'course_subject_id': self.course_subject_id,
            'period_id': self.period_id, 'value': self.value,
            'concepto': self.concepto,
            'description': self.description, 'grade_type': self.grade_type,
            'columna': self.columna,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'is_published': bool(self.is_published),
            'published_at': self.published_at.isoformat() if self.published_at else None,
            'student': self.student.to_dict() if self.student else None,
            'subject_name': self.course_subject.subject.name if self.course_subject and self.course_subject.subject else None,
            'period_name': self.period.name if self.period else None
        }


class Annotation(db.Model):
    __tablename__ = 'annotations'
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    course_id = db.Column(db.Integer, db.ForeignKey('courses.id'), nullable=False)
    # tipos: positiva, negativa, neutral, academica
    annotation_type = db.Column(db.String(20), nullable=False, default='neutral')
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=False)
    date = db.Column(db.Date, default=datetime.utcnow)
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    student = db.relationship('User', foreign_keys=[student_id])
    creator = db.relationship('User', foreign_keys=[created_by])
    course = db.relationship('Course', foreign_keys=[course_id])

    def to_dict(self):
        return {
            'id': self.id, 'student_id': self.student_id, 'course_id': self.course_id,
            'annotation_type': self.annotation_type, 'title': self.title,
            'description': self.description,
            'date': self.date.isoformat() if self.date else None,
            'created_by': self.created_by,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'student': self.student.to_dict() if self.student else None,
            'creator_name': f"{self.creator.first_name} {self.creator.last_name}" if self.creator else None
        }


class Subscription(db.Model):
    """Suscripción mensual de un colegio al plan de pago."""
    __tablename__ = 'subscriptions'
    id = db.Column(db.Integer, primary_key=True)
    school_id = db.Column(db.Integer, db.ForeignKey('schools.id'), nullable=False)
    # Tipo de plan: monthly | annual
    plan_type = db.Column(db.String(20), default='monthly')
    amount = db.Column(db.Float, default=29990.0)   # en CLP
    currency = db.Column(db.String(10), default='CLP')
    # Estado: pending | authorized | active | paused | cancelled | expired
    status = db.Column(db.String(20), default='pending')
    # IDs de Mercado Pago
    mp_subscription_id = db.Column(db.String(200))   # preapproval id
    mp_payment_id = db.Column(db.String(200))          # pago individual
    mp_payer_email = db.Column(db.String(200))
    # Medio de cobro: mp (Mercado Pago) | khipu (Pagos Automáticos PAC)
    proveedor = db.Column(db.String(20), default='mp')
    khipu_subscription_id = db.Column(db.String(255), index=True)
    # Fechas
    start_date = db.Column(db.DateTime, nullable=True)
    next_payment_date = db.Column(db.DateTime, nullable=True)
    end_date = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self):
        return {
            'id': self.id,
            'school_id': self.school_id,
            'school_name': self.school.name if self.school else None,
            'plan_type': self.plan_type,
            'amount': self.amount,
            'currency': self.currency,
            'status': self.status,
            'mp_subscription_id': self.mp_subscription_id,
            'mp_payer_email': self.mp_payer_email,
            'proveedor': self.proveedor or 'mp',
            'khipu_subscription_id': self.khipu_subscription_id,
            'start_date': self.start_date.isoformat() if self.start_date else None,
            'next_payment_date': self.next_payment_date.isoformat() if self.next_payment_date else None,
            'end_date': self.end_date.isoformat() if self.end_date else None,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }


class SubscriptionPayment(db.Model):
    """Cada cobro de la suscripción (authorized_payment de Mercado Pago)."""
    __tablename__ = 'subscription_payments'
    id = db.Column(db.Integer, primary_key=True)
    school_id = db.Column(db.Integer, db.ForeignKey('schools.id'), nullable=False, index=True)
    subscription_id = db.Column(db.Integer, db.ForeignKey('subscriptions.id'))
    mp_authorized_payment_id = db.Column(db.String(64), unique=True)
    mp_payment_id = db.Column(db.String(64))
    khipu_payment_id = db.Column(db.String(64), index=True)
    khipu_transaction_id = db.Column(db.String(255), unique=True)
    amount = db.Column(db.Float)
    currency = db.Column(db.String(10), default='CLP')
    # scheduled | processed | recycling | cancelled (cobro) + approved | rejected... (pago)
    status = db.Column(db.String(30))
    payment_status = db.Column(db.String(30))
    status_detail = db.Column(db.String(120))
    debit_date = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self):
        return {
            'id': self.id, 'amount': self.amount, 'currency': self.currency,
            'status': self.status, 'payment_status': self.payment_status,
            'status_detail': self.status_detail, 'mp_payment_id': self.mp_payment_id,
            'debit_date': self.debit_date.isoformat() if self.debit_date else None,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }


# ══════════════════════════════════════════════════════════════
#  MÓDULO CONVIVENCIA ESCOLAR
# ══════════════════════════════════════════════════════════════

CONVIVENCIA_PROCEDURES = [
    'Entrevista Estudiante',
    'Atención psicológica',
    'Seguimiento de caso',
    'Entrevista Apoderado/a',
    'Visita domiciliaria',
    'Otro',
]

CONVIVENCIA_TYPIFICATIONS = [
    'Falta Leve',
    'Falta Grave',
    'Falta Gravísima',
    'Desregulación Emocional',
    'Víctima',
    'No corresponde',
    'Otro',
]

CONVIVENCIA_PROTOCOL_STEPS = [
    'Detección de la Situación',
    'Indagación Interna de los Hechos',
    'Comunicación con la Familia',
    'Derivación o Denuncia',
    'Medidas de Apoyo',
    'Cierre del Caso',
]


class ConvivenciaCase(db.Model):
    __tablename__ = 'convivencia_cases'
    id = db.Column(db.Integer, primary_key=True)
    school_id = db.Column(db.Integer, db.ForeignKey('schools.id'), nullable=False)
    # Número correlativo por colegio y año
    case_number = db.Column(db.Integer, default=1)
    year = db.Column(db.Integer, default=2026)
    # Alumno involucrado (puede quedar sin asignar)
    student_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    course_id = db.Column(db.Integer, db.ForeignKey('courses.id'), nullable=True)
    # Profesional responsable
    professional_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    # Datos del caso
    title = db.Column(db.String(300), nullable=False)
    date = db.Column(db.Date, nullable=False)
    procedure = db.Column(db.String(100))        # Entrevista Estudiante, etc.
    typification = db.Column(db.String(100))     # Falta Leve, Falta Grave, etc.
    motive = db.Column(db.Text)                  # Motivo / Descripción
    agreements = db.Column(db.Text)              # Acuerdos y compromisos
    # Estado y criticidad
    status = db.Column(db.String(20), default='abierto')    # abierto | cerrado
    criticality = db.Column(db.String(10), default='media') # baja | media | alta
    # Auditoría
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    student = db.relationship('User', foreign_keys=[student_id])
    professional = db.relationship('User', foreign_keys=[professional_id])
    # ── Anexo-based fields ─────────────────────────────────────────────
    # Estado del flujo de Convivencia Escolar
    estado = db.Column(db.String(30), default='recepcion')
    # recepcion | entrevista | seguimiento | intervencion_grupal | apelacion | cerrado

    # Datos de cada Anexo almacenados como JSON
    anx1_data = db.Column(db.Text)  # Recepción
    anx2_data = db.Column(db.Text)  # Entrevista Apoderado
    anx3_data = db.Column(db.Text)  # Seguimiento Individual
    anx4_data = db.Column(db.Text)  # Intervención Grupal
    anx5_data = db.Column(db.Text)  # Apelación

    creator = db.relationship('User', foreign_keys=[created_by])
    course = db.relationship('Course', foreign_keys=[course_id])
    steps = db.relationship('ConvivenciaCaseStep', backref='case', lazy=True,
                            order_by='ConvivenciaCaseStep.step_number')
    bitacora = db.relationship('ConvivenciaBitacora', backref='case', lazy=True,
                               cascade='all, delete-orphan',
                               order_by='ConvivenciaBitacora.fecha')

    def to_dict(self):
        import json as _json
        def _parse(s):
            if not s: return None
            try: return _json.loads(s)
            except: return None
        return {
            'id': self.id,
            'school_id': self.school_id,
            'case_number': self.case_number,
            'year': self.year,
            'student_id': self.student_id,
            'student': self.student.to_dict() if self.student else None,
            'course_id': self.course_id,
            'course_name': self.course.name if self.course else None,
            'professional_id': self.professional_id,
            'professional': self.professional.to_dict() if self.professional else None,
            'title': self.title,
            'date': self.date.isoformat() if self.date else None,
            'procedure': self.procedure,
            'typification': self.typification,
            'motive': self.motive,
            'agreements': self.agreements,
            'status': self.status,
            'criticality': self.criticality,
            'estado': self.estado or 'recepcion',
            'anx1_data': _parse(self.anx1_data),
            'anx2_data': _parse(self.anx2_data),
            'anx3_data': _parse(self.anx3_data),
            'anx4_data': _parse(self.anx4_data),
            'anx5_data': _parse(self.anx5_data),
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None,
            'steps': [s.to_dict() for s in self.steps],
            'steps_completed': sum(1 for s in self.steps if s.status == 'completed'),
            'steps_total': len(self.steps),
            'bitacora': [b.to_dict() for b in self.bitacora],
        }


class ConvivenciaCaseStep(db.Model):
    __tablename__ = 'convivencia_case_steps'
    id = db.Column(db.Integer, primary_key=True)
    case_id = db.Column(db.Integer, db.ForeignKey('convivencia_cases.id'), nullable=False)
    step_number = db.Column(db.Integer, nullable=False)
    name = db.Column(db.String(200), nullable=False)
    status = db.Column(db.String(20), default='pending')  # pending | in_progress | completed
    notes = db.Column(db.Text)
    completed_at = db.Column(db.DateTime, nullable=True)

    def to_dict(self):
        return {
            'id': self.id,
            'case_id': self.case_id,
            'step_number': self.step_number,
            'name': self.name,
            'status': self.status,
            'notes': self.notes,
            'completed_at': self.completed_at.isoformat() if self.completed_at else None,
        }


class ConvivenciaBitacora(db.Model):
    __tablename__ = 'convivencia_bitacora'
    id = db.Column(db.Integer, primary_key=True)
    case_id = db.Column(db.Integer, db.ForeignKey('convivencia_cases.id'), nullable=False)
    fecha = db.Column(db.Date, nullable=True)
    tipo_accion = db.Column(db.String(200))
    observaciones = db.Column(db.Text)
    created_by_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {
            'id': self.id,
            'case_id': self.case_id,
            'fecha': self.fecha.isoformat() if self.fecha else None,
            'tipo_accion': self.tipo_accion,
            'observaciones': self.observaciones,
            'created_by_id': self.created_by_id,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }


# ── Ficha completa del alumno ────────────────────────────────────────────────
from datetime import date as _date


def _ficha_value(v):
    if isinstance(v, datetime):
        return v.isoformat()
    if isinstance(v, _date):
        return v.isoformat()
    return v


class _FichaDictMixin:
    """to_dict genérico basado en las columnas de la tabla (excluye binarios)."""
    _exclude_from_dict = ()

    def _columns_dict(self):
        out = {}
        for col in self.__table__.columns:
            if col.key in self._exclude_from_dict:
                continue
            if isinstance(col.type, db.LargeBinary):
                continue
            out[col.key] = _ficha_value(getattr(self, col.key))
        return out

    @classmethod
    def empty_dict(cls, **overrides):
        """Dict con todos los campos en null o en su valor por defecto (para fichas sin registro)."""
        out = {}
        for col in cls.__table__.columns:
            if col.key in cls._exclude_from_dict or isinstance(col.type, db.LargeBinary):
                continue
            val = None
            if col.default is not None and getattr(col.default, 'is_scalar', False):
                val = col.default.arg
            out[col.key] = val
        out.update(overrides)
        return out


class StudentProfile(_FichaDictMixin, db.Model):
    """Datos de matrícula / ficha del alumno (1:1 con users.id del alumno)."""
    __tablename__ = 'student_profiles'
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, unique=True, index=True)
    # Identificación y matrícula
    id_type = db.Column(db.String(20), default='RUN')          # RUN | IPE | Pasaporte | Otro
    matricula_number = db.Column(db.String(50))
    enrollment_date = db.Column(db.Date)
    list_order = db.Column(db.Integer)
    # Identidad
    social_name = db.Column(db.String(200))
    gender_identity = db.Column(db.String(20))                 # Femenino | Masculino | Otro
    gender_other = db.Column(db.String(100))
    nationality = db.Column(db.String(100), default='Chile')
    # Domicilio y procedencia
    region = db.Column(db.String(100))
    comuna = db.Column(db.String(100))
    city = db.Column(db.String(100))
    previous_school = db.Column(db.String(255))
    repeated_courses = db.Column(db.String(255))
    # Admisión / estado
    admission_type = db.Column(db.String(20))                  # nuevo | antiguo
    status = db.Column(db.String(20), default='matriculado')   # matriculado | prematriculado | retirado | egresado
    withdrawal_date = db.Column(db.Date)
    withdrawal_reason = db.Column(db.Text)
    course_change = db.Column(db.String(255))
    # Otros antecedentes
    ethnicity = db.Column(db.String(100))
    religion = db.Column(db.String(100))
    baptized = db.Column(db.Boolean)
    # Hogar
    lives_with = db.Column(db.String(50))
    household_size = db.Column(db.Integer)
    siblings_count = db.Column(db.Integer)
    siblings_in_school = db.Column(db.Integer)
    has_sibling_in_school = db.Column(db.Boolean)
    staff_child = db.Column(db.Boolean)
    # PIE / NEE / beneficios
    pie = db.Column(db.Boolean)
    pie_type = db.Column(db.String(100))
    pie_diagnosis = db.Column(db.Text)
    nee = db.Column(db.String(255))
    priority_status = db.Column(db.String(20))                 # Prioritario | Preferente | Ninguno
    sige_data = db.Column(db.String(255))
    lunch_benefit = db.Column(db.Boolean)
    # Retiro y resguardo
    pickup_with = db.Column(db.Text)
    judicial_restriction = db.Column(db.Boolean)
    judicial_restriction_detail = db.Column(db.Text)
    has_commitment_letter = db.Column(db.Boolean)
    # Emergencia
    emergency_contact_name = db.Column(db.String(255))
    emergency_phone = db.Column(db.String(255))
    emergency_phone_2 = db.Column(db.String(255))
    emergency_email = db.Column(db.String(255))
    # Observaciones
    interests = db.Column(db.Text)
    observations = db.Column(db.Text)
    # Columnas del Excel no mapeadas (JSON)
    extra = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    _exclude_from_dict = ('extra',)

    def get_extra(self):
        import json
        try:
            v = json.loads(self.extra) if self.extra else {}
            return v if isinstance(v, dict) else {}
        except Exception:
            return {}

    def to_dict(self):
        d = self._columns_dict()
        d['extra'] = self.get_extra()
        return d

    @classmethod
    def empty_dict(cls, **overrides):
        d = super().empty_dict(**overrides)
        d.setdefault('extra', {})
        if d.get('extra') is None:
            d['extra'] = {}
        return d


class StudentMedical(_FichaDictMixin, db.Model):
    """Antecedentes médicos del alumno (1:1)."""
    __tablename__ = 'student_medical'
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, unique=True, index=True)
    contraindications = db.Column(db.Text)
    allergies = db.Column(db.Text)
    chronic_diseases = db.Column(db.Text)
    special_care = db.Column(db.Text)
    medications = db.Column(db.Text)
    problem_visual = db.Column(db.Boolean, default=False)
    problem_auditory = db.Column(db.Boolean, default=False)
    problem_cardiac = db.Column(db.Boolean, default=False)
    problem_spine = db.Column(db.Boolean, default=False)
    other_problems = db.Column(db.Text)
    blood_type = db.Column(db.String(20))
    health_provider = db.Column(db.String(255))
    health_insurance = db.Column(db.String(100))
    height_cm = db.Column(db.Float)
    weight_kg = db.Column(db.Float)
    waist_cm = db.Column(db.Float)
    clothing_size = db.Column(db.String(50))
    specialists = db.Column(db.Text)
    covid_vaccination = db.Column(db.String(100))
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self):
        return self._columns_dict()


class StudentFamilyMember(_FichaDictMixin, db.Model):
    """Miembro de la familia del alumno (madre, padre, tutor, etc.)."""
    __tablename__ = 'student_family_members'
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    # Parentesco: Madre | Padre | Abuelo/a | Tío/a | Hermano/a | Tutor legal | Otro
    relationship = db.Column(db.String(50))
    relationship_other = db.Column(db.String(100))
    id_type = db.Column(db.String(20), default='RUN')
    rut = db.Column(db.String(20), index=True)
    first_name = db.Column(db.String(150), nullable=False)
    last_name = db.Column(db.String(150))
    birth_date = db.Column(db.Date)
    nationality = db.Column(db.String(100))
    sex = db.Column(db.String(20))
    marital_status = db.Column(db.String(50))
    religion = db.Column(db.String(100))
    phone = db.Column(db.String(100))
    work_phone = db.Column(db.String(100))
    email = db.Column(db.String(150))
    address = db.Column(db.String(300))
    comuna = db.Column(db.String(100))
    education_level = db.Column(db.String(150))
    profession = db.Column(db.String(200))
    occupation = db.Column(db.String(200))
    workplace = db.Column(db.String(200))
    is_household_head = db.Column(db.Boolean)
    lives_with_student = db.Column(db.Boolean)
    can_pickup = db.Column(db.Boolean)
    is_economic_tutor = db.Column(db.Boolean)
    is_emergency_contact = db.Column(db.Boolean)
    guardian_role = db.Column(db.String(20))        # None | titular | suplente
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    user = db.relationship('User', foreign_keys=[user_id])

    @property
    def full_name(self):
        return ' '.join(p for p in [self.first_name, self.last_name] if p)

    def to_dict(self):
        d = self._columns_dict()
        d['full_name'] = self.full_name
        d['has_access'] = bool(self.user_id)
        d['user_email'] = self.user.email if self.user else None
        return d


class AuthorizationTemplate(_FichaDictMixin, db.Model):
    """Plantilla de autorización/permiso definida por el colegio."""
    __tablename__ = 'authorization_templates'
    id = db.Column(db.Integer, primary_key=True)
    school_id = db.Column(db.Integer, db.ForeignKey('schools.id'), nullable=False, index=True)
    title = db.Column(db.String(300), nullable=False)
    description = db.Column(db.Text)
    is_active = db.Column(db.Boolean, default=True)
    order = db.Column(db.Integer, default=0)
    key = db.Column(db.String(50), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self):
        return self._columns_dict()


class StudentAuthorization(_FichaDictMixin, db.Model):
    """Autorización/permiso firmado (o pendiente) para un alumno."""
    __tablename__ = 'student_authorizations'
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    template_id = db.Column(db.Integer, db.ForeignKey('authorization_templates.id'), nullable=True)
    title = db.Column(db.String(300), nullable=False)
    description = db.Column(db.Text)
    status = db.Column(db.String(20), default='pendiente')   # pendiente | autorizado | rechazado
    signed_by_member_id = db.Column(db.Integer, db.ForeignKey('student_family_members.id', ondelete='SET NULL'), nullable=True)
    signed_by_name = db.Column(db.String(200))
    signed_by_rut = db.Column(db.String(20))
    signed_at = db.Column(db.Date)
    signature_image = db.Column(db.Text)                     # data URL base64
    notes = db.Column(db.Text)
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    template = db.relationship('AuthorizationTemplate', foreign_keys=[template_id])

    def to_dict(self):
        d = self._columns_dict()
        d['has_signature'] = bool(self.signature_image)
        d['template_key'] = self.template.key if self.template else None
        return d


class StudentDocument(_FichaDictMixin, db.Model):
    """Archivo adjunto a la ficha del alumno (contenido en BD: disco efímero en Railway)."""
    __tablename__ = 'student_documents'
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    filename = db.Column(db.String(300), nullable=False)
    title = db.Column(db.String(300))
    category = db.Column(db.String(100), default='Otro')
    description = db.Column(db.Text)
    mime_type = db.Column(db.String(150))
    size_bytes = db.Column(db.Integer)
    content = db.Column(db.LargeBinary)
    uploaded_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    uploader = db.relationship('User', foreign_keys=[uploaded_by])
    _exclude_from_dict = ('content',)

    def to_dict(self):
        d = self._columns_dict()
        d['uploaded_by_name'] = f"{self.uploader.first_name} {self.uploader.last_name}" if self.uploader else None
        return d


DEFAULT_AUTHORIZATION_TEMPLATES = [
    ('fotos', 'Autorizo a mi hijo(a) a ser fotografiado(a) y que estas fotografías puedan ser compartidas en la página web de la escuela y en las redes sociales institucionales'),
    ('actividades', 'Autorizo a mi hijo(a) a participar en actividades extraprogramáticas y salidas pedagógicas'),
    ('redes_sociales', 'Autorizo publicación en Facebook / redes sociales del establecimiento'),
    ('religion', 'Autorizo a mi hijo(a) a participar en clases de religión'),
    ('reglamento', 'Tomo conocimiento y acepto íntegramente las disposiciones internas, Reglamentos y Protocolos, incluido Seguro Escolar y Uniforme'),
    ('uniforme', 'Acepto que en este establecimiento se utiliza uniforme escolar'),
    ('carta_compromiso', 'Carta de Compromiso'),
    ('traslado_jornada', 'Tomo conocimiento que, por el bienestar del alumno(a) y/o situaciones de Convivencia Escolar, se puede proceder al traslado del o la Estudiante al curso de la jornada alterna'),
]


def ensure_authorization_templates(school_id):
    """Crea (idempotente, por `key`) las plantillas de autorización por defecto del colegio.
    No hace commit: el llamador decide. Devuelve la cantidad creada."""
    if not school_id:
        return 0
    existing = {t.key for t in AuthorizationTemplate.query.filter_by(school_id=school_id).all() if t.key}
    created = 0
    for i, (key, title) in enumerate(DEFAULT_AUTHORIZATION_TEMPLATES):
        if key in existing:
            continue
        db.session.add(AuthorizationTemplate(school_id=school_id, key=key, title=title,
                                             description=None, is_active=True, order=i + 1))
        created += 1
    if created:
        db.session.flush()
    return created

# ══════════════════════════════════════════════════════════════════════
#  CARGA ACADÉMICA
# ══════════════════════════════════════════════════════════════════════

# Tabla Legal MINEDUC — proporción 65/35, Arts. 69 y 80, DFL N°1/1996
# jornada_semanal (horas cronológicas) -> (horas_pedagogicas, recreo_min, no_lectivas_min)
# Invariante: jornada*60 == horas_pedagogicas*45 + recreo_min + no_lectivas_min
TABLA_LEGAL_MINEDUC = {
    44: (38, 180, 750), 43: (37, 176, 739), 42: (36, 172, 728), 41: (35, 168, 717),
    40: (35, 164, 661), 39: (34, 160, 650), 38: (33, 155, 640), 37: (32, 151, 629),
    36: (31, 147, 618), 35: (30, 143, 607), 34: (29, 139, 596), 33: (29, 135, 540),
    32: (28, 131, 529), 31: (27, 127, 518), 30: (26, 123, 507), 29: (25, 119, 496),
    28: (24, 115, 485), 27: (23, 110, 475), 26: (22, 106, 464), 25: (22, 102, 408),
    24: (21, 98, 397),  23: (20, 94, 386),  22: (19, 90, 375),  21: (18, 86, 364),
    20: (17, 82, 353),  19: (16, 78, 342),  18: (16, 74, 286),  17: (15, 70, 275),
    16: (14, 65, 265),  15: (13, 61, 254),  14: (12, 57, 243),  13: (11, 53, 232),
    12: (10, 49, 221),  11: (10, 45, 165),  10: (9, 41, 154),   9:  (8, 37, 143),
    8:  (7, 33, 132),   7:  (6, 29, 121),   6:  (5, 25, 110),   5:  (4, 20, 100),
    4:  (3, 16, 89),    3:  (3, 12, 33),    2:  (2, 8, 22),     1:  (1, 4, 11),
}

# Tipos de fila en la carga lectiva
CARGA_TIPOS = [
    'asignatura',        # ramo real, consume demanda
    'jefe_departamento',
    'disponibilidad',    # regla: máximo 3 h/semana
    'toma_contacto',
    'orientacion',
    'jefatura',
    'otro',
]

# Actividades no lectivas por defecto (minutos)
ACTIVIDADES_NO_LECTIVAS_DEFAULT = [
    {'actividad': 'Consejo de profesores',   'minutos': 60},
    {'actividad': 'Reunión de departamento', 'minutos': 60},
    {'actividad': 'Reunión de ciclo',        'minutos': 60},
    {'actividad': 'Trabajo de jefatura',     'minutos': 120},
    {'actividad': 'Atención de apoderados',  'minutos': 90},
]

MAX_HORAS_DISPONIBILIDAD = 3


def tabla_legal_lookup(jornada):
    """Devuelve dict con los valores legales de una jornada semanal."""
    row = TABLA_LEGAL_MINEDUC.get(int(jornada or 0))
    if not row:
        return None
    ped, recreo_min, no_lect_min = row
    return {
        'jornada': int(jornada),
        'horas_pedagogicas': ped,
        'lectivas_cronologicas_min': ped * 45,
        'recreo_min': recreo_min,
        'no_lectivas_min': no_lect_min,
    }


class CargaDocente(db.Model):
    """Docente dentro del módulo de Carga Académica (no requiere login)."""
    __tablename__ = 'carga_docentes'
    id = db.Column(db.Integer, primary_key=True)
    school_id = db.Column(db.Integer, db.ForeignKey('schools.id'), nullable=False)
    year = db.Column(db.Integer, nullable=False, default=2027)
    nombre = db.Column(db.String(200), nullable=False)
    rut = db.Column(db.String(20))
    # Vínculo opcional a un usuario del sistema
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    departamento = db.Column(db.String(120))
    nivel = db.Column(db.String(20), default='Media')   # Básica | Media
    horas_contrato = db.Column(db.Integer, default=44)  # jornada semanal cronológica
    no_lectivas_json = db.Column(db.Text)               # [{actividad, minutos}]
    # Líneas informativas al pie del informe: [{etiqueta, valor}]. Van después
    # de la permanencia y NO entran en ningún total — son texto libre
    adicionales_json = db.Column(db.Text)
    orden = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    asignaciones = db.relationship('CargaAsignacion', backref='docente', lazy=True,
                                   cascade='all, delete-orphan',
                                   order_by='CargaAsignacion.orden')

    def no_lectivas(self):
        import json as _j
        if not self.no_lectivas_json:
            return [dict(a) for a in ACTIVIDADES_NO_LECTIVAS_DEFAULT]
        try:
            return _j.loads(self.no_lectivas_json)
        except Exception:
            return []

    def adicionales(self):
        import json as _j
        if not self.adicionales_json:
            return []
        try:
            return _j.loads(self.adicionales_json)
        except Exception:
            return []

    def to_dict(self, with_asignaciones=True):
        legal = tabla_legal_lookup(self.horas_contrato) or {}
        acts = self.no_lectivas()
        total_act_min = sum(int(a.get('minutos') or 0) for a in acts)
        asigs = sorted(self.asignaciones, key=lambda a: (a.orden or 0, a.id))
        total_lectivas = sum(int(a.horas or 0) for a in asigs)
        disponibilidad = sum(int(a.horas or 0) for a in asigs if a.tipo == 'disponibilidad')
        horas_ped = legal.get('horas_pedagogicas', 0)
        no_lect_min = legal.get('no_lectivas_min', 0)
        d = {
            'id': self.id,
            'school_id': self.school_id,
            'year': self.year,
            'nombre': self.nombre,
            'rut': self.rut,
            'user_id': self.user_id,
            'departamento': self.departamento,
            'nivel': self.nivel,
            'horas_contrato': self.horas_contrato,
            'orden': self.orden,
            # Derivados de la Tabla Legal
            'horas_pedagogicas': horas_ped,
            'recreo_min': legal.get('recreo_min', 0),
            'no_lectivas_min': no_lect_min,
            'lectivas_cronologicas_min': legal.get('lectivas_cronologicas_min', 0),
            # Estado de la carga
            'no_lectivas': acts,
            'adicionales': self.adicionales(),
            'total_actividades_min': total_act_min,
            'permanencia_min': no_lect_min - total_act_min,
            'total_lectivas': total_lectivas,
            'diferencia': total_lectivas - horas_ped,
            'disponibilidad': disponibilidad,
            'completo': (total_lectivas == horas_ped) and horas_ped > 0,
            'excede_disponibilidad': disponibilidad > MAX_HORAS_DISPONIBILIDAD,
            'excede_no_lectivas': total_act_min > no_lect_min,
        }
        if with_asignaciones:
            d['asignaciones'] = [a.to_dict() for a in asigs]
        return d


class CargaDemanda(db.Model):
    """Demanda de horas: cuántas horas necesita una asignatura en un nivel."""
    __tablename__ = 'carga_demanda'
    id = db.Column(db.Integer, primary_key=True)
    school_id = db.Column(db.Integer, db.ForeignKey('schools.id'), nullable=False)
    year = db.Column(db.Integer, nullable=False, default=2027)
    departamento = db.Column(db.String(120))
    # FK al catálogo global de asignaturas del colegio
    subject_id = db.Column(db.Integer, db.ForeignKey('subjects.id'), nullable=True)
    # Etiqueta: espejo del nombre de la Subject, o texto libre si aún no existe
    asignatura = db.Column(db.String(200), nullable=False)
    nivel = db.Column(db.String(40), nullable=False)      # 7° Básico | I Medio | ...
    # por_letra=True  -> se dicta en cada letra (A,B,C): total = horas_por_grupo * n_letras
    # por_letra=False -> grupo único por nivel (electivos): total = horas_por_grupo
    por_letra = db.Column(db.Boolean, default=True)
    letras = db.Column(db.String(40), default='A,B,C')
    horas_por_grupo = db.Column(db.Integer, default=0)
    orden = db.Column(db.Integer, default=0)

    subject = db.relationship('Subject', foreign_keys=[subject_id])

    def nombre(self):
        """Nombre vigente: manda el catálogo si está enlazado."""
        return self.subject.name if self.subject else (self.asignatura or '')

    def n_letras(self):
        if not self.por_letra:
            return 1
        return len([x for x in (self.letras or '').split(',') if x.strip()]) or 1

    def horas_totales(self):
        return int(self.horas_por_grupo or 0) * self.n_letras()

    def to_dict(self):
        return {
            'id': self.id,
            'school_id': self.school_id,
            'year': self.year,
            'departamento': self.departamento,
            'subject_id': self.subject_id,
            'asignatura': self.nombre(),
            'en_catalogo': self.subject_id is not None,
            'nivel': self.nivel,
            'por_letra': bool(self.por_letra),
            'letras': self.letras,
            'horas_por_grupo': self.horas_por_grupo,
            'n_letras': self.n_letras(),
            'horas_totales': self.horas_totales(),
            'orden': self.orden,
        }


class CargaAsignacion(db.Model):
    """Una fila de horas lectivas asignadas a un docente."""
    __tablename__ = 'carga_asignaciones'
    id = db.Column(db.Integer, primary_key=True)
    school_id = db.Column(db.Integer, db.ForeignKey('schools.id'), nullable=False)
    year = db.Column(db.Integer, nullable=False, default=2027)
    docente_id = db.Column(db.Integer, db.ForeignKey('carga_docentes.id'), nullable=False)
    tipo = db.Column(db.String(30), default='asignatura')
    # Si tipo == 'asignatura' debería apuntar a una fila de demanda
    demanda_id = db.Column(db.Integer, db.ForeignKey('carga_demanda.id'), nullable=True)
    asignatura_libre = db.Column(db.String(200))   # usado cuando no hay demanda_id
    letras = db.Column(db.String(40))              # "A,B,C" — qué letras cubre este docente
    horas = db.Column(db.Integer, default=0)
    orden = db.Column(db.Integer, default=0)

    demanda = db.relationship('CargaDemanda', foreign_keys=[demanda_id])

    def nombre_asignatura(self):
        if self.demanda:
            return self.demanda.nombre()
        return self.asignatura_libre or ''

    def nombre_cursos(self):
        """Texto tipo 'I Medio A, B, C' para el informe."""
        if self.demanda:
            nivel = self.demanda.nivel
            if self.letras:
                return f"{nivel} {self.letras.replace(',', ', ')}"
            return nivel
        return self.letras or ''

    def to_dict(self):
        return {
            'id': self.id,
            'school_id': self.school_id,
            'year': self.year,
            'docente_id': self.docente_id,
            'tipo': self.tipo,
            'demanda_id': self.demanda_id,
            'asignatura_libre': self.asignatura_libre,
            'asignatura': self.nombre_asignatura(),
            'nivel': self.demanda.nivel if self.demanda else None,
            'letras': self.letras,
            'cursos_texto': self.nombre_cursos(),
            'horas': self.horas,
            'orden': self.orden,
        }


# Actividades que ocupan horas lectivas pero no son una asignatura.
# Van en la tabla HORAS LECTIVAS del informe, bajo los ramos.
ACTIVIDADES_LECTIVAS_DEFAULT = [
    {'nombre': 'Disponibilidad',               'tipo': 'disponibilidad'},
    {'nombre': 'Toma de contacto',             'tipo': 'toma_contacto'},
    {'nombre': 'Orientación / Consejo de curso', 'tipo': 'orientacion'},
    {'nombre': 'Trabajo de Jefatura',          'tipo': 'jefatura'},
    {'nombre': 'Jefe de Departamento',         'tipo': 'jefe_departamento'},
]


class ActividadNoLectiva(db.Model):
    """Catálogo de actividades del colegio, lectivas y no lectivas."""
    __tablename__ = 'carga_actividades_nl'
    id = db.Column(db.Integer, primary_key=True)
    school_id = db.Column(db.Integer, db.ForeignKey('schools.id'), nullable=False)
    nombre = db.Column(db.String(200), nullable=False)
    # lectiva   -> ocupa horas de aula (Disponibilidad, Jefatura, ...)
    # no_lectiva-> ocupa tiempo administrativo (Consejo de profesores, ...)
    ambito = db.Column(db.String(20), default='no_lectiva')
    # Para las lectivas: tipo canónico, del que dependen reglas como el
    # máximo de 3 h de disponibilidad
    tipo = db.Column(db.String(30))
    minutos_default = db.Column(db.Integer, default=60)
    is_active = db.Column(db.Boolean, default=True)
    orden = db.Column(db.Integer, default=0)

    def to_dict(self):
        return {
            'id': self.id, 'school_id': self.school_id, 'nombre': self.nombre,
            'ambito': self.ambito or 'no_lectiva', 'tipo': self.tipo,
            'minutos_default': self.minutos_default, 'is_active': self.is_active,
            'orden': self.orden,
        }


# ── Horario semanal ───────────────────────────────────────────────────

DIAS_SEMANA = ['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes']

# Estructura por defecto de la jornada, tomada del horario de Educación Media.
# tipo: clase | recreo | almuerzo | contacto | reunion
BLOQUES_DEFAULT = [
    {'orden': 0,  'etiqueta': '0',  'inicio': '08:00', 'fin': '08:10', 'tipo': 'contacto'},
    {'orden': 1,  'etiqueta': '1',  'inicio': '08:10', 'fin': '08:55', 'tipo': 'clase'},
    {'orden': 2,  'etiqueta': '2',  'inicio': '08:55', 'fin': '09:40', 'tipo': 'clase'},
    {'orden': 3,  'etiqueta': '',   'inicio': '09:40', 'fin': '10:00', 'tipo': 'recreo'},
    {'orden': 4,  'etiqueta': '3',  'inicio': '10:00', 'fin': '10:45', 'tipo': 'clase'},
    {'orden': 5,  'etiqueta': '4',  'inicio': '10:45', 'fin': '11:30', 'tipo': 'clase'},
    {'orden': 6,  'etiqueta': '',   'inicio': '11:30', 'fin': '11:50', 'tipo': 'recreo'},
    {'orden': 7,  'etiqueta': '5',  'inicio': '11:50', 'fin': '12:35', 'tipo': 'clase'},
    {'orden': 8,  'etiqueta': '6',  'inicio': '12:35', 'fin': '13:20', 'tipo': 'clase'},
    {'orden': 9,  'etiqueta': '7',  'inicio': '13:20', 'fin': '14:05', 'tipo': 'clase'},
    {'orden': 10, 'etiqueta': '8',  'inicio': '14:05', 'fin': '14:50', 'tipo': 'clase'},
    {'orden': 11, 'etiqueta': '9',  'inicio': '14:50', 'fin': '15:35', 'tipo': 'clase'},
    {'orden': 12, 'etiqueta': '10', 'inicio': '15:35', 'fin': '16:20', 'tipo': 'clase'},
]


class HorarioBloque(db.Model):
    """Bloque horario del colegio (una fila de la grilla semanal)."""
    __tablename__ = 'carga_horario_bloques'
    id = db.Column(db.Integer, primary_key=True)
    school_id = db.Column(db.Integer, db.ForeignKey('schools.id'), nullable=False)
    year = db.Column(db.Integer, nullable=False)
    orden = db.Column(db.Integer, default=0)
    etiqueta = db.Column(db.String(10))               # "1", "2", "" para recreos
    inicio = db.Column(db.String(5))                  # "08:10"
    fin = db.Column(db.String(5))                     # "08:55"
    tipo = db.Column(db.String(20), default='clase')  # clase|recreo|almuerzo|contacto|reunion

    def to_dict(self):
        return {
            'id': self.id, 'school_id': self.school_id, 'year': self.year,
            'orden': self.orden, 'etiqueta': self.etiqueta,
            'inicio': self.inicio, 'fin': self.fin, 'tipo': self.tipo,
        }


class HorarioCelda(db.Model):
    """Qué hace un docente en un bloque y día concretos."""
    __tablename__ = 'carga_horario_celdas'
    id = db.Column(db.Integer, primary_key=True)
    school_id = db.Column(db.Integer, db.ForeignKey('schools.id'), nullable=False)
    year = db.Column(db.Integer, nullable=False)
    docente_id = db.Column(db.Integer, db.ForeignKey('carga_docentes.id'), nullable=False)
    bloque_id = db.Column(db.Integer, db.ForeignKey('carga_horario_bloques.id'), nullable=False)
    dia = db.Column(db.Integer, nullable=False)       # 0=Lunes .. 4=Viernes
    # Qué ocupa la celda: una asignación de la carga, o una etiqueta libre
    asignacion_id = db.Column(db.Integer, db.ForeignKey('carga_asignaciones.id'), nullable=True)
    # Letra concreta del curso: una asignación "8° A,B,C" ocupa celdas distintas
    # para A, para B y para C, porque el docente no puede estar en las tres a la vez
    letra = db.Column(db.String(5))
    etiqueta_libre = db.Column(db.String(120))        # ALMUERZO, PERMANENCIA, CONSEJO...

    asignacion = db.relationship('CargaAsignacion', foreign_keys=[asignacion_id])
    bloque = db.relationship('HorarioBloque', foreign_keys=[bloque_id])

    __table_args__ = (
        db.UniqueConstraint('docente_id', 'bloque_id', 'dia', name='uq_horario_celda'),
    )

    def texto(self):
        if self.asignacion:
            a = self.asignacion
            nombre = a.nombre_asignatura()
            if not nombre:
                nombre = {
                    'disponibilidad': 'DISPONIBILIDAD', 'toma_contacto': 'TOMA DE CONTACTO',
                    'orientacion': 'ORIENTACIÓN', 'jefatura': 'TRABAJO DE JEFATURA',
                    'jefe_departamento': 'JEFE DE DEPARTAMENTO',
                }.get(a.tipo, a.tipo.upper())
            nivel = a.demanda.nivel if a.demanda else ''
            # Si la celda fija una letra se muestra solo ese curso
            cursos = self.letra or (a.letras or '').replace(',', ', ')
            detalle = f"{nivel} {cursos}".strip()
            return f"{nombre}{(' ' + detalle) if detalle else ''}"
        return self.etiqueta_libre or ''

    def to_dict(self):
        return {
            'id': self.id, 'docente_id': self.docente_id, 'bloque_id': self.bloque_id,
            'dia': self.dia, 'asignacion_id': self.asignacion_id,
            'letra': self.letra,
            'etiqueta_libre': self.etiqueta_libre, 'texto': self.texto(),
            'tipo': self.asignacion.tipo if self.asignacion else 'libre',
        }


class SolicitudDemo(db.Model):
    """Solicitud de demo enviada desde el sitio público de Recreo Edu."""
    __tablename__ = 'solicitudes_demo'
    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(200), nullable=False)
    email = db.Column(db.String(200), nullable=False)
    telefono = db.Column(db.String(50))
    colegio = db.Column(db.String(200))
    mensaje = db.Column(db.Text)
    origen = db.Column(db.String(60), default='sitio')
    atendida = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {
            'id': self.id, 'nombre': self.nombre, 'email': self.email,
            'telefono': self.telefono, 'colegio': self.colegio,
            'mensaje': self.mensaje, 'origen': self.origen,
            'atendida': self.atendida,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }


# ── Informe de personalidad ─────────────────────────────────────────────────
# Pauta de desarrollo personal y social que el profesor jefe llena por
# semestre. Las áreas y criterios son del colegio (se agregan o desactivan
# sin perder lo ya respondido); las respuestas son por alumno, año y semestre.

PERSONALIDAD_ESCALA = (
    ('S', 'Siempre'), ('G', 'Generalmente'), ('AV', 'A Veces'),
    ('N', 'Nunca'), ('NO', 'No Observado'),
)
PERSONALIDAD_VALORES = tuple(k for k, _ in PERSONALIDAD_ESCALA)

# Pauta con la que parte cada colegio (la del formulario de la Escuela Franz Liszt)
PERSONALIDAD_PAUTA_BASE = [
    ('Relaciones Interpersonales', [
        'Mantiene un actitud respetuosa y lenguaje adecuado.',
        'Demuestra aceptación, respeto y preocupación por los demás y su entorno.',
        'Reconoce sus errores y actúa en consecuencia.',
        'Relata con veracidad situaciones en las que se ve involucrado.',
    ]),
    ('Crecimiento Personal', [
        'Manifiesta autocontrol en su actuar.',
        'Es perseverante frente a nuevos desafíos, limitaciones o dificultades.',
        'Demuestra seguridad y confianza en su modo de actuar.',
        'Su presentación personal cumple con lo planteado en nuestros Reglamentos.',
        'Acepta sugerencias y reconoce situaciones de mejora para su crecimiento personal.',
    ]),
    ('Participación', [
        'Cumple de manera puntual con sus evaluaciones, tareas, materiales y otros compromisos escolares.',
        'Realiza y finaliza sus actividades en el tiempo acordado para ello.',
        'Se presenta diariamente con los útiles necesarios para cada clase.',
        'Dadas las instrucciones, es capaz de realizar su trabajo en forma autónoma.',
        'Expresa adecuadamente sus ideas y opiniones con argumentos claros y respetuosos.',
        'Acepta, cumple y respeta los acuerdos de cada clase y normas establecidas por el Colegio.',
        'Participa de forma activa y comprometida en las clases y actividades escolares.',
    ]),
    ('Participación de los Padres, Madres y/o Apoderados(as)', [
        'Asiste a Reuniones de Apoderados(as) y Citaciones cada vez que es requerido.',
        'Cumple con los materiales que su pupilo(a) necesita para su quehacer escolar.',
        'Manifiesta una actitud de respeto hacia todos los/las integrantes de la Comunidad Educativa.',
        'Presenta oportunamente justificativos, licencias médicas o informes requeridos.',
        'Respeta el Conducto Regular, Proyecto Educativo y normas del Establecimiento.',
        'Cumple puntualmente con el horario de entrada y salida de clases de su pupilo(a).',
        'Cumple con compromisos y/o sugerencias del Personal del Establecimiento.',
    ]),
]


class PersonalidadArea(db.Model):
    __tablename__ = 'personalidad_areas'
    id = db.Column(db.Integer, primary_key=True)
    school_id = db.Column(db.Integer, db.ForeignKey('schools.id'), nullable=False, index=True)
    nombre = db.Column(db.String(200), nullable=False)
    orden = db.Column(db.Integer, default=0)
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    criterios = db.relationship('PersonalidadCriterio', backref='area', lazy=True,
                                order_by='PersonalidadCriterio.orden')


class PersonalidadCriterio(db.Model):
    __tablename__ = 'personalidad_criterios'
    id = db.Column(db.Integer, primary_key=True)
    school_id = db.Column(db.Integer, db.ForeignKey('schools.id'), nullable=False, index=True)
    area_id = db.Column(db.Integer, db.ForeignKey('personalidad_areas.id'), nullable=False, index=True)
    texto = db.Column(db.Text, nullable=False)
    orden = db.Column(db.Integer, default=0)
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class PersonalidadRespuesta(db.Model):
    __tablename__ = 'personalidad_respuestas'
    __table_args__ = (db.UniqueConstraint('student_id', 'criterio_id', 'year', 'semestre',
                                          name='uq_personalidad_respuesta'),)
    id = db.Column(db.Integer, primary_key=True)
    school_id = db.Column(db.Integer, db.ForeignKey('schools.id'), nullable=False, index=True)
    student_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    criterio_id = db.Column(db.Integer, db.ForeignKey('personalidad_criterios.id'), nullable=False)
    year = db.Column(db.Integer, nullable=False)
    semestre = db.Column(db.Integer, nullable=False)          # 1 | 2
    valor = db.Column(db.String(3), nullable=False)           # S | G | AV | N | NO
    updated_by = db.Column(db.Integer, db.ForeignKey('users.id'))
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class PersonalidadObservacion(db.Model):
    __tablename__ = 'personalidad_observaciones'
    __table_args__ = (db.UniqueConstraint('student_id', 'year', 'semestre',
                                          name='uq_personalidad_observacion'),)
    id = db.Column(db.Integer, primary_key=True)
    school_id = db.Column(db.Integer, db.ForeignKey('schools.id'), nullable=False, index=True)
    student_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    year = db.Column(db.Integer, nullable=False)
    semestre = db.Column(db.Integer, nullable=False)
    texto = db.Column(db.Text)
    updated_by = db.Column(db.Integer, db.ForeignKey('users.id'))
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


def ensure_personalidad_pauta(school_id):
    """Carga la pauta base si el colegio aún no tiene áreas. No hace commit.
    Devuelve True si la creó."""
    if not school_id or PersonalidadArea.query.filter_by(school_id=school_id).first():
        return False
    for i, (nombre, criterios) in enumerate(PERSONALIDAD_PAUTA_BASE, start=1):
        area = PersonalidadArea(school_id=school_id, nombre=nombre, orden=i)
        db.session.add(area)
        db.session.flush()
        for j, texto in enumerate(criterios, start=1):
            db.session.add(PersonalidadCriterio(school_id=school_id, area_id=area.id,
                                                texto=texto, orden=j))
    return True


# Sincroniza is_active/status de las matrículas antes de cada flush
from sqlalchemy import event as _sa_event
from sqlalchemy.orm import Session as _SaSession
_sa_event.listen(_SaSession, 'before_flush', _sync_enrollment_flags)


class CertificadoEmitido(db.Model):
    """Certificado oficial emitido a un alumno. El número es correlativo por colegio, tipo y año."""
    __tablename__ = 'certificados_emitidos'
    id = db.Column(db.Integer, primary_key=True)
    school_id = db.Column(db.Integer, db.ForeignKey('schools.id'), nullable=False, index=True)
    student_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    tipo = db.Column(db.String(40), nullable=False)          # alumno_regular
    year = db.Column(db.Integer, nullable=False)
    numero = db.Column(db.Integer, nullable=False)
    jornada = db.Column(db.String(60))
    matricula_numero = db.Column(db.String(50))
    ciudad = db.Column(db.String(60))
    emitido_por = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class AceptacionContrato(db.Model):
    """Aceptación en línea del acuerdo de suscripción por el admin del colegio.
    Guarda una copia del texto y del plan/forma de pago que se aceptaron."""
    __tablename__ = 'aceptaciones_contrato'
    id = db.Column(db.Integer, primary_key=True)
    school_id = db.Column(db.Integer, db.ForeignKey('schools.id'), nullable=False, index=True)
    version = db.Column(db.String(10), nullable=False)
    plan_nombre = db.Column(db.String(100))
    plan_monto = db.Column(db.Integer)
    plan_uf = db.Column(db.Float)
    plan_frecuencia = db.Column(db.String(10))
    forma_pago = db.Column(db.String(100))
    aceptado_por_nombre = db.Column(db.String(150), nullable=False)
    aceptado_por_email = db.Column(db.String(200))
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    ip = db.Column(db.String(64))
    texto = db.Column(db.Text, nullable=False)
    huella = db.Column(db.String(64), nullable=False)   # sha256 del texto + datos de la firma
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    # Contrafirma del proveedor (superadmin de la plataforma)
    contrafirma_nombre = db.Column(db.String(150))
    contrafirma_cargo = db.Column(db.String(120))
    contrafirma_at = db.Column(db.DateTime)
    contrafirma_por = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)

    def to_dict(self):
        return {
            'version': self.version, 'plan_nombre': self.plan_nombre,
            'plan_monto': self.plan_monto, 'plan_uf': self.plan_uf,
            'plan_frecuencia': self.plan_frecuencia, 'forma_pago': self.forma_pago,
            'aceptado_por_nombre': self.aceptado_por_nombre,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'huella': self.huella,
            'contrafirma_nombre': self.contrafirma_nombre,
            'contrafirma_cargo': self.contrafirma_cargo,
            'contrafirma_at': self.contrafirma_at.isoformat() if self.contrafirma_at else None,
        }


class PlanCatalogo(db.Model):
    """Planes que ofrece la plataforma. Al colegio se le copian los valores, así
    que cambiar el catálogo no le cambia el plan a nadie."""
    __tablename__ = 'planes_catalogo'
    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(100), nullable=False)
    monto = db.Column(db.Integer)                      # CLP por período; NULL = por definir
    monto_uf = db.Column(db.Float)                     # tramo: UF al mes para ese rango de usuarios
    usuarios_min = db.Column(db.Integer)
    usuarios_max = db.Column(db.Integer)
    frecuencia = db.Column(db.String(10), default='mensual', nullable=False)
    dias_prueba = db.Column(db.Integer, default=30, nullable=False)
    descripcion = db.Column(db.Text)
    activo = db.Column(db.Boolean, default=True, nullable=False)
    predeterminado = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    @classmethod
    def vigente(cls):
        """El plan con que parten los colegios nuevos (puede no haber)."""
        return cls.query.filter_by(predeterminado=True, activo=True).order_by(cls.id).first()

    @classmethod
    def tramos_activos(cls):
        return cls.query.filter(cls.activo.is_(True), cls.monto_uf.isnot(None))\
            .order_by(cls.usuarios_min).all()

    @classmethod
    def tramo_para(cls, usuarios):
        """El tramo activo que cubre esa cantidad de usuarios, o None si no hay."""
        n = max(usuarios, 1)
        return cls.query.filter(cls.activo.is_(True), cls.monto_uf.isnot(None),
                                cls.usuarios_min <= n, cls.usuarios_max >= n)\
            .order_by(cls.usuarios_min).first()

    def to_dict(self):
        return {
            'id': self.id, 'nombre': self.nombre, 'monto': self.monto,
            'monto_uf': self.monto_uf, 'usuarios_min': self.usuarios_min,
            'usuarios_max': self.usuarios_max,
            'frecuencia': self.frecuencia, 'dias_prueba': self.dias_prueba,
            'descripcion': self.descripcion, 'activo': bool(self.activo),
            'predeterminado': bool(self.predeterminado),
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }


class AjusteSuscripcion(db.Model):
    """Cambio de monto de una suscripción por tramo o UF (servicios/ajuste_suscripciones.py).
    estado: enviando | avisado | aplicado | cancelado | revision"""
    __tablename__ = 'ajustes_suscripcion'
    __table_args__ = (db.UniqueConstraint('school_id', 'periodo', name='uq_ajuste_colegio_periodo'),)
    id = db.Column(db.Integer, primary_key=True)
    school_id = db.Column(db.Integer, db.ForeignKey('schools.id'), nullable=False, index=True)
    subscription_id = db.Column(db.Integer, db.ForeignKey('subscriptions.id'), nullable=False)
    periodo = db.Column(db.String(7), nullable=False)      # AAAA-MM
    estado = db.Column(db.String(20), nullable=False)
    monto_anterior = db.Column(db.Integer, nullable=False)
    monto_nuevo = db.Column(db.Integer)                    # NULL: sobre el último tramo
    usuarios = db.Column(db.Integer)
    tramo_nombre = db.Column(db.String(100))
    uf_tramo = db.Column(db.Float)
    uf_valor = db.Column(db.Float)
    aplicar_desde = db.Column(db.Date, nullable=False)
    avisado_at = db.Column(db.DateTime)
    aplicado_at = db.Column(db.DateTime)
    error = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        school = db.session.get(School, self.school_id)
        return {
            'id': self.id, 'school_id': self.school_id, 'colegio': school.name if school else None,
            'periodo': self.periodo, 'estado': self.estado, 'monto_anterior': self.monto_anterior,
            'monto_nuevo': self.monto_nuevo, 'usuarios': self.usuarios, 'tramo': self.tramo_nombre,
            'aplicar_desde': self.aplicar_desde.isoformat() if self.aplicar_desde else None,
            'avisado_at': self.avisado_at.isoformat() if self.avisado_at else None,
            'aplicado_at': self.aplicado_at.isoformat() if self.aplicado_at else None,
            'error': self.error,
        }


class DatoEjemplo(db.Model):
    """Qué filas son datos de ejemplo. Borrarlos se decide con esta lista y no
    adivinando por nombres: lo que no está acá es del colegio y no se toca."""
    __tablename__ = 'datos_ejemplo'
    id = db.Column(db.Integer, primary_key=True)
    school_id = db.Column(db.Integer, db.ForeignKey('schools.id'), nullable=False, index=True)
    tabla = db.Column(db.String(50), nullable=False)
    registro_id = db.Column(db.Integer, nullable=False)


class Asistencia(db.Model):
    """Asistencia diaria de un alumno en su curso.

    Una fila por alumno, curso y día. estado: 'P' presente, 'A' ausente.
    Sin fila = día aún no registrado.
    """
    __tablename__ = 'asistencias'
    __table_args__ = (db.UniqueConstraint('student_id', 'course_id', 'fecha',
                                          name='uq_asistencia_alumno_dia'),)
    id = db.Column(db.Integer, primary_key=True)
    school_id = db.Column(db.Integer, db.ForeignKey('schools.id'), nullable=False, index=True)
    course_id = db.Column(db.Integer, db.ForeignKey('courses.id'), nullable=False, index=True)
    student_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    fecha = db.Column(db.Date, nullable=False, index=True)
    estado = db.Column(db.String(1), nullable=False, default='P')
    registrado_por = db.Column(db.Integer, db.ForeignKey('users.id'))
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


ASISTENCIA_ESTADOS = ('P', 'A')


# ── Cobros del colegio a las familias (matrícula, centro de padres, mensualidades) ──

# clave → (nombre, es mensual)
CONCEPTOS_COBRO = {
    'matricula': ('Matrícula', False),
    'cpa': ('Centro de padres', False),
    'colegiatura': ('Colegiatura mensual', True),
    'cpa_mensual': ('Cuota mensual centro de padres', True),
}


class CobroConcepto(db.Model):
    """Valor de un concepto de cobro para un año. Solo los activos se cobran al alumno."""
    __tablename__ = 'cobro_conceptos'
    __table_args__ = (db.UniqueConstraint('school_id', 'year', 'concepto', name='uq_cobro_concepto'),)
    id = db.Column(db.Integer, primary_key=True)
    school_id = db.Column(db.Integer, db.ForeignKey('schools.id'), nullable=False, index=True)
    year = db.Column(db.Integer, nullable=False)
    concepto = db.Column(db.String(20), nullable=False)    # clave de CONCEPTOS_COBRO
    monto = db.Column(db.Integer, default=0)                # CLP (por cuota si es mensual)
    activo = db.Column(db.Boolean, default=False)
    cuotas = db.Column(db.Integer, default=10)              # solo mensuales
    mes_inicio = db.Column(db.Integer, default=3)           # 3 = marzo
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class PagoAlumno(db.Model):
    """Pago registrado de un alumno. cuota = 0 en cobros únicos, 1..n en mensuales."""
    __tablename__ = 'pagos_alumno'
    id = db.Column(db.Integer, primary_key=True)
    school_id = db.Column(db.Integer, db.ForeignKey('schools.id'), nullable=False, index=True)
    student_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    year = db.Column(db.Integer, nullable=False, index=True)
    concepto = db.Column(db.String(20), nullable=False)
    cuota = db.Column(db.Integer, default=0)
    monto = db.Column(db.Integer, nullable=False)
    fecha = db.Column(db.Date, nullable=False)
    medio = db.Column(db.String(30))                        # Efectivo | Transferencia | ...
    nota = db.Column(db.String(300))
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
