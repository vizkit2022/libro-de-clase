"""Cliente de la API de Pagos Automáticos (PAC) de Khipu.

Docs: https://docs.khipu.com/apis/v1/automatic-payments/openapi

Flujo:
  1. crear_suscripcion(): Khipu devuelve subscription_id y redirect_url. Se
     envía al pagador a redirect_url para que firme el mandato con su banco.
  2. Al firmar, Khipu hace POST JSON a notify_url con
     {"subscription_id", "status": "enabled"}. Solo en estado ENABLED se puede
     cobrar.
  3. crear_cobro(): cobra un monto contra la suscripción. Khipu avisa por POST a
     notify_url (cobro conciliado) o a error_response_url (cobro fallido).
  4. cancelar_suscripcion(): irreversible; avisa con status "discarded".

Las notificaciones no traen firma: el dato confiable se obtiene volviendo a
consultar la API (estado_suscripcion).

Variables de entorno:
  KHIPU_API_KEY   API key de la cuenta de cobro (header x-api-key)
  KHIPU_SECRET    Llave del cobrador: valida x-khipu-signature en los avisos de cobro
  KHIPU_AVISOS_EMAIL  a quién avisar de cada evento (por defecto, el de abajo)
  APP_BASE_URL    URL pública de la plataforma, para armar las URLs de aviso
"""
import json
import logging
import os
import urllib.error
import urllib.request

logger = logging.getLogger(__name__)

API = 'https://payment-api.khipu.com'
URL_POR_DEFECTO = 'https://kolevia.cl'
ESTADOS = ('PENDING', 'DISABLED', 'SIGNED', 'ENABLED', 'DISCARDED')


class KhipuError(Exception):
    def __init__(self, mensaje, status=None, detalle=None, codigo=None):
        super().__init__(mensaje)
        self.status = status
        self.detalle = detalle
        self.codigo = codigo   # error_code de un 422 en cobros


def configurado():
    return bool(os.environ.get('KHIPU_API_KEY'))


def base_url():
    url = (os.environ.get('APP_BASE_URL') or URL_POR_DEFECTO).strip().rstrip('/')
    if not url.startswith('http'):
        url = 'https://' + url
    return url.replace('http://', 'https://', 1) if 'localhost' not in url else url


def _request(metodo, ruta, cuerpo=None):
    key = os.environ.get('KHIPU_API_KEY')
    if not key:
        raise KhipuError('Khipu no está configurado (falta KHIPU_API_KEY)', 503)
    datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
    req = urllib.request.Request(API + ruta, data=datos, method=metodo, headers={
        'x-api-key': key.strip(), 'Content-Type': 'application/json', 'Accept': 'application/json',
        'User-Agent': 'Kolevia/1.0 (+https://kolevia.cl)',
    })
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            texto = r.read().decode() or '{}'
            return json.loads(texto)
    except urllib.error.HTTPError as e:
        texto = e.read().decode(errors='replace')
        try:
            detalle = json.loads(texto)
        except ValueError:
            detalle = texto
        codigo = detalle.get('error_code') if isinstance(detalle, dict) else None
        msg = (detalle.get('error_message') or detalle.get('message')) if isinstance(detalle, dict) else None
        if isinstance(detalle, dict) and not detalle.get('errors') and isinstance(detalle.get('_embedded'), dict):
            detalle['errors'] = detalle['_embedded'].get('errors')
        if isinstance(detalle, dict) and detalle.get('errors'):
            partes = [f"{x.get('field', '')}: {x.get('message', '')}".strip(': ') if isinstance(x, dict) else str(x)
                      for x in detalle['errors']]
            msg = f"Khipu respondió {e.code}: {msg or 'datos inválidos'} ({'; '.join(partes)[:300]})"
        logger.warning('Khipu %s %s -> %s %s', metodo, ruta, e.code, texto[:500])
        if not msg:
            extra = texto.strip()[:200] if texto and not texto.lstrip().startswith('<') else ''
            if e.code in (401, 403):
                extra = ('credenciales rechazadas. Revisa que KHIPU_API_KEY en Railway sea la API Key '
                         '(no la llave del cobrador) y que la cuenta tenga habilitado Pagos Automáticos')
            if e.code == 404 and 'automatic-payment/subscription' in ruta and metodo == 'POST':
                extra = ('Khipu no encontró el servicio de Pagos Automáticos de la cuenta. '
                         'Pide a Khipu que termine de habilitar PAC para el cobrador')
            msg = f'Khipu respondió {e.code}' + (f': {extra}' if extra else '')
        raise KhipuError(msg, e.code, detalle, codigo)
    except urllib.error.URLError as e:
        raise KhipuError(f'No se pudo conectar con Khipu: {e.reason}', 502)


