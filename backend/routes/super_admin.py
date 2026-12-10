"""
Rutas exclusivas del Super Administrador.
Permiten gestionar todos los colegios, sus planes y suscripciones.
"""
from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required, get_jwt
from models import db, School, User, Subscription, Period, PlanCatalogo, ROLES_FACTURABLES
from routes.payments import (FRECUENCIAS, cambiar_fin_prueba, guardar_plan, leer_fin_prueba,
                             plan_payload)
from servicios import mercadopago as mp
from servicios.prueba import suscrito
from datetime import datetime, timedelta, date
from functools import wraps

super_admin_bp = Blueprint('super_admin', __name__)


def require_super_admin(fn):
    """Decorador: solo permite acceso al rol super_admin."""
    @wraps(fn)
    @jwt_required()
    def wrapper(*args, **kwargs):
        claims = get_jwt()
        if claims.get('role') != 'super_admin':
            return jsonify({'error': 'Acceso denegado. Se requiere rol super_admin.'}), 403
        return fn(*args, **kwargs)
    return wrapper


# ── Estadísticas globales ────────────────────────────────────────────────────
@super_admin_bp.route('/stats', methods=['GET'])
@require_super_admin
def get_stats():
    total_schools = School.query.count()
    active_schools = School.query.filter_by(is_active=True).count()
    paid_schools = School.query.filter_by(plan='paid', plan_status='active').count()
    free_schools = School.query.filter_by(plan='free').count()
    total_users = User.query.filter(User.role != 'super_admin').count()
    active_subscriptions = Subscription.query.filter_by(status='authorized').count()

    return jsonify({
        'total_schools': total_schools,
        'active_schools': active_schools,
        'paid_schools': paid_schools,
        'free_schools': free_schools,
        'total_users': total_users,
        'active_subscriptions': active_subscriptions,
    }), 200


@super_admin_bp.route('/onboarding', methods=['GET'])
@require_super_admin
def onboarding_de_todos():
    """Avance de puesta en marcha de cada colegio.

    Reusa el mismo cálculo que ve el administrador del colegio, para que no
    haya dos verdades sobre el mismo avance.
    """
    from routes.onboarding import _calcular, _year_de

    filas = []
    for s in School.query.order_by(School.name).all():
        year = _year_de(s)
        pasos = _calcular(s, year)
        completos = sum(1 for p in pasos if p['estado'] == 'completo')
        trabado = next((p['titulo'] for p in pasos
                        if not p['opcional'] and p['estado'] != 'completo'), None)
        filas.append({
            'id': s.id, 'name': s.name, 'is_active': s.is_active,
            'year': year,
            'pct': round(completos / len(pasos) * 100),
            'completos': completos, 'total': len(pasos),
            'docentes_pueden_entrar': next(
                p['estado'] == 'completo' for p in pasos if p['clave'] == 'equipo'),
            'siguiente_paso': trabado,
            'cerrado_at': (s.onboarding_cerrado_at.isoformat()
                           if s.onboarding_cerrado_at else None),
        })
    return jsonify({'colegios': filas}), 200


# ── Gestión de Colegios ──────────────────────────────────────────────────────
@super_admin_bp.route('/schools', methods=['GET'])
@require_super_admin
def list_schools():
    schools = School.query.order_by(School.created_at.desc()).all()
    return jsonify([s.to_dict() for s in schools]), 200


@super_admin_bp.route('/schools', methods=['POST'])
@require_super_admin
def create_school():
    data = request.get_json()
    if not data.get('name'):
        return jsonify({'error': 'El nombre del colegio es requerido'}), 400

    # Verificar RUT duplicado
    if data.get('rut'):
        existing = School.query.filter_by(rut=data['rut']).first()
        if existing:
            return jsonify({'error': 'Ya existe un colegio con ese RUT'}), 409

    plan = data.get('plan', 'free')

    school = School(
        name=data['name'],
        rut=data.get('rut'),
        address=data.get('address'),
        phone=data.get('phone'),
        email=data.get('email'),
        website=data.get('website'),
        rector=data.get('rector'),
        subtitulo=data.get('subtitulo'),
        rbd=data.get('rbd'), resolucion=data.get('resolucion'),
        primary_color=data.get('primary_color', '#2563EB'),
        secondary_color=data.get('secondary_color', '#1E40AF'),
        accent_color=data.get('accent_color', '#3B82F6'),
        plan=plan,
        plan_status='active',
        is_active=True,
    )

    # Si es de pago, marcar vencimiento inicial (sin suscripción activa aún)
    if plan == 'paid':
        school.subscription_expires_at = datetime.utcnow() + timedelta(days=30)

    db.session.add(school)
    db.session.flush()

    # Crear admin inicial del colegio si se proporcionan datos
    admin_email = data.get('admin_email')
    admin_password = data.get('admin_password', 'colegio123')
    if admin_email:
        admin = User(
            school_id=school.id,
            email=admin_email,
            first_name=data.get('admin_first_name', 'Administrador'),
            last_name=data.get('admin_last_name', school.name),
            role='admin',
        )
        admin.set_password(admin_password)
        db.session.add(admin)

    db.session.commit()

    # Crear 2 períodos por defecto (en transacción separada para no bloquear la creación)
    try:
        _create_default_periods(school.id)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        print(f"[warn] No se pudieron crear períodos para colegio {school.id}: {e}")

    return jsonify(school.to_dict()), 201


