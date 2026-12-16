"""Plan del colegio cobrado con Khipu Pagos Automáticos (la API de Khipu va simulada)."""
from datetime import date, datetime, timedelta

import pytest

from conftest import login


class FalsoKhipu:
    def __init__(self):
        self.llamadas = []
        self.estado = 'PENDING'
        self.rechazo = None

    def __call__(self, metodo, ruta, cuerpo=None):
        from servicios import khipu
        self.llamadas.append((metodo, ruta, cuerpo))
        if ruta == '/v1/automatic-payment/subscription' and metodo == 'POST':
            return {'subscription_id': 'sub-kh-1', 'redirect_url': 'https://khipu.com/pac-manager/sub-kh-1'}
        if ruta.endswith('/sub-kh-1') and metodo == 'GET':
            return {'subscription_id': 'sub-kh-1', 'status': self.estado, 'developer': True,
                    'service_reference': 'x'}
        if ruta.endswith('/sub-kh-1') and metodo == 'DELETE':
            self.estado = 'DISCARDED'
            return {'subscription_id': 'sub-kh-1', 'status': 'DISCARDED', 'developer': True,
                    'service_reference': 'x'}
        if ruta == '/v1/automatic-payment/charge-intent':
            if self.rechazo:
                raise khipu.KhipuError('rechazado', 422, codigo=self.rechazo)
            return {'payment_id': f'pay{len(self.llamadas)}'}
        raise AssertionError(f'llamada inesperada {metodo} {ruta}')


@pytest.fixture
def falso(monkeypatch):
    from servicios import khipu, mercadopago
    f = FalsoKhipu()
    monkeypatch.setenv('KHIPU_API_KEY', 'test-key')
    monkeypatch.delenv('MP_ACCESS_TOKEN', raising=False)
    monkeypatch.setattr(khipu, '_request', f)
    monkeypatch.setattr(mercadopago, '_request', lambda *a, **k: {'id': 'p', 'init_point': 'x'})
    return f


@pytest.fixture
def colegio(app, ids):
    """Colegio con plan de $49.990 mensual, prueba terminada y sin suscripciones previas."""
    from models import db, School, Subscription, SubscriptionPayment
    with app.app_context():
        SubscriptionPayment.query.filter_by(school_id=ids['school']).delete()
        Subscription.query.filter_by(school_id=ids['school']).delete()
        s = db.session.get(School, ids['school'])
        s.plan_monto, s.plan_nombre, s.plan_frecuencia = 49990, 'Plan Colegio', 'mensual'
        s.plan_uf, s.plan_automatico = None, False
        s.trial_ends_at = date.today() - timedelta(days=1)
        s.subscription_expires_at = None
        db.session.commit()
    return ids['school']


def test_flujo_completo_khipu(client, headers, app, colegio, falso):
    adm = headers['admin']
    assert client.post('/api/payments/plan/contrato/aceptar', headers=adm,
                       json={'nombre': 'Ana Admin', 'acepto': True}).status_code == 201
    d = client.get('/api/payments/plan', headers=adm).get_json()
    assert d['khipu_configurado'] is True

    # 1. Suscribir: mandato en Khipu con tope holgado y URLs de Kolevia
    r = client.post('/api/payments/plan/suscribir', headers=adm, json={'proveedor': 'khipu'})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert r.get_json()['init_point'] == 'https://khipu.com/pac-manager/sub-kh-1'
    _, _, cuerpo = falso.llamadas[-1]
    assert cuerpo['max_amount'] >= 49990 and cuerpo['currency'] == 'CLP'
    assert cuerpo['notify_url'].endswith('/api/payments/khipu/webhook/suscripcion')

    # 2. Aviso de firma: se confirma consultando a Khipu
    falso.estado = 'ENABLED'
    assert client.post('/api/payments/khipu/webhook/suscripcion',
                       json={'subscription_id': 'sub-kh-1', 'status': 'enabled'}).status_code == 200
    d = client.get('/api/payments/plan', headers=adm).get_json()
    assert d['suscripcion']['status'] == 'authorized'
    assert d['suscripcion']['proveedor'] == 'khipu'

    # 3. El ciclo diario crea el cobro, una sola vez por período
    from servicios import khipu
    with app.app_context():
        assert khipu.cobrar_vencidos() == {'cobros': 1, 'errores': 0}
        assert khipu.cobrar_vencidos() == {'cobros': 0, 'errores': 0}
    cobro = [c for c in falso.llamadas if c[1].endswith('charge-intent')]
    assert len(cobro) == 1 and cobro[0][2]['amount'] == 49990
    tx = cobro[0][2]['transaction_id']

    # Un aviso con payment_id ajeno no activa nada
    client.post('/api/payments/khipu/webhook/cobro', json={'payment_id': 'otro', 'transaction_id': tx})
    d = client.get('/api/payments/plan', headers=adm).get_json()
    assert d['vigente_hasta'] is None

    # 4. Cobro conciliado: extiende la vigencia un mes
    pid = d['pagos'][0]['id']
    from models import SubscriptionPayment
    with app.app_context():
        kp = SubscriptionPayment.query.get(pid).khipu_payment_id
    assert client.post('/api/payments/khipu/webhook/cobro',
                       json={'payment_id': kp, 'transaction_id': tx}).status_code == 200
    d = client.get('/api/payments/plan', headers=adm).get_json()
    assert d['estado'] == 'activo'
    hasta = datetime.fromisoformat(d['vigente_hasta'])
    assert hasta > datetime.utcnow() + timedelta(days=28)
    assert d['pagos'][0]['payment_status'] == 'approved'

    # Ya pagado: no hay otro cobro hasta que venza
    with app.app_context():
        assert khipu.cobrar_vencidos()['cobros'] == 0


