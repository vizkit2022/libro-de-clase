"""Plan del colegio y su cobro con Mercado Pago (ver servicios/mercadopago.py).

  Super admin   GET/PUT /api/payments/schools/<id>/plan   define nombre, monto,
                frecuencia y fin de prueba; se sincroniza el plan en Mercado Pago.
  Colegio       GET /api/payments/plan                    lo que ve el admin
                POST /api/payments/plan/suscribir         link de suscripción
                POST /api/payments/plan/verificar         al volver de Mercado Pago
  Mercado Pago  POST /api/payments/mp-webhook             avisos de suscripción y cobros
  Khipu (PAC)   POST /api/payments/plan/suscribir {proveedor: 'khipu'}  mandato bancario
                POST /api/payments/khipu/webhook/suscripcion|cobro|cobro-error
  Super admin   POST /api/payments/schools/<id>/khipu/cobrar   cobra ahora el período
"""
import logging
from datetime import date, datetime, timedelta
from functools import wraps

from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required, get_jwt

from models import db, School, Subscription, SubscriptionPayment, User
from servicios import mercadopago as mp
from servicios import khipu

logger = logging.getLogger(__name__)
payments_bp = Blueprint('payments', __name__)

FRECUENCIAS = tuple(mp.FRECUENCIAS)


def require_super_admin(fn):
    @wraps(fn)
    @jwt_required()
    def wrapper(*args, **kwargs):
        if get_jwt().get('role') != 'super_admin':
            return jsonify({'error': 'Acceso denegado'}), 403
        return fn(*args, **kwargs)
    return wrapper


def require_colegio(roles=('admin', 'directivo')):
    def deco(fn):
        @wraps(fn)
        @jwt_required()
        def wrapper(*args, **kwargs):
            claims = get_jwt()
            if claims.get('role') not in roles or not claims.get('school_id'):
                return jsonify({'error': 'Sin permisos'}), 403
            return fn(*args, **kwargs)
        return wrapper
    return deco


def _error_mp(e):
    db.session.rollback()
    return jsonify({'error': str(e)}), (e.status if e.status in (400, 404, 503) else 502)


def _ajuste_avisado(school):
    from models import AjusteSuscripcion
    a = AjusteSuscripcion.query.filter_by(school_id=school.id, estado='avisado').first()
    if not a or not mp.suscripcion_vigente(school):
        return None
    return {'monto_nuevo': a.monto_nuevo, 'aplicar_desde': a.aplicar_desde.isoformat()}


def plan_payload(school, para_super_admin=False):
    from servicios.tramos import aplicar_tramo
    tramo = aplicar_tramo(school)
    estado = mp.actualizar_estado(school)
    db.session.commit()
    sub = mp.suscripcion_vigente(school) or Subscription.query.filter_by(school_id=school.id)\
        .order_by(Subscription.created_at.desc()).first()
    pagos = SubscriptionPayment.query.filter_by(school_id=school.id)\
        .order_by(SubscriptionPayment.created_at.desc()).limit(24).all()
    data = {
        'colegio': {'id': school.id, 'nombre': school.name},
        'plan': {
            'nombre': school.plan_nombre, 'monto': school.plan_monto, 'uf': school.plan_uf,
            'frecuencia': school.plan_frecuencia or 'mensual',
            'trial_ends_at': school.trial_ends_at.isoformat() if school.trial_ends_at else None,
            'dias_prueba': mp.dias_de_prueba(school),
        },
        'estado': estado,
        'tramo': tramo,
        'ajuste': _ajuste_avisado(school),
        'suscripcion': sub.to_dict() if sub else None,
        'pagos': [p.to_dict() for p in pagos],
        'mp_configurado': mp.configurado(),
        'khipu_configurado': khipu.configurado(),
        'vigente_hasta': (school.subscription_expires_at.isoformat()
                          if school.subscription_expires_at else None),
    }
    if para_super_admin:
        data['mp_plan_id'] = school.mp_plan_id
        data['init_point'] = school.mp_init_point
    return data


# ── Colegio ──────────────────────────────────────────────────────────────────

@payments_bp.route('/plan', methods=['GET'])
@require_colegio()
def ver_plan():
    school = School.query.get_or_404(get_jwt()['school_id'])
    return jsonify(plan_payload(school)), 200