def _create_default_periods(school_id):
    """Crea Semestre 1 y Semestre 2 para el año actual si no existen."""
    year = datetime.utcnow().year
    existing = Period.query.filter_by(school_id=school_id, year=year).count()
    if existing > 0:
        return
    periods = [
        Period(school_id=school_id, name=f'Semestre 1 {year}', period_type='semestral',
               year=year, number=1, is_active=True,
               start_date=date(year, 3, 1), end_date=date(year, 7, 31)),
        Period(school_id=school_id, name=f'Semestre 2 {year}', period_type='semestral',
               year=year, number=2, is_active=True,
               start_date=date(year, 8, 1), end_date=date(year, 12, 31)),
    ]
    for p in periods:
        db.session.add(p)


@super_admin_bp.route('/schools/<int:school_id>', methods=['GET'])
@require_super_admin
def get_school(school_id):
    school = School.query.get_or_404(school_id)
    data = school.to_dict()
    # Incluir últimas suscripciones
    subs = Subscription.query.filter_by(school_id=school_id).order_by(Subscription.created_at.desc()).limit(5).all()
    data['subscriptions'] = [s.to_dict() for s in subs]

    # Usuarios del colegio. Solo los facturables van en la lista principal;
    # alumnos y apoderados se informan como total, no se enumeran.
    from models import ROLES_FACTURABLES
    usuarios = User.query.filter_by(school_id=school_id)\
        .order_by(User.role, User.last_name, User.first_name).all()
    data['usuarios'] = [{
        'id': u.id, 'nombre': f'{u.first_name} {u.last_name}',
        'email': u.email, 'rut': u.rut, 'role': u.role,
        'is_active': u.is_active, 'last_login': u.last_login.isoformat() if u.last_login else None,
    } for u in usuarios if u.role in ROLES_FACTURABLES]
    data['otros_usuarios'] = {
        'alumnos': sum(1 for u in usuarios if u.role == 'alumno' and u.is_active),
        'apoderados': sum(1 for u in usuarios if u.role == 'apoderado' and u.is_active),
    }
    return jsonify(data), 200


@super_admin_bp.route('/schools/<int:school_id>', methods=['PUT'])
@require_super_admin
def update_school(school_id):
    school = School.query.get_or_404(school_id)
    data = request.get_json()

    for field in ['name', 'rut', 'address', 'phone', 'email', 'website',
                  'rector', 'subtitulo', 'rbd', 'resolucion', 'primary_color', 'secondary_color', 'accent_color',
                  'is_active', 'plan', 'plan_status']:
        if field in data:
            setattr(school, field, data[field])

    if 'subscription_expires_at' in data and data['subscription_expires_at']:
        school.subscription_expires_at = datetime.fromisoformat(data['subscription_expires_at'])

    db.session.commit()

    # Crear usuario admin adicional si se proporcionan datos
    admin_email = data.get('admin_email', '').strip()
    if admin_email:
        if User.query.filter_by(email=admin_email).first():
            return jsonify({'error': f'El email {admin_email} ya está registrado'}), 400
        admin = User(
            school_id=school.id,
            email=admin_email,
            first_name=data.get('admin_first_name', 'Administrador'),
            last_name=data.get('admin_last_name', school.name),
            role=data.get('admin_role', 'admin'),
        )
        admin.set_password(data.get('admin_password', 'colegio123'))
        db.session.add(admin)
        db.session.commit()

    return jsonify(school.to_dict()), 200


@super_admin_bp.route('/schools/<int:school_id>/toggle-active', methods=['POST'])
@require_super_admin
def toggle_school_active(school_id):
    school = School.query.get_or_404(school_id)
    school.is_active = not school.is_active
    db.session.commit()
    return jsonify({'is_active': school.is_active, 'message': f"Colegio {'activado' if school.is_active else 'desactivado'}"}), 200


