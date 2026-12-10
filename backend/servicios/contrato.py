"""Acuerdo de suscripción y términos del servicio que el admin del colegio acepta en línea.

La aceptación queda ligada al plan y a la forma de pago vigentes: si cambian el
nombre del plan, la frecuencia o el monto (o la UF del tramo), hay que aceptar de nuevo.
"""
import hashlib

from models import AceptacionContrato, db

VERSION = '1.1'
FORMAS_DE_PAGO = {'mensual': 'Suscripción mensual con Mercado Pago',
                  'anual': 'Suscripción anual con Mercado Pago'}


def _clp(n):
    return f'${int(n):,}'.replace(',', '.')


def plan_acordado(school):
    frecuencia = 'anual' if school.plan_frecuencia == 'anual' else 'mensual'
    return {
        'nombre': school.plan_nombre or '',
        'monto': school.plan_monto,
        'uf': school.plan_uf,
        'frecuencia': frecuencia,
        'forma_pago': FORMAS_DE_PAGO[frecuencia],
    }


def _firma_del_plan(plan):
    """Lo que, si cambia, obliga a aceptar de nuevo."""
    return (plan['nombre'] or '', plan['frecuencia'], plan['uf'] or plan['monto'])


def _firma_guardada(a):
    return (a.plan_nombre or '', a.plan_frecuencia or 'mensual', a.plan_uf or a.plan_monto)


def texto_contrato(school, plan=None):
    """El texto del acuerdo con el plan y la forma de pago de este colegio.

    Un párrafo por cláusula, separados por una línea en blanco: la copia impresa
    los da formato a partir de esa estructura."""
    plan = plan or plan_acordado(school)
    periodo = 'al año' if plan['frecuencia'] == 'anual' else 'al mes'
    precio = (f"{_clp(plan['monto'])} + IVA {periodo}" if plan['monto'] else 'por definir')
    if plan['uf']:
        precio += f" (tramo de {plan['uf']:g} UF {periodo}, en pesos según la UF del día)"
    datos_colegio = f"Colegio: {school.name}"
    if school.rbd:
        datos_colegio += f", RBD {school.rbd}"
    if school.rut:
        datos_colegio += f", RUT {school.rut}"
    datos_colegio += ", representado por quien acepta en línea con facultad para obligarlo."
    parrafos = [
        "ACUERDO DE SUSCRIPCIÓN Y TÉRMINOS DEL SERVICIO",
        f"Versión {VERSION}",
        "Partes. Proveedor: Kolevia.cl, en adelante «Recreo Edu», plataforma para colegios, "
        "representada por Lunalabs SpA, RUT 76.568.200-2, con domicilio en Coyam Poniente 146. "
        + datos_colegio,
        "1. Objeto. El proveedor da al colegio acceso a la plataforma Recreo Edu durante la "
        "vigencia de este acuerdo: libro de clases, matrícula, notas, asistencia, convivencia, "
        "cobros y comunicación con apoderados.",
        f"2. Plan y precio. Plan: {plan['nombre'] or 'por definir'}. Precio: {precio}. "
        f"Forma de pago: {plan['forma_pago']}, con cobro automático en la tarjeta o cuenta que "
        "el colegio registre en Mercado Pago.",
        "3. Atrasos. Si un cobro no se paga, el proveedor avisa por escrito y puede suspender "
        "el acceso hasta regularizar.",
        "4. Vigencia y término. El acuerdo rige desde la suscripción y se renueva por el mismo "
        "período salvo aviso escrito de cualquiera de las partes con 30 días de anticipación. "
        "Las cuotas ya pagadas no se devuelven.",
        "5. Datos. El colegio es responsable de los datos de sus estudiantes y apoderados y "
        "declara contar con las autorizaciones necesarias. El proveedor los usa solo para "
        "prestar el servicio, con medidas de seguridad razonables, y los devuelve o elimina al "
        "término.",
        "6. Usuarios. Cada usuario usa credenciales personales. El colegio responde por el uso "
        "de sus cuentas.",
        "Aceptación en línea. Quien acepta confirma con su nombre y cargo que tiene facultad "
        "para obligar al colegio. Quedan registrados la fecha, la hora y el texto aceptado.",
    ]
    return "\n\n".join(parrafos) + "\n"


def huella(texto, plan, nombre, user_id, fecha_iso):
    datos = '|'.join(str(x) for x in (
        texto, plan['nombre'], plan['frecuencia'], plan['monto'], plan['uf'],
        nombre, user_id, fecha_iso))
    return hashlib.sha256(datos.encode('utf-8')).hexdigest()


def aceptacion_vigente(school):
    """La última aceptación, si es de esta versión y del plan que hoy tiene el colegio."""
    ultima = AceptacionContrato.query.filter_by(school_id=school.id)\
        .order_by(AceptacionContrato.id.desc()).first()
    if ultima is None or ultima.version != VERSION:
        return None
    if _firma_guardada(ultima) != _firma_del_plan(plan_acordado(school)):
        return None
    return ultima


def ultima_aceptacion(school):
    """La última aceptación del colegio, sea o no de la versión y plan vigentes."""
    return AceptacionContrato.query.filter_by(school_id=school.id)\
        .order_by(AceptacionContrato.id.desc()).first()


def contrafirmar(a, nombre, cargo, user_id, fecha):
    a.contrafirma_nombre = nombre
    a.contrafirma_cargo = cargo
    a.contrafirma_at = fecha
    a.contrafirma_por = user_id
    return a


def registrar_aceptacion(school, nombre, email, user_id, ip, fecha):
    plan = plan_acordado(school)
    texto = texto_contrato(school, plan)
    a = AceptacionContrato(
        school_id=school.id, version=VERSION, plan_nombre=plan['nombre'],
        plan_monto=plan['monto'], plan_uf=plan['uf'], plan_frecuencia=plan['frecuencia'],
        forma_pago=plan['forma_pago'], aceptado_por_nombre=nombre, aceptado_por_email=email,
        user_id=user_id, ip=(ip or '')[:64], texto=texto, created_at=fecha,
        huella=huella(texto, plan, nombre, user_id, fecha.isoformat()))
    db.session.add(a)
    return a