@payments_bp.route('/plan/contrato', methods=['GET'])
@require_colegio()
def ver_contrato():
    """El acuerdo con el plan y la forma de pago de hoy, y si ya fue aceptado."""
    from servicios import contrato as ct
    school = School.query.get_or_404(get_jwt()['school_id'])
    plan = ct.plan_acordado(school)
    ultima = ct.aceptacion_vigente(school)
    return jsonify({'version': ct.VERSION, 'plan': plan,
                    'texto': ct.texto_contrato(school, plan),
                    'aceptado': ultima is not None,
                    'aceptacion': ultima.to_dict() if ultima else None}), 200


@payments_bp.route('/plan/contrato/aceptar', methods=['POST'])
@require_colegio(roles=('admin',))
def aceptar_contrato():
    """Body: {nombre, acepto: true}. Registra la aceptación del plan y forma de pago actuales."""
    from datetime import datetime as _dt
    from servicios import contrato as ct
    from flask_jwt_extended import get_jwt_identity
    school = School.query.get_or_404(get_jwt()['school_id'])
    data = request.get_json(silent=True) or {}
    nombre = ' '.join(str(data.get('nombre') or '').split())
    if data.get('acepto') is not True:
        return jsonify({'error': 'Marca la casilla para aceptar el acuerdo'}), 400
    if not (3 <= len(nombre) <= 150):
        return jsonify({'error': 'Escribe tu nombre completo'}), 400
    plan = ct.plan_acordado(school)
    if not plan['monto'] and not plan['uf']:
        return jsonify({'error': 'Tu plan aún no tiene un valor definido. Escríbenos para activarlo.'}), 400
    try:
        uid = int(get_jwt_identity()) if get_jwt_identity() else None
    except (TypeError, ValueError):
        uid = None
    usuario = db.session.get(User, uid) if uid else None
    a = ct.registrar_aceptacion(school, nombre, usuario.email if usuario else None, uid,
                                request.remote_addr, _dt.utcnow())
    db.session.commit()
    return jsonify({'aceptado': True, 'aceptacion': a.to_dict()}), 201


@payments_bp.route('/plan/suscribir', methods=['POST'])
@require_colegio(roles=('admin',))
def suscribir():
    """Actualiza la prueba restante en el plan de Mercado Pago y entrega el link."""
    school = School.query.get_or_404(get_jwt()['school_id'])
    from servicios.tramos import aplicar_tramo
    tramo = aplicar_tramo(school)
    if tramo and not tramo['uf_disponible']:
        db.session.rollback()
        return jsonify({'error': 'No pudimos obtener el valor de la UF de hoy. '
                                 'Inténtalo de nuevo en unos minutos.'}), 503
    if tramo and tramo['sobre_limite']:
        db.session.commit()
        return jsonify({'error': f"Con más de {tramo['tope']} usuarios el plan se conversa. "
                                 'Escríbenos y lo dejamos listo.'}), 400
    if not school.plan_monto:
        return jsonify({'error': 'Tu colegio aún no tiene un plan asignado. '
                                 'Escríbenos para activarlo.'}), 400
    from servicios.contrato import aceptacion_vigente
    if not aceptacion_vigente(school):
        return jsonify({'error': 'Antes de suscribirte, acepta el acuerdo de servicio '
                                 'para este plan.', 'codigo': 'contrato_pendiente'}), 409
    if mp.suscripcion_vigente(school):
        return jsonify({'error': 'El colegio ya tiene una suscripción activa'}), 409
    data = request.get_json(silent=True) or {}
    if data.get('proveedor') == 'khipu':
        email = (data.get('email') or '').strip()
        if not email:
            from flask_jwt_extended import get_jwt_identity
            u = db.session.get(User, int(get_jwt_identity())) if get_jwt_identity() else None
            email = u.email if u else ''
        if '@' not in email:
            return jsonify({'error': 'Indica un correo para el mandato'}), 400
        try:
            url = khipu.suscribir_colegio(school, email)
        except khipu.KhipuError as e:
            db.session.rollback()
            return jsonify({'error': str(e)}), (e.status if e.status in (400, 503) else 502)
        db.session.commit()
        return jsonify({'init_point': url, 'proveedor': 'khipu'}), 200
    try:
        url = mp.sincronizar_plan(school)
    except mp.MercadoPagoError as e:
        return _error_mp(e)
    db.session.commit()
    return jsonify({'init_point': url}), 200