# ── Suscripciones (mandatos PAC) ──────────────────────────────────────────────

def crear_suscripcion(nombre, email, monto_max_mensual, monto_max_por_cobro,
                      moneda='CLP', referencia=None, descripcion=None, imagen=None,
                      notify_url=None, return_url=None, cancel_url=None):
    """Devuelve {'subscription_id', 'redirect_url'}."""
    if monto_max_por_cobro > monto_max_mensual:
        raise KhipuError('El máximo por cobro no puede superar el máximo mensual', 400)
    base = base_url()
    cuerpo = {
        'name': nombre[:255],
        'email': email,
        'max_amount': monto_max_mensual,
        'max_amount_per_charge': monto_max_por_cobro,
        'currency': moneda,
        'notify_url': notify_url or f'{base}/api/khipu/webhook/suscripcion',
        'return_url': return_url or f'{base}/?khipu=ok',
        'cancel_url': cancel_url or f'{base}/?khipu=cancelado',
    }
    if referencia:
        cuerpo['service_reference'] = str(referencia)
    if descripcion:
        cuerpo['description'] = descripcion
    if imagen:
        cuerpo['image_url'] = imagen
    return _request('POST', '/v1/automatic-payment/subscription', cuerpo)


def estado_suscripcion(subscription_id):
    """{'subscription_id', 'status', 'developer', 'service_reference'}"""
    return _request('GET', f'/v1/automatic-payment/subscription/{subscription_id}')


def cancelar_suscripcion(subscription_id):
    return _request('DELETE', f'/v1/automatic-payment/subscription/{subscription_id}')


# ── Cobros ────────────────────────────────────────────────────────────────────

def crear_cobro(subscription_id, monto, asunto, transaction_id=None, detalle=None,
                custom=None, notify_url=None, error_url=None):
    """Devuelve {'payment_id'}. Un 422 trae KhipuError.codigo (p. ej.
    MAX_MONTHLY_AMOUNT_EXCEEDED, SUBSCRIPTION_NOT_CHARGEABLE)."""
    base = base_url()
    cuerpo = {
        'subscription_id': subscription_id,
        'amount': monto,
        'subject': asunto[:255],
        'notify_url': notify_url or f'{base}/api/khipu/webhook/cobro',
        'error_response_url': error_url or f'{base}/api/khipu/webhook/cobro-error',
        'notify_api_version': '3.0',
    }
    if transaction_id:
        cuerpo['transaction_id'] = str(transaction_id)
    if detalle:
        cuerpo['body'] = detalle[:5120]
    if custom:
        cuerpo['custom'] = custom
    return _request('POST', '/v1/automatic-payment/charge-intent', cuerpo)


# ══════════════════════════════════════════════════════════════════════════════
#  Plan del colegio con Khipu
#
#  A diferencia de Mercado Pago, Khipu no cobra solo: el mandato autoriza a
#  Kolevia a cobrar hasta un tope, y es Kolevia quien crea cada cobro. Lo hace
#  cobrar_vencidos(), que corre una vez al día en segundo plano: cuando termina la
#  prueba o vence el período pagado, crea un cobro por el monto del plan.
#  transaction_id = kolevia-<colegio>-<período> evita cobrar dos veces lo mismo.
# ══════════════════════════════════════════════════════════════════════════════
import threading
import time
from datetime import date, datetime, timedelta

ESTADO_LOCAL = {'PENDING': 'pending', 'SIGNED': 'pending', 'ENABLED': 'authorized',
                'DISABLED': 'paused', 'DISCARDED': 'cancelled'}
HOLGURA_TOPE = 1.5        # el tope del mandato deja espacio a reajustes del plan
SEGUNDOS_ENTRE_COBROS = 6 * 3600


def _tope(school):
    return int(round((school.plan_monto or 0) * HOLGURA_TOPE))


def suscribir_colegio(school, email):
    """Crea el mandato en Khipu y la Subscription local en pending.
    Devuelve el redirect_url. No hace commit."""
    from models import db, Subscription
    if not school.plan_monto:
        raise KhipuError('El colegio no tiene un plan con monto definido', 400)
    base = base_url()
    r = crear_suscripcion(
        f'Kolevia · {school.plan_nombre or "Plan"} · {school.name}', email,
        _tope(school), _tope(school),
        descripcion=f'Plan {school.plan_frecuencia or "mensual"} de Kolevia para {school.name}',
        notify_url=f'{base}/api/payments/khipu/webhook/suscripcion',
        return_url=f'{base}/plan?khipu=ok', cancel_url=f'{base}/plan?khipu=cancelado')
    sub = Subscription(school_id=school.id, proveedor='khipu', status='pending',
                       khipu_subscription_id=r['subscription_id'],
                       plan_type='annual' if school.plan_frecuencia == 'anual' else 'monthly',
                       amount=school.plan_monto, currency='CLP', mp_payer_email=email)
    db.session.add(sub)
    return r['redirect_url']