@super_admin_bp.route('/schools/<int:school_id>/set-plan', methods=['POST'])
@require_super_admin
def set_school_plan(school_id):
    """Cambia manualmente el plan de un colegio (útil para pruebas o ajustes manuales)."""
    school = School.query.get_or_404(school_id)
    data = request.get_json()
    plan = data.get('plan', 'free')
    months = data.get('months', 1)

    school.plan = plan
    school.plan_status = 'active'
    if plan == 'paid':
        school.subscription_expires_at = datetime.utcnow() + timedelta(days=30 * months)
    else:
        school.subscription_expires_at = None

    db.session.commit()
    return jsonify(school.to_dict()), 200


# ── Gestión de Suscripciones ─────────────────────────────────────────────────
@super_admin_bp.route('/subscriptions', methods=['GET'])
@require_super_admin
def list_subscriptions():
    subs = Subscription.query.order_by(Subscription.created_at.desc()).all()
    return jsonify([s.to_dict() for s in subs]), 200


@super_admin_bp.route('/subscriptions/<int:sub_id>', methods=['GET'])
@require_super_admin
def get_subscription(sub_id):
    sub = Subscription.query.get_or_404(sub_id)
    return jsonify(sub.to_dict()), 200


# ── Gestión de Super Admins ──────────────────────────────────────────────────
@super_admin_bp.route('/admins', methods=['GET'])
@require_super_admin
def list_super_admins():
    admins = User.query.filter_by(role='super_admin').all()
    return jsonify([a.to_dict() for a in admins]), 200


@super_admin_bp.route('/admins', methods=['POST'])
@require_super_admin
def create_super_admin():
    data = request.get_json()
    if not data.get('email') or not data.get('password'):
        return jsonify({'error': 'Email y contraseña son requeridos'}), 400

    if User.query.filter_by(email=data['email']).first():
        return jsonify({'error': 'Ya existe un usuario con ese email'}), 409

    admin = User(
        school_id=None,
        email=data['email'].lower().strip(),
        first_name=data.get('first_name', 'Super'),
        last_name=data.get('last_name', 'Admin'),
        role='super_admin',
    )
    admin.set_password(data['password'])
    db.session.add(admin)
    db.session.commit()
    return jsonify(admin.to_dict()), 201


@super_admin_bp.route('/schools/<int:school_id>/ensure-periods', methods=['POST'])
@require_super_admin
def ensure_periods(school_id):
    """Crea períodos por defecto en un colegio que no los tiene."""
    School.query.get_or_404(school_id)
    _create_default_periods(school_id)
    db.session.commit()
    periods = Period.query.filter_by(school_id=school_id).all()
    return jsonify([p.to_dict() for p in periods]), 200


@super_admin_bp.route('/schools/ensure-all-periods', methods=['POST'])
@require_super_admin
def ensure_all_periods():
    """Crea períodos por defecto en TODOS los colegios que no los tengan."""
    schools = School.query.all()
    updated = []
    for s in schools:
        year = datetime.utcnow().year
        existing = Period.query.filter_by(school_id=s.id, year=year).count()
        if existing == 0:
            _create_default_periods(s.id)
            updated.append(s.name)
    db.session.commit()
    return jsonify({'updated': updated, 'count': len(updated)}), 200


@super_admin_bp.route('/schools/<int:school_id>/create-user', methods=['POST'])
@require_super_admin
def create_user_for_school(school_id):
    """Crea un usuario en cualquier colegio (solo super_admin)."""
    School.query.get_or_404(school_id)
    data = request.get_json()
    if not data.get('email') or not data.get('password'):
        return jsonify({'error': 'Email y contraseña son requeridos'}), 400
    if User.query.filter_by(email=data['email'].lower().strip()).first():
        return jsonify({'error': 'Ya existe un usuario con ese email'}), 409
    user = User(
        school_id=school_id,
        email=data['email'].lower().strip(),
        first_name=data.get('first_name', 'Usuario'),
        last_name=data.get('last_name', ''),
        role=data.get('role', 'admin'),
        phone=data.get('phone'),
        rut=data.get('rut'),
    )
    user.set_password(data['password'])
    db.session.add(user)
    db.session.commit()
    return jsonify(user.to_dict()), 201


@super_admin_bp.route('/schools/seed-franz-liszt', methods=['POST'])
@require_super_admin
def seed_franz_liszt():
    """Crea el colegio Franz Liszt si no existe."""
    from datetime import date as date_cls
    existing = School.query.filter(School.name.ilike('%franz liszt%')).first()
    if existing:
        return jsonify({'message': 'Ya existe', 'school': existing.to_dict()}), 200

    school = School(
        name='Colegio Franz Liszt',
        plan='free', plan_status='active', is_active=True,
        primary_color='#2563EB', secondary_color='#1E40AF', accent_color='#3B82F6',
    )
    db.session.add(school)
    db.session.flush()
    _create_default_periods(school.id)
    db.session.commit()
    return jsonify({'message': 'Creado', 'school': school.to_dict()}), 201