@payments_bp.route('/plan/verificar', methods=['POST'])
@require_colegio()
def verificar():
    """Al volver del checkout: registra la suscripción sin esperar el webhook."""
    school = School.query.get_or_404(get_jwt()['school_id'])
    pid = ((request.get_json(silent=True) or {}).get('preapproval_id') or '').strip()
    pendientes = Subscription.query.filter(Subscription.school_id == school.id,
                                           Subscription.proveedor == 'khipu',
                                           Subscription.status.in_(('pending', 'authorized', 'paused'))).all()
    for sub in pendientes:
        try:
            khipu.sincronizar_suscripcion(sub)
        except khipu.KhipuError as e:
            logger.warning('Khipu verificar %s: %s', sub.khipu_subscription_id, e)
    db.session.commit()
    if pendientes and not pid:
        return jsonify(plan_payload(school)), 200
    try:
        if pid:
            sub = mp.procesar_preapproval(pid)
            if sub is not None and sub.school_id != school.id:
                return jsonify({'error': 'Esa suscripción es de otro colegio'}), 403
        elif school.mp_plan_id:
            mp.refrescar_desde_mp(school)
    except mp.MercadoPagoError as e:
        return _error_mp(e)
    return jsonify(plan_payload(school)), 200


# ── Super admin ──────────────────────────────────────────────────────────────

@payments_bp.route('/schools/<int:school_id>/plan', methods=['GET'])
@require_super_admin
def ver_plan_colegio(school_id):
    return jsonify(plan_payload(School.query.get_or_404(school_id), True)), 200


@payments_bp.route('/schools/<int:school_id>/contrato', methods=['GET'])
@require_super_admin
def ver_contrato_colegio(school_id):
    """Superadmin: el acuerdo del colegio, su aceptación y la contrafirma."""
    from servicios import contrato as ct
    school = School.query.get_or_404(school_id)
    plan = ct.plan_acordado(school)
    ultima = ct.ultima_aceptacion(school)
    return jsonify({'plan': plan, 'texto': ct.texto_contrato(school, plan),
                    'aceptacion': ultima.to_dict() if ultima else None}), 200


@payments_bp.route('/schools/<int:school_id>/contrato/contrafirmar', methods=['POST'])
@require_super_admin
def contrafirmar_contrato(school_id):
    """Body: {nombre, cargo}. El proveedor firma la última aceptación del colegio."""
    from datetime import datetime as _dt
    from flask_jwt_extended import get_jwt_identity
    from servicios import contrato as ct
    school = School.query.get_or_404(school_id)
    data = request.get_json(silent=True) or {}
    nombre = ' '.join(str(data.get('nombre') or '').split())
    cargo = ' '.join(str(data.get('cargo') or '').split())
    if not (3 <= len(nombre) <= 150):
        return jsonify({'error': 'Escribe el nombre de quien firma por el proveedor'}), 400
    if not (2 <= len(cargo) <= 120):
        return jsonify({'error': 'Escribe el cargo de quien firma'}), 400
    a = ct.ultima_aceptacion(school)
    if a is None:
        return jsonify({'error': 'El colegio aún no ha aceptado el acuerdo'}), 409
    if a.contrafirma_at:
        return jsonify({'error': 'Este acuerdo ya está contrafirmado'}), 409
    try:
        uid = int(get_jwt_identity() or 0) or None
    except (TypeError, ValueError):
        uid = None
    ct.contrafirmar(a, nombre, cargo, uid, _dt.utcnow())
    db.session.commit()
    return jsonify({'aceptacion': a.to_dict()}), 200


@payments_bp.route('/schools/<int:school_id>/plan', methods=['PUT'])
@require_super_admin
def definir_plan(school_id):
    school = School.query.get_or_404(school_id)
    d = request.get_json(silent=True) or {}
    try:
        monto = int(d.get('monto') or 0)
    except (TypeError, ValueError):
        monto = 0
    if monto <= 0:
        return jsonify({'error': 'Indica el monto del plan en pesos'}), 400
    frecuencia = d.get('frecuencia') or 'mensual'
    if frecuencia not in FRECUENCIAS:
        return jsonify({'error': 'La frecuencia debe ser mensual o anual'}), 400
    fin = None
    if d.get('trial_ends_at'):
        fin, error = leer_fin_prueba(d['trial_ends_at'])
        if error:
            return jsonify({'error': error}), 400

    # Un plan definido a mano deja de seguir a los tramos
    school.plan_automatico, school.plan_uf = False, None
    avisos = guardar_plan(school, d.get('nombre'), monto, frecuencia, fin)
    db.session.commit()
    data = plan_payload(school, True)
    data['avisos'] = avisos
    return jsonify(data), 200


