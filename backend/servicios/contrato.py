"""Acuerdo de suscripción y términos del servicio que el admin del colegio acepta en línea.

La aceptación queda ligada al plan y a la forma de pago vigentes: si cambian el
nombre del plan, la frecuencia o el monto (o la UF del tramo), hay que aceptar de nuevo.
"""
import hashlib

from models import AceptacionContrato, db

VERSION = '1.2'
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


SOPORTE = 'hola@recreoedu.cl'


def texto_contrato(school, plan=None):
    """El texto del acuerdo con el plan, la forma de pago y los datos de las partes.

    Un párrafo por línea, separados por una línea en blanco. Los títulos de cláusula
    («2. Objeto») van solos en su párrafo: la copia impresa los da formato."""
    plan = plan or plan_acordado(school)
    periodo = 'al año' if plan['frecuencia'] == 'anual' else 'al mes'
    precio = (f"{_clp(plan['monto'])} + IVA {periodo}" if plan['monto'] else 'por definir')
    if plan['uf']:
        precio += f" (tramo de {plan['uf']:g} UF {periodo}, en pesos según la UF del día)"

    colegio = school.name
    if school.rut:
        colegio += f", RUT {school.rut}"
    if school.rbd:
        colegio += f", RBD {school.rbd}"
    if school.address:
        colegio += f", con domicilio en {school.address}"
    if school.rector:
        colegio += f", representado por {school.rector}, Director/a"
    else:
        colegio += ", representado por quien acepta en línea con facultad para obligarlo"

    cláusulas = [
        ("2. Objeto",
         "El proveedor da al colegio acceso a la plataforma Recreo Edu durante la vigencia de "
         "este acuerdo. Incluye libro de clases, matrícula, notas, asistencia, convivencia, "
         f"cobros y comunicación con apoderados, con soporte por {SOPORTE}."),
        ("3. Plan y precio",
         f"Plan: {plan['nombre'] or 'por definir'}. Precio: {precio}. Forma de pago: "
         f"{plan['forma_pago']}, con cobro automático en la tarjeta o cuenta que el colegio "
         "registre en Mercado Pago."),
        ("4. Atrasos",
         "Si un cobro no se paga, el proveedor avisa por escrito y puede suspender el acceso "
         "hasta regularizar."),
        ("5. Vigencia y término",
         "El acuerdo rige desde la suscripción y se renueva por el mismo período salvo aviso "
         "escrito de cualquiera de las partes con 30 días de anticipación. Las cuotas ya "
         "pagadas no se devuelven."),
        ("6. Datos",
         "El colegio es responsable de los datos de sus estudiantes y apoderados y declara "
         "contar con las autorizaciones necesarias. El proveedor los usa solo para prestar el "
         "servicio, con medidas de seguridad razonables, y los devuelve o elimina al término."),
        ("7. Usuarios",
         "Cada usuario usa credenciales personales. El colegio responde por el uso de sus "
         "cuentas."),
        ("8. Aceptación en línea",
         "Quien acepta confirma con su nombre y cargo que tiene facultad para obligar al "
         "colegio. Quedan registrados la fecha, la hora y el texto aceptado."),
    ]
    parrafos = [
        "ACUERDO DE SUSCRIPCIÓN Y TÉRMINOS DEL SERVICIO",
        f"Versión {VERSION}",
        "1. Partes",
        "Proveedor: Kolevia.cl, en adelante «Recreo Edu», de Lunalabs SpA, RUT 76.568.200-2, "
        "con domicilio en Coyam Poniente 146, representado por Víctor Espinoza, "
        "RUT 15.378.552-K, Representante legal.",
        f"Colegio: {colegio}.",
    ]
    for titulo, cuerpo in cláusulas:
        parrafos += [titulo, cuerpo]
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