# ══════════════════════════════════════════════════════════════════════
#  USUARIOS DE TODOS LOS COLEGIOS
#  El super admin administra a quienes operan la plataforma: directivos,
#  administradores y docentes. Alumnos y apoderados los maneja el colegio.
# ══════════════════════════════════════════════════════════════════════

ROLES_GESTIONABLES = ('admin', 'directivo', 'profesor')


@super_admin_bp.route('/usuarios', methods=['GET'])
@require_super_admin
def listar_usuarios():
    """Usuarios operativos, con su colegio. Filtrable por colegio, rol o texto."""
    from models import ROLES_FACTURABLES

    q = User.query.filter(User.role.in_(ROLES_FACTURABLES))

    if request.args.get('school_id'):
        q = q.filter(User.school_id == request.args.get('school_id', type=int))
    if request.args.get('role'):
        q = q.filter(User.role == request.args.get('role'))

    buscar = (request.args.get('buscar') or '').strip()
    if buscar:
        patron = f'%{buscar}%'
        q = q.filter(db.or_(User.first_name.ilike(patron),
                            User.last_name.ilike(patron),
                            User.email.ilike(patron)))

    usuarios = q.order_by(User.school_id, User.role, User.last_name).all()
    colegios = {s.id: s.name for s in School.query.all()}

    return jsonify([{
        'id': u.id, 'nombre': u.first_name, 'apellido': u.last_name,
        'email': u.email, 'rut': u.rut, 'telefono': u.phone,
        'role': u.role, 'is_active': u.is_active,
        'school_id': u.school_id, 'colegio': colegios.get(u.school_id, '—'),
        'last_login': u.last_login.isoformat() if u.last_login else None,
        'created_at': u.created_at.isoformat() if u.created_at else None,
    } for u in usuarios]), 200


@super_admin_bp.route('/usuarios', methods=['POST'])
@require_super_admin
def crear_usuario():
    d = request.get_json() or {}
    email = (d.get('email') or '').strip().lower()
    nombre = (d.get('nombre') or '').strip()
    apellido = (d.get('apellido') or '').strip()
    rol = d.get('role', 'admin')

    if not email or not nombre or not apellido:
        return jsonify({'error': 'Nombre, apellido y correo son obligatorios'}), 400
    if rol not in ROLES_GESTIONABLES:
        return jsonify({'error': f'Rol no válido: {rol}'}), 400
    if User.query.filter_by(email=email).first():
        return jsonify({'error': f'El correo {email} ya está registrado'}), 400
    if not d.get('school_id'):
        return jsonify({'error': 'Hay que indicar el colegio'}), 400
    if not School.query.get(d['school_id']):
        return jsonify({'error': 'El colegio no existe'}), 404

    clave = d.get('password') or 'colegio123'
    u = User(school_id=d['school_id'], email=email, first_name=nombre,
             last_name=apellido, rut=(d.get('rut') or '').strip() or None,
             phone=(d.get('telefono') or '').strip() or None,
             role=rol, is_active=d.get('is_active', True))
    u.set_password(clave)
    db.session.add(u)
    db.session.commit()
    return jsonify({'ok': True, 'id': u.id, 'email': email}), 201


@super_admin_bp.route('/usuarios/<int:uid>', methods=['PUT'])
@require_super_admin
def actualizar_usuario(uid):
    u = User.query.get_or_404(uid)
    if u.role == 'super_admin':
        return jsonify({'error': 'El super admin no se edita desde aquí'}), 403
    d = request.get_json() or {}

    if 'email' in d:
        email = (d['email'] or '').strip().lower()
        if not email:
            return jsonify({'error': 'El correo no puede quedar vacío'}), 400
        otro = User.query.filter_by(email=email).first()
        if otro and otro.id != u.id:
            return jsonify({'error': f'El correo {email} ya está en uso'}), 400
        u.email = email

    for campo, destino in (('nombre', 'first_name'), ('apellido', 'last_name'),
                           ('rut', 'rut'), ('telefono', 'phone')):
        if campo in d:
            setattr(u, destino, (d[campo] or '').strip() or None)

    if 'role' in d:
        if d['role'] not in ROLES_GESTIONABLES:
            return jsonify({'error': f'Rol no válido: {d["role"]}'}), 400
        u.role = d['role']
    if 'school_id' in d and d['school_id']:
        if not School.query.get(d['school_id']):
            return jsonify({'error': 'El colegio no existe'}), 404
        u.school_id = d['school_id']
    if 'is_active' in d:
        u.is_active = bool(d['is_active'])
    if d.get('password'):
        u.set_password(d['password'])

    db.session.commit()
    return jsonify({'ok': True, 'id': u.id}), 200