def leer_fin_prueba(valor):
    """Devuelve (fecha, error) para un último día de prueba."""
    try:
        fin = date.fromisoformat(str(valor)[:10])
    except ValueError:
        return None, 'Fecha de fin de prueba no válida'
    if (fin - date.today()).days + 1 > mp.MAX_PRUEBA_DIAS:
        return None, 'Mercado Pago permite hasta 365 días de prueba'
    return fin, None


def guardar_plan(school, nombre, monto, frecuencia, fin):
    """Deja el plan en el colegio y lo sincroniza con Mercado Pago. Devuelve los
    avisos para el super admin. No hace commit."""
    prueba_cambio = fin != school.trial_ends_at
    school.plan_nombre = (str(nombre or '').strip() or 'Plan')[:100]
    school.plan_monto = monto
    school.plan_frecuencia = frecuencia
    school.trial_ends_at = fin
    avisos = []
    if mp.configurado():
        try:
            mp.sincronizar_plan(school)
        except mp.MercadoPagoError as e:
            avisos.append(f'El plan se guardó, pero no se pudo actualizar en Mercado Pago: {e}')
        if prueba_cambio:
            aviso = mp.postergar_cobro(school)
            if aviso:
                avisos.append(aviso)
        if mp.suscripcion_vigente(school):
            avisos.append('El colegio ya está suscrito: el nuevo monto rige para nuevas '
                          'suscripciones. La actual mantiene el monto con que se suscribió.')
    else:
        avisos.append('Mercado Pago no está configurado: el plan quedó guardado y se '
                      'publicará cuando se configure MP_ACCESS_TOKEN.')
    return avisos


def cambiar_fin_prueba(school, fin):
    """Prórroga: mismo flujo de definir_plan, conservando el plan. Un colegio sin
    monto todavía no existe en Mercado Pago: solo se mueve la fecha."""
    if school.plan_monto:
        return guardar_plan(school, school.plan_nombre, school.plan_monto,
                            school.plan_frecuencia or 'mensual', fin)
    school.trial_ends_at = fin
    return ['El colegio aún no tiene un plan con monto: no hay nada que actualizar '
            'en Mercado Pago.']


@payments_bp.route('/schools/<int:school_id>/plan/refrescar', methods=['POST'])
@require_super_admin
def refrescar_plan(school_id):
    school = School.query.get_or_404(school_id)
    for sub in Subscription.query.filter(Subscription.school_id == school.id,
                                         Subscription.proveedor == 'khipu',
                                         Subscription.status.in_(('pending', 'authorized', 'paused'))):
        try:
            khipu.sincronizar_suscripcion(sub)
        except khipu.KhipuError as e:
            return jsonify({'error': f'Khipu: {e}'}), 502
    db.session.commit()
    if school.mp_plan_id and mp.configurado():
        try:
            mp.refrescar_desde_mp(school)
        except mp.MercadoPagoError as e:
            return _error_mp(e)
    return jsonify(plan_payload(school, True)), 200


@payments_bp.route('/subscriptions/<int:sub_id>/cancel', methods=['POST'])
@require_super_admin
def cancel_subscription(sub_id):
    sub = Subscription.query.get_or_404(sub_id)
    if sub.proveedor == 'khipu' and sub.khipu_subscription_id:
        try:
            khipu.cancelar_suscripcion(sub.khipu_subscription_id)
        except khipu.KhipuError as e:
            if e.status != 404:
                return jsonify({'error': str(e)}), 502
    elif mp.configurado() and sub.mp_subscription_id and not sub.mp_subscription_id.startswith('SIM-'):
        try:
            mp._request('PUT', f'/preapproval/{sub.mp_subscription_id}', {'status': 'cancelled'})
        except mp.MercadoPagoError as e:
            return _error_mp(e)
    sub.status = 'cancelled'
    sub.end_date = datetime.utcnow()
    school = sub.school
    if school:
        mp.actualizar_estado(school)
    db.session.commit()
    return jsonify({'message': 'Suscripción cancelada', 'subscription': sub.to_dict()}), 200