def sincronizar_suscripcion(sub):
    """Trae el estado del mandato desde Khipu. No hace commit."""
    from models import School
    from servicios import mercadopago as mp
    r = estado_suscripcion(sub.khipu_subscription_id)
    nuevo = ESTADO_LOCAL.get(r.get('status'), sub.status)
    if nuevo == 'authorized' and sub.status != 'authorized':
        sub.start_date = sub.start_date or datetime.utcnow()
    if nuevo == 'cancelled' and sub.status != 'cancelled':
        sub.end_date = datetime.utcnow()
    cambio = sub.status != nuevo
    sub.status = nuevo
    school = School.query.get(sub.school_id)
    if cambio:
        avisar(f'Mandato {r.get("status")} · {school.name if school else sub.school_id}',
               {'Colegio': school.name if school else sub.school_id, 'Estado Khipu': r.get('status'),
                'Suscripción': sub.khipu_subscription_id, 'Prueba': r.get('developer')})
    if school:
        mp.actualizar_estado(school)
        if nuevo == 'authorized':
            sub.next_payment_date = _proximo_cobro(school)
    return sub


def _proximo_cobro(school, ahora=None):
    """Fecha del próximo cobro: el fin de la prueba o del período pagado."""
    fechas = [ahora or datetime.utcnow()]
    if school.trial_ends_at:
        fechas.append(datetime.combine(school.trial_ends_at + timedelta(days=1), datetime.min.time()))
    if school.subscription_expires_at:
        fechas.append(school.subscription_expires_at)
    return max(fechas)


def _periodo(school, cuando):
    return cuando.strftime('%Y' if school.plan_frecuencia == 'anual' else '%Y%m')


def cobrar_colegio(school, sub, ahora=None):
    """Crea el cobro del período si corresponde. Devuelve el SubscriptionPayment
    creado o None. Hace commit."""
    from models import db, SubscriptionPayment
    ahora = ahora or datetime.utcnow()
    if sub.status != 'authorized' or not school.plan_monto or _proximo_cobro(school, ahora) > ahora:
        return None
    tx = f'kolevia-{school.id}-{_periodo(school, ahora)}'
    if SubscriptionPayment.query.filter_by(khipu_transaction_id=tx).first():
        return None      # ya se intentó este período (si falló, se reintenta a mano)
    pago = SubscriptionPayment(school_id=school.id, subscription_id=sub.id, amount=school.plan_monto,
                               currency='CLP', status='scheduled', khipu_transaction_id=tx,
                               debit_date=ahora)
    db.session.add(pago)
    db.session.commit()  # reserva el transaction_id antes de llamar a Khipu
    try:
        r = crear_cobro(sub.khipu_subscription_id, int(school.plan_monto),
                        f'Kolevia · {school.plan_nombre or "Plan"} · {_periodo(school, ahora)}',
                        transaction_id=tx,
                        notify_url=f'{base_url()}/api/payments/khipu/webhook/cobro',
                        error_url=f'{base_url()}/api/payments/khipu/webhook/cobro-error')
        pago.khipu_payment_id = r.get('payment_id')
        pago.status = 'processed'
    except KhipuError as e:
        pago.status, pago.payment_status = 'cancelled', 'rejected'
        pago.status_detail = (e.codigo or str(e))[:120]
    from servicios import mercadopago as mp
    mp.actualizar_estado(school)
    db.session.commit()
    avisar(f'Cobro {"creado" if pago.khipu_payment_id else "rechazado"} · {school.name}',
           {'Colegio': school.name, 'Monto': pago.amount, 'Período': tx,
            'payment_id': pago.khipu_payment_id, 'Detalle': pago.status_detail})
    return pago