@super_admin_bp.route('/usuarios/<int:uid>', methods=['DELETE'])
@require_super_admin
def desactivar_usuario(uid):
    """Baja lógica: conserva su historial de notas, anotaciones y carga."""
    u = User.query.get_or_404(uid)
    if u.role == 'super_admin':
        return jsonify({'error': 'El super admin no se desactiva desde aquí'}), 403
    u.is_active = False
    db.session.commit()
    return jsonify({'ok': True, 'mensaje': f'{u.first_name} {u.last_name} quedó sin acceso'}), 200


# ══════════════════════════════════════════════════════════════════════
#  CATÁLOGO DE PLANES Y PRUEBAS GRATIS
# ══════════════════════════════════════════════════════════════════════

def _leer_plan(d, plan=None):
    """Valida el cuerpo y devuelve (campos, error). En un PUT solo vienen algunos."""
    campos = {}
    if 'nombre' in d or plan is None:
        nombre = d.get('nombre')
        nombre = nombre.strip() if isinstance(nombre, str) else ''
        if not nombre or len(nombre) > 100:
            return None, 'El plan necesita un nombre de hasta 100 caracteres'
        campos['nombre'] = nombre
    if 'monto' in d:
        monto = d['monto']
        if monto in (None, ''):
            campos['monto'] = None
        else:
            try:
                valido = not isinstance(monto, bool) and int(monto) == float(monto) and 0 < int(monto) <= 1000000000
            except (TypeError, ValueError):
                valido = False
            if not valido:
                return None, 'El monto debe ser un número entero de pesos mayor que cero'
            campos['monto'] = int(monto)
    if 'monto_uf' in d:
        uf = d['monto_uf']
        if uf in (None, ''):
            campos['monto_uf'] = None
        else:
            try:
                valido = not isinstance(uf, bool) and 0 < float(uf) <= 1000
            except (TypeError, ValueError):
                valido = False
            if not valido:
                return None, 'El valor en UF debe ser mayor que cero'
            campos['monto_uf'] = float(uf)
    for campo in ('usuarios_min', 'usuarios_max'):
        if campo in d:
            valor = d[campo]
            if valor in (None, ''):
                campos[campo] = None
            elif isinstance(valor, bool) or not isinstance(valor, int) or valor < 1:
                return None, 'La cantidad de usuarios debe ser un número entero mayor que cero'
            else:
                campos[campo] = valor
    if 'frecuencia' in d:
        if d['frecuencia'] not in FRECUENCIAS:
            return None, 'La frecuencia debe ser mensual o anual'
        campos['frecuencia'] = d['frecuencia']
    if 'dias_prueba' in d:
        dias = d['dias_prueba']
        try:
            valido = not isinstance(dias, bool) and int(dias) == float(dias) and 1 <= int(dias) <= mp.MAX_PRUEBA_DIAS
        except (TypeError, ValueError):
            valido = False
        if not valido:
            return None, 'Los días de prueba deben ir entre 1 y 365'
        campos['dias_prueba'] = int(dias)
    if 'descripcion' in d:
        campos['descripcion'] = (str(d['descripcion']).strip() or None) if d['descripcion'] else None
    for bandera in ('activo', 'predeterminado'):
        if bandera in d:
            campos[bandera] = bool(d[bandera])
    return campos, None


def _problema_de_tramo(campos, plan=None):
    """Un plan es un tramo en UF o tiene un monto fijo, y los tramos activos no se pisan."""
    valor = lambda k, defecto=None: campos.get(k, getattr(plan, k, defecto) if plan else defecto)
    uf, desde, hasta = valor('monto_uf'), valor('usuarios_min'), valor('usuarios_max')
    if uf is None and desde is None and hasta is None:
        return None
    if uf is None or desde is None or hasta is None:
        return 'Un tramo necesita su valor en UF y los usuarios desde y hasta'
    if valor('monto'):
        return 'Un plan tiene un monto en pesos o un valor en UF, no ambos'
    if valor('frecuencia', 'mensual') != 'mensual':
        return 'Los tramos en UF se cobran mensualmente'
    if desde > hasta:
        return 'Los usuarios "desde" no pueden superar a los usuarios "hasta"'
    if valor('activo', True):
        otros = PlanCatalogo.query.filter(PlanCatalogo.activo.is_(True),
                                          PlanCatalogo.monto_uf.isnot(None),
                                          PlanCatalogo.usuarios_min <= hasta,
                                          PlanCatalogo.usuarios_max >= desde)
        if plan is not None:
            otros = otros.filter(PlanCatalogo.id != plan.id)
        pisado = otros.first()
        if pisado:
            return f'Ese rango de usuarios se superpone con {pisado.nombre}'
    return None