@payments_bp.route('/subscriptions/school/<int:school_id>', methods=['GET'])
@jwt_required()
def get_school_subscription(school_id):
    claims = get_jwt()
    if claims.get('role') != 'super_admin' and claims.get('school_id') != school_id:
        return jsonify({'error': 'Acceso denegado'}), 403
    if claims.get('role') not in ('super_admin', 'admin', 'directivo'):
        return jsonify({'error': 'Acceso denegado'}), 403
    sub = Subscription.query.filter_by(school_id=school_id).order_by(Subscription.created_at.desc()).first()
    school = School.query.get(school_id)
    return jsonify({
        'school': school.to_dict() if school else None,
        'subscription': sub.to_dict() if sub else None,
    }), 200


@payments_bp.route('/subscriptions/<int:school_id>/simulate-payment', methods=['POST'])
@require_super_admin
def simulate_payment(school_id):
    """Simula una suscripción pagada. Solo sin Mercado Pago configurado (desarrollo)."""
    if mp.configurado():
        return jsonify({'error': 'La simulación solo está disponible en modo desarrollo'}), 403
    school = School.query.get_or_404(school_id)
    d = request.get_json(silent=True) or {}
    months = int(d.get('months') or 1)
    sub = mp.suscripcion_vigente(school)
    if not sub:
        sub = Subscription(school_id=school.id, plan_type='monthly',
                           amount=school.plan_monto or 0, currency='CLP',
                           mp_subscription_id=f'SIM-{school.id}-{int(datetime.utcnow().timestamp())}',
                           mp_payer_email=d.get('payer_email', 'simulado@test.cl'))
        db.session.add(sub)
    sub.status = 'authorized'
    sub.start_date = datetime.utcnow()
    sub.next_payment_date = datetime.utcnow() + timedelta(days=30 * months)
    school.subscription_expires_at = datetime.utcnow() + timedelta(days=30 * months)
    db.session.flush()
    if school.plan_monto:
        mp.actualizar_estado(school)
    else:
        school.plan, school.plan_status = 'paid', 'active'
    db.session.commit()
    return jsonify({'message': f'Pago simulado por {months} mes(es)',
                    'school': school.to_dict(), 'subscription': sub.to_dict()}), 200


# ── Webhook de Mercado Pago ──────────────────────────────────────────────────

@payments_bp.route('/mp-webhook', methods=['POST'])
def mp_webhook():
    body = request.get_json(silent=True) or {}
    tipo = body.get('type') or request.args.get('type') or request.args.get('topic') or ''
    data_id = (request.args.get('data.id') or (body.get('data') or {}).get('id')
               or request.args.get('id') or '')
    if not mp.firma_valida(request.headers, data_id):
        logger.warning('Webhook MP con firma inválida (type=%s id=%s)', tipo, data_id)
        return jsonify({'error': 'Firma inválida'}), 401
    logger.info('Webhook MP: type=%s id=%s', tipo, data_id)
    if not data_id or not mp.configurado():
        return jsonify({'status': 'ignorado'}), 200
    try:
        if tipo in ('subscription_preapproval', 'preapproval'):
            mp.procesar_preapproval(data_id)
        elif tipo == 'subscription_authorized_payment':
            mp.procesar_cobro(data_id)
    except mp.MercadoPagoError as e:
        db.session.rollback()
        logger.error('Webhook MP %s %s: %s', tipo, data_id, e)
        # 404: el recurso no existe (p. ej. la simulación del panel de Mercado Pago)
        return jsonify({'error': str(e)}), (200 if e.status == 404 else 500)
    return jsonify({'status': 'ok'}), 200


# ── Khipu: pagos automáticos (PAC) ───────────────────────────────────────────

@payments_bp.route('/schools/<int:school_id>/khipu/cobrar', methods=['POST'])
@require_super_admin
def khipu_cobrar_ahora(school_id):
    """Fuerza el cobro del período (p. ej. reintentar tras un rechazo: body {reintentar: true})."""
    school = School.query.get_or_404(school_id)
    sub = Subscription.query.filter_by(school_id=school.id, proveedor='khipu', status='authorized')\
        .order_by(Subscription.created_at.desc()).first()
    if not sub:
        return jsonify({'error': 'El colegio no tiene un mandato Khipu activo'}), 400
    if (request.get_json(silent=True) or {}).get('reintentar'):
        tx = f'kolevia-{school.id}-{khipu._periodo(school, datetime.utcnow())}'
        viejo = SubscriptionPayment.query.filter_by(khipu_transaction_id=tx).first()
        if viejo and viejo.payment_status == 'rejected':
            viejo.khipu_transaction_id = f'{tx}-r{viejo.id}'
            db.session.commit()
    pago = khipu.cobrar_colegio(school, sub)
    if not pago:
        return jsonify({'error': 'No hay cobro pendiente para este período'}), 409
    return jsonify({'pago': pago.to_dict(), 'plan': plan_payload(school, True)}), 200