def registrar_resultado_cobro(payment_id=None, transaction_id=None, aprobado=False, detalle=None):
    """Aplica el aviso de cobro conciliado o fallido. Hace commit."""
    from models import db, School, Subscription, SubscriptionPayment
    from servicios import mercadopago as mp
    q = SubscriptionPayment.query
    pago = ((transaction_id and q.filter_by(khipu_transaction_id=transaction_id).first())
            or (payment_id and q.filter_by(khipu_payment_id=payment_id).first()))
    if pago is None:
        logger.warning('Khipu: aviso de cobro desconocido payment=%s tx=%s', payment_id, transaction_id)
        return None
    if payment_id and pago.khipu_payment_id and pago.khipu_payment_id != payment_id:
        logger.warning('Khipu: payment_id no coincide para %s', transaction_id)
        return None
    pago.khipu_payment_id = pago.khipu_payment_id or payment_id
    school = School.query.get(pago.school_id)
    sub = Subscription.query.get(pago.subscription_id) if pago.subscription_id else None
    if aprobado and pago.payment_status != 'approved':
        pago.payment_status, pago.status = 'approved', 'processed'
        meses = 12 if school and school.plan_frecuencia == 'anual' else 1
        desde = max(pago.debit_date or datetime.utcnow(),
                    (school.subscription_expires_at if school and school.subscription_expires_at else datetime.min))
        if school:
            school.subscription_expires_at = desde + timedelta(days=31 * meses)
            if sub:
                sub.next_payment_date = school.subscription_expires_at
    elif not aprobado:
        pago.payment_status, pago.status = 'rejected', 'cancelled'
        pago.status_detail = (detalle or 'Cobro rechazado')[:120]
    if school:
        mp.actualizar_estado(school)
    db.session.commit()
    avisar(f'Cobro {"pagado" if aprobado else "fallido"} · {school.name if school else pago.school_id}',
           {'Colegio': school.name if school else pago.school_id, 'Monto': pago.amount,
            'Período': pago.khipu_transaction_id, 'payment_id': pago.khipu_payment_id,
            'Detalle': pago.status_detail,
            'Vigente hasta': school.subscription_expires_at if school else None})
    return pago


def cobrar_vencidos(ahora=None):
    from models import db, School, Subscription
    res = {'cobros': 0, 'errores': 0}
    subs = Subscription.query.filter_by(proveedor='khipu', status='authorized').all()
    for sub in subs:
        school = School.query.get(sub.school_id)
        try:
            if school and cobrar_colegio(school, sub, ahora):
                res['cobros'] += 1
        except Exception:
            db.session.rollback()
            res['errores'] += 1
            logger.exception('Khipu: cobro del colegio %s', sub.school_id)
    return res


def instalar(app):
    """Cobra en segundo plano los planes vencidos. Solo con KHIPU_API_KEY."""
    if not configurado() or app.config.get('TESTING'):
        return

    def ciclo():
        time.sleep(180)
        while True:
            try:
                with app.app_context():
                    from models import db
                    logger.info('Khipu cobros del plan: %s', cobrar_vencidos())
                    db.session.remove()
            except Exception:
                logger.exception('Falló la revisión de cobros Khipu')
            time.sleep(SEGUNDOS_ENTRE_COBROS)

    threading.Thread(target=ciclo, daemon=True, name='khipu-cobros').start()


def firma_valida(cabecera, cuerpo_bytes):
    """Valida x-khipu-signature ("t=<ts>,s=<base64 HMAC-SHA256 de 't.cuerpo'>").
    Devuelve True/False, o None si no hay llave o el aviso no trae firma."""
    import base64
    import hashlib
    import hmac
    secreto = os.environ.get('KHIPU_SECRET')
    if not secreto or not cabecera:
        return None
    partes = dict(p.strip().split('=', 1) for p in cabecera.split(',') if '=' in p)
    t, firma = partes.get('t'), partes.get('s')
    if not t or not firma:
        return False
    mensaje = t.encode() + b'.' + cuerpo_bytes
    esperado = base64.b64encode(hmac.new(secreto.encode(), mensaje, hashlib.sha256).digest()).decode()
    return hmac.compare_digest(esperado, firma)


AVISOS_EMAIL_POR_DEFECTO = 'v.espinozamella@gmail.com'


def pago_por_token(token):
    """Aviso clásico de Khipu (API de notificación 1.3 / 2.x): trae solo un
    notification_token; los datos se piden a la API. Devuelve el pago
    (payment_id, transaction_id, status...)."""
    import urllib.parse
    return _request('GET', '/v3/payments?' + urllib.parse.urlencode({'notification_token': token}))


def avisar(asunto, detalle):
    """Correo interno por cada evento de Khipu. Nunca hace fallar el flujo."""
    try:
        from servicios.correo import enviar_correo, correo_configurado
        if not correo_configurado():
            return
        destino = os.environ.get('KHIPU_AVISOS_EMAIL') or AVISOS_EMAIL_POR_DEFECTO
        filas = ''.join(f'<tr><td><b>{k}</b></td><td>{v}</td></tr>' for k, v in detalle.items())
        texto = '\n'.join(f'{k}: {v}' for k, v in detalle.items())
        enviar_correo(destino, f'[Khipu] {asunto}', f'<h3>{asunto}</h3><table>{filas}</table>', texto)
    except Exception:
        logger.exception('Khipu: no se pudo enviar el aviso por correo')