def _dejar_unico_predeterminado(plan):
    PlanCatalogo.query.filter(PlanCatalogo.id != plan.id, PlanCatalogo.predeterminado.is_(True))\
        .update({'predeterminado': False}, synchronize_session='fetch')


@super_admin_bp.route('/planes', methods=['GET'])
@require_super_admin
def listar_planes():
    planes = PlanCatalogo.query.order_by(PlanCatalogo.activo.desc(), PlanCatalogo.id).all()
    return jsonify([p.to_dict() for p in planes]), 200


@super_admin_bp.route('/planes', methods=['POST'])
@require_super_admin
def crear_plan():
    campos, error = _leer_plan(request.get_json(silent=True) or {})
    error = error or _problema_de_tramo(campos)
    if error:
        return jsonify({'error': error}), 400
    plan = PlanCatalogo(**{'frecuencia': 'mensual', 'dias_prueba': 30, 'activo': True,
                           'predeterminado': False, **campos})
    if plan.predeterminado and not plan.activo:
        return jsonify({'error': 'Un plan desactivado no puede ser el predeterminado'}), 400
    db.session.add(plan)
    db.session.flush()
    if plan.predeterminado:
        _dejar_unico_predeterminado(plan)
    db.session.commit()
    return jsonify(plan.to_dict()), 201


@super_admin_bp.route('/planes/<int:plan_id>', methods=['PUT'])
@require_super_admin
def editar_plan(plan_id):
    plan = PlanCatalogo.query.get_or_404(plan_id)
    campos, error = _leer_plan(request.get_json(silent=True) or {}, plan)
    error = error or _problema_de_tramo(campos, plan)
    if error:
        return jsonify({'error': error}), 400
    activo = campos.get('activo', plan.activo)
    predeterminado = campos.get('predeterminado', plan.predeterminado)
    # Siempre debe haber uno con que partan los colegios nuevos
    if plan.predeterminado and not predeterminado:
        return jsonify({'error': 'Marca otro plan como predeterminado y este dejará de serlo'}), 400
    if predeterminado and not activo:
        return jsonify({'error': 'Un plan desactivado no puede ser el predeterminado'}), 400
    for campo, valor in campos.items():
        setattr(plan, campo, valor)
    if plan.predeterminado:
        _dejar_unico_predeterminado(plan)
    db.session.commit()
    return jsonify(plan.to_dict()), 200


@super_admin_bp.route('/planes/<int:plan_id>', methods=['DELETE'])
@require_super_admin
def desactivar_plan(plan_id):
    """Baja lógica. Los colegios conservan los valores que se les copiaron."""
    plan = PlanCatalogo.query.get_or_404(plan_id)
    if plan.predeterminado:
        return jsonify({'error': 'Marca otro plan como predeterminado antes de desactivar este'}), 409
    plan.activo = False
    db.session.commit()
    return jsonify(plan.to_dict()), 200