@payments_bp.route('/schools/<int:school_id>/khipu/link', methods=['POST'])
@require_super_admin
def khipu_link(school_id):
    """Crea el mandato Khipu del colegio y devuelve el link para enviárselo.
    Body: {email} de quien paga."""
    school = School.query.get_or_404(school_id)
    email = ((request.get_json(silent=True) or {}).get('email') or '').strip()
    if '@' not in email:
        return jsonify({'error': 'Indica el correo de quien paga'}), 400
    if not school.plan_monto:
        return jsonify({'error': 'El colegio no tiene un plan con monto'}), 400
    if mp.suscripcion_vigente(school):
        return jsonify({'error': 'El colegio ya tiene una suscripción activa'}), 409
    try:
        url = khipu.suscribir_colegio(school, email)
    except khipu.KhipuError as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), (e.status if e.status in (400, 503) else 502)
    db.session.commit()
    return jsonify({'link': url, 'plan': plan_payload(school, True)}), 200


def _khipu_payload():
    return request.get_json(silent=True) or request.form.to_dict() or {}


@payments_bp.route('/khipu/webhook/suscripcion', methods=['POST'])
def khipu_webhook_suscripcion():
    """Sin firma: solo se usa el id para volver a consultar a Khipu."""
    sid = _khipu_payload().get('subscription_id')
    sub = Subscription.query.filter_by(khipu_subscription_id=sid).first() if sid else None
    if not sub:
        logger.warning('Khipu: aviso de suscripción desconocida %s', sid)
        return jsonify({'status': 'ignorado'}), 200
    try:
        khipu.sincronizar_suscripcion(sub)
        db.session.commit()
    except khipu.KhipuError as e:
        db.session.rollback()
        logger.error('Khipu webhook suscripción %s: %s', sid, e)
        return jsonify({'error': str(e)}), 500
    return jsonify({'status': 'ok'}), 200


@payments_bp.route('/khipu/webhook/cobro', methods=['POST'])
def khipu_webhook_cobro():
    """Cobro conciliado. Se acepta solo si payment_id y transaction_id calzan
    con un cobro que Kolevia creó."""
    if khipu.firma_valida(request.headers.get('x-khipu-signature'), request.get_data()) is False:
        logger.warning('Khipu: aviso de cobro con firma inválida')
        return jsonify({'error': 'Firma inválida'}), 401
    d = _khipu_payload()
    pid, tx = d.get('payment_id'), d.get('transaction_id')
    if d.get('notification_token') and not (pid and tx):
        # Formato clásico (URL configurada en el panel de Khipu): se consulta el pago
        try:
            p = khipu.pago_por_token(d['notification_token'])
        except khipu.KhipuError as e:
            logger.error('Khipu: no se pudo leer el pago del token: %s', e)
            return jsonify({'error': str(e)}), 500
        if p.get('status') != 'done':
            return jsonify({'status': 'ignorado'}), 200
        pid, tx = p.get('payment_id'), p.get('transaction_id')
        if not str(tx or '').startswith('kolevia-'):
            khipu.avisar('Pago recibido fuera del plan', {k: p.get(k) for k in
                         ('payment_id', 'transaction_id', 'subject', 'amount', 'payer_email')})
            return jsonify({'status': 'ok'}), 200
    if not pid or not tx:
        return jsonify({'error': 'Faltan payment_id o transaction_id'}), 400
    khipu.registrar_resultado_cobro(pid, tx, aprobado=True)
    return jsonify({'status': 'ok'}), 200


@payments_bp.route('/khipu/webhook/cobro-error', methods=['POST'])
def khipu_webhook_cobro_error():
    d = _khipu_payload()
    khipu.registrar_resultado_cobro(d.get('payment_id'), d.get('transaction_id'),
                                    aprobado=False, detalle=d.get('error_message'))
    return jsonify({'status': 'ok'}), 200