def test_cobro_rechazado_y_reintento(client, headers, app, colegio, falso):
    from models import db, Subscription
    with app.app_context():
        db.session.add(Subscription(school_id=colegio, proveedor='khipu', status='authorized',
                                    khipu_subscription_id='sub-kh-1', amount=49990))
        db.session.commit()
    sa = login(client, 'superadmin@sistema.cl', 'super123')
    falso.rechazo = 'MAX_MONTHLY_AMOUNT_EXCEEDED'
    r = client.post(f'/api/payments/schools/{colegio}/khipu/cobrar', headers=sa)
    assert r.status_code == 200
    assert r.get_json()['pago']['payment_status'] == 'rejected'
    assert r.get_json()['plan']['estado'] == 'pago_pendiente'
    # Sin reintentar explícito, no se vuelve a cobrar el mismo período
    assert client.post(f'/api/payments/schools/{colegio}/khipu/cobrar', headers=sa).status_code == 409
    falso.rechazo = None
    r = client.post(f'/api/payments/schools/{colegio}/khipu/cobrar', headers=sa,
                    json={'reintentar': True})
    assert r.status_code == 200 and r.get_json()['pago']['payment_status'] is None
    # Aviso de error de Khipu deja el cobro rechazado
    tx = [c for c in falso.llamadas if c[1].endswith('charge-intent')][-1][2]['transaction_id']
    client.post('/api/payments/khipu/webhook/cobro-error',
                json={'transaction_id': tx, 'payment_id': None, 'error_message': 'Sin fondos'})
    d = client.get('/api/payments/plan', headers=headers['admin']).get_json()
    assert d['pagos'][0]['status_detail'] == 'Sin fondos'


def test_cancelar_mandato_khipu(client, app, colegio, falso):
    from models import db, Subscription
    with app.app_context():
        s = Subscription(school_id=colegio, proveedor='khipu', status='authorized',
                         khipu_subscription_id='sub-kh-1', amount=49990)
        db.session.add(s); db.session.commit(); sid = s.id
    sa = login(client, 'superadmin@sistema.cl', 'super123')
    r = client.post(f'/api/payments/subscriptions/{sid}/cancel', headers=sa)
    assert r.status_code == 200 and r.get_json()['subscription']['status'] == 'cancelled'
    assert ('DELETE', '/v1/automatic-payment/subscription/sub-kh-1', None) in falso.llamadas


def test_firma_khipu(monkeypatch):
    import base64, hashlib, hmac
    from servicios import khipu
    monkeypatch.setenv('KHIPU_SECRET', 'llave')
    cuerpo = b'{"payment_id":"p1"}'
    s = base64.b64encode(hmac.new(b'llave', b'123.' + cuerpo, hashlib.sha256).digest()).decode()
    assert khipu.firma_valida(f't=123,s={s}', cuerpo) is True
    assert khipu.firma_valida('t=123,s=malo', cuerpo) is False
    assert khipu.firma_valida(None, cuerpo) is None


def test_aviso_clasico_con_token(client, app, colegio, falso, monkeypatch):
    from models import db, Subscription, SubscriptionPayment
    from servicios import khipu
    with app.app_context():
        s = Subscription(school_id=colegio, proveedor='khipu', status='authorized',
                         khipu_subscription_id='sub-kh-1', amount=49990)
        db.session.add(s); db.session.flush()
        db.session.add(SubscriptionPayment(school_id=colegio, subscription_id=s.id, amount=49990,
                                           khipu_payment_id='pX', khipu_transaction_id='kolevia-t-1'))
        db.session.commit()
    monkeypatch.setattr(khipu, 'pago_por_token', lambda t: {
        'payment_id': 'pX', 'transaction_id': 'kolevia-t-1', 'status': 'done'})
    r = client.post('/api/payments/khipu/webhook/cobro',
                    data={'api_version': '1.3', 'notification_token': 'tok'})
    assert r.status_code == 200
    with app.app_context():
        assert SubscriptionPayment.query.filter_by(khipu_payment_id='pX').first().payment_status == 'approved'


def test_super_admin_genera_link_khipu(client, colegio, falso):
    sa = login(client, 'superadmin@sistema.cl', 'super123')
    ruta = f'/api/payments/schools/{colegio}/khipu/link'
    assert client.post(ruta, headers=sa, json={}).status_code == 400
    r = client.post(ruta, headers=sa, json={'email': 'paga@colegio.cl'})
    assert r.status_code == 200 and r.get_json()['link'].startswith('https://khipu.com/')
    assert r.get_json()['plan']['suscripcion']['proveedor'] == 'khipu'