@super_admin_bp.route('/tramos', methods=['PUT'])
@require_super_admin
def guardar_tramos():
    """Reemplaza la escala completa en una transacción: mover un límite cambia dos tramos,
    y guardarlos de a uno pasaría por un estado con rangos superpuestos.

    {tramos: [{id?, usuarios_hasta, monto_uf}], dias_prueba?}. El primero parte en 1 y
    cada uno sigue al anterior, así que no quedan huecos ni rangos pisados.
    """
    d = request.get_json(silent=True) or {}
    filas = d.get('tramos')
    if not isinstance(filas, list) or not 1 <= len(filas) <= 20:
        return jsonify({'error': 'Define entre 1 y 20 tramos'}), 400

    escala, desde = [], 1
    for fila in filas:
        fila = fila if isinstance(fila, dict) else {}
        hasta, uf = fila.get('usuarios_hasta'), fila.get('monto_uf')
        if isinstance(hasta, bool) or not isinstance(hasta, int) or hasta < desde:
            return jsonify({'error': f'El tramo que parte en {desde} usuarios debe terminar '
                                     f'en {desde} o más'}), 400
        if isinstance(uf, bool) or not isinstance(uf, (int, float)) or not 0 < uf <= 1000:
            return jsonify({'error': f'El tramo que parte en {desde} usuarios necesita un '
                                     'valor en UF mayor que cero'}), 400
        escala.append((fila.get('id'), desde, hasta, round(float(uf), 2)))
        desde = hasta + 1

    actuales = {p.id: p for p in PlanCatalogo.tramos_activos()}
    dias = d.get('dias_prueba')
    if dias is None:
        dias = next(iter(actuales.values())).dias_prueba if actuales else 30
    elif isinstance(dias, bool) or not isinstance(dias, int) or not 1 <= dias <= mp.MAX_PRUEBA_DIAS:
        return jsonify({'error': 'Los días de prueba deben ir entre 1 y 365'}), 400

    usados = []
    for plan_id, inicio, fin, uf in escala:
        plan = actuales.pop(plan_id, None)
        if plan is None:
            plan = PlanCatalogo(activo=True, predeterminado=False, frecuencia='mensual',
                                descripcion='Se cuentan docentes y administradores; estudiantes '
                                            'y apoderados no se cobran.')
            db.session.add(plan)
        plan.nombre = '1 usuario' if inicio == fin == 1 else (
            f'{inicio} usuarios' if inicio == fin else f'{inicio} a {fin} usuarios')
        plan.usuarios_min, plan.usuarios_max, plan.monto_uf = inicio, fin, uf
        plan.dias_prueba = dias
        usados.append(plan)

    # Los que salieron de la escala se desactivan; si uno era el predeterminado, lo reemplaza el primero
    heredar = False
    for plan in actuales.values():
        heredar = heredar or plan.predeterminado
        plan.activo, plan.predeterminado = False, False
    if heredar:
        usados[0].predeterminado = True
    db.session.commit()
    return jsonify([p.to_dict() for p in PlanCatalogo.query.order_by(
        PlanCatalogo.activo.desc(), PlanCatalogo.id).all()]), 200


@super_admin_bp.route('/ajustes', methods=['GET'])
@require_super_admin
def listar_ajustes():
    from models import AjusteSuscripcion
    from servicios import ajuste_suscripciones as ajuste
    from servicios.correo import correo_configurado
    filas = AjusteSuscripcion.query.order_by(AjusteSuscripcion.created_at.desc()).limit(100).all()
    return jsonify({
        'automatico': ajuste.automatico_activo(), 'dias_aviso': ajuste.dias_de_aviso(),
        'mp_configurado': mp.configurado(), 'correo_configurado': correo_configurado(),
        'previsto': ajuste.vista_previa(), 'ajustes': [a.to_dict() for a in filas],
    }), 200


@super_admin_bp.route('/ajustes/revisar', methods=['POST'])
@require_super_admin
def revisar_ajustes():
    from servicios import ajuste_suscripciones as ajuste
    return jsonify(ajuste.revisar()), 200


@super_admin_bp.route('/ajustes/<int:ajuste_id>/cancelar', methods=['POST'])
@require_super_admin
def cancelar_ajuste(ajuste_id):
    from models import AjusteSuscripcion
    fila = AjusteSuscripcion.query.get_or_404(ajuste_id)
    if fila.estado not in ('avisado', 'revision'):
        return jsonify({'error': 'Ese ajuste ya no se puede cancelar'}), 409
    fila.estado = 'cancelado'
    db.session.commit()
    return jsonify(fila.to_dict()), 200


DIAS_POR_VENCER = 7
ESTADOS_PRUEBA = ('activa', 'por_vencer', 'vencida', 'suscrito')


def _estado_prueba(school, hoy):
    if suscrito(school):
        return 'suscrito'
    fin = school.trial_ends_at
    if fin and fin < hoy:
        return 'vencida'
    if fin and (fin - hoy).days + 1 <= DIAS_POR_VENCER:
        return 'por_vencer'
    return 'activa'


@super_admin_bp.route('/pruebas', methods=['GET'])
@require_super_admin
def listar_pruebas():
    """Colegios que se registraron solos, con el estado de su prueba."""
    filtro = request.args.get('estado')
    if filtro and filtro not in ESTADOS_PRUEBA:
        return jsonify({'error': 'Estado no válido'}), 400

    colegios = School.query.filter_by(origen='autoregistro').order_by(School.created_at.desc()).all()
    ids = [s.id for s in colegios]
    alumnos, accesos, admins = {}, {}, {}
    from servicios.tramos import usuarios_facturables
    if ids:
        alumnos = dict(db.session.query(User.school_id, db.func.count(User.id))
                       .filter(User.school_id.in_(ids), User.role == 'alumno', User.is_active.is_(True))
                       .group_by(User.school_id).all())
        accesos = dict(db.session.query(User.school_id, db.func.max(User.last_login))
                       .filter(User.school_id.in_(ids), User.role.in_(ROLES_FACTURABLES))
                       .group_by(User.school_id).all())
        for u in User.query.filter(User.school_id.in_(ids), User.role == 'admin').order_by(User.id.desc()).all():
            admins[u.school_id] = u.email     # el de menor id, quien lo creó, queda al final

    hoy = date.today()
    totales = {e: 0 for e in ESTADOS_PRUEBA}
    filas = []
    for s in colegios:
        estado = _estado_prueba(s, hoy)
        totales[estado] += 1
        if filtro and estado != filtro:
            continue
        ultimo = accesos.get(s.id)
        filas.append({
            'school_id': s.id, 'nombre': s.name, 'admin_email': admins.get(s.id),
            'creado': s.created_at.isoformat() if s.created_at else None,
            'plan_nombre': s.plan_nombre,
            'usuarios': usuarios_facturables(s),
            'trial_ends_at': s.trial_ends_at.isoformat() if s.trial_ends_at else None,
            'dias_restantes': mp.dias_de_prueba(s, hoy), 'estado': estado,
            'alumnos': alumnos.get(s.id, 0),
            'ultimo_acceso': ultimo.isoformat() if ultimo else None,
        })
    return jsonify({'pruebas': filas, 'totales': totales}), 200


@super_admin_bp.route('/schools/<int:school_id>/prueba', methods=['POST'])
@require_super_admin
def prorrogar_prueba(school_id):
    """{dias}: suma días a lo que queda, o desde hoy si ya venció. {trial_ends_at}: fecha."""
    school = School.query.get_or_404(school_id)
    d = request.get_json(silent=True) or {}
    hoy = date.today()
    if d.get('trial_ends_at'):
        fin, error = leer_fin_prueba(d['trial_ends_at'])
        if error:
            return jsonify({'error': error}), 400
        if fin < hoy:
            return jsonify({'error': 'La fecha de fin de prueba ya pasó'}), 400
    else:
        dias = d.get('dias')
        if isinstance(dias, bool) or not isinstance(dias, int) or not 1 <= dias <= mp.MAX_PRUEBA_DIAS:
            return jsonify({'error': 'Indica los días (1 a 365) o una fecha'}), 400
        base = max(school.trial_ends_at or hoy - timedelta(days=1), hoy - timedelta(days=1))
        fin = base + timedelta(days=dias)
        if (fin - hoy).days + 1 > mp.MAX_PRUEBA_DIAS:
            return jsonify({'error': 'Mercado Pago permite hasta 365 días de prueba'}), 400

    avisos = cambiar_fin_prueba(school, fin)
    db.session.commit()
    data = plan_payload(school, True)
    data['avisos'] = avisos
    return jsonify(data), 200


@super_admin_bp.route('/schools/<int:school_id>/aplicar-plan', methods=['POST'])
@require_super_admin
def aplicar_plan(school_id):
    """Copia un plan del catálogo al colegio. La fecha de fin de prueba no cambia."""
    school = School.query.get_or_404(school_id)
    d = request.get_json(silent=True) or {}
    from servicios.tramos import aplicar_tramo, monto_en_pesos
    if d.get('automatico') is True:
        school.plan_automatico = True
        aplicar_tramo(school)
        avisos = []
        if school.plan_monto:
            avisos = guardar_plan(school, school.plan_nombre, school.plan_monto,
                                  school.plan_frecuencia or 'mensual', school.trial_ends_at)
        db.session.commit()
        data = plan_payload(school, True)
        data['avisos'] = avisos
        return jsonify(data), 200

    plan_id = d.get('plan_id')
    plan = db.session.get(PlanCatalogo, plan_id) if isinstance(plan_id, int) else None
    if plan is None:
        return jsonify({'error': 'El plan no existe'}), 404
    if not plan.activo:
        return jsonify({'error': 'Ese plan está desactivado'}), 400
    monto = plan.monto
    if plan.monto_uf:
        monto = monto_en_pesos(plan.monto_uf)
        if monto is None:
            return jsonify({'error': 'No pudimos obtener el valor de la UF de hoy'}), 503
    if not monto:
        return jsonify({'error': 'Ese plan aún no tiene monto: defínelo antes de aplicarlo'}), 400
    # Elegido a mano: queda fijo aunque cambien los usuarios del colegio
    school.plan_automatico, school.plan_uf = False, plan.monto_uf
    avisos = guardar_plan(school, plan.nombre, monto, plan.frecuencia, school.trial_ends_at)
    db.session.commit()
    data = plan_payload(school, True)
    data['avisos'] = avisos
    return jsonify(data), 200
