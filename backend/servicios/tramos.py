"""Precio por tramos: el colegio paga según sus alumnos con matrícula vigente.

Mercado Pago cobra un monto fijo en pesos, así que las UF del tramo se convierten con
el valor del día. Mientras no haya una suscripción vigente, el tramo y el monto se
recalculan cada vez que se consulta el plan. Después, la suscripción conserva su monto.
"""
from models import db, PlanCatalogo, User, Enrollment, Course
from routes.sitio import valor_uf_hoy
from servicios import mercadopago as mp


def alumnos_facturables(school):
    """Alumnos distintos con matrícula activa en el año más reciente del colegio.
    Los datos de ejemplo no cuentan: explorar la plataforma no debe subir el precio."""
    from routes.autoonboarding import DOMINIO_EJEMPLO
    base = db.session.query(Enrollment).join(Course, Enrollment.course_id == Course.id)\
        .filter(Course.school_id == school.id, Enrollment.status == 'activo')
    anio = base.with_entities(db.func.max(Enrollment.year)).scalar()
    q = base.join(User, Enrollment.student_id == User.id)\
        .filter(User.is_active.is_(True), ~User.email.like(f'%{DOMINIO_EJEMPLO}'))
    if anio is not None:
        q = q.filter(Enrollment.year == anio)
    return q.with_entities(db.func.count(db.distinct(Enrollment.student_id))).scalar() or 0


# Nombre anterior: el resto del código pregunta por "usuarios" del tramo
usuarios_facturables = alumnos_facturables


def monto_en_pesos(uf_tramo):
    uf = valor_uf_hoy()
    return round(uf_tramo * uf) if uf else None


def aplicar_tramo(school):
    """Deja en el colegio el plan que le corresponde. No hace commit.

    Devuelve lo que necesita mostrar la página de plan, o None si el colegio tiene un
    plan fijo. Sin UF disponible, un cambio de tramo deja el monto vacío: es preferible
    no ofrecer el pago a cobrar el valor de otro tramo.
    """
    if not school.plan_automatico:
        return None
    usuarios = usuarios_facturables(school)
    info = {'usuarios': usuarios, 'sobre_limite': False, 'uf_disponible': True}
    if mp.suscripcion_vigente(school):
        return info

    tramo = PlanCatalogo.tramo_para(usuarios)
    if tramo is None:
        school.plan_nombre, school.plan_uf, school.plan_monto = 'Plan Especial', None, None
        info['sobre_limite'] = True
        activos = PlanCatalogo.tramos_activos()
        info['tope'] = activos[-1].usuarios_max if activos else 0
        return info

    mismo_tramo = school.plan_nombre == tramo.nombre and school.plan_uf == tramo.monto_uf
    monto = monto_en_pesos(tramo.monto_uf)
    if monto is None:
        info['uf_disponible'] = False
        if not mismo_tramo:
            school.plan_monto = None
    else:
        school.plan_monto = monto
    school.plan_nombre, school.plan_uf = tramo.nombre, tramo.monto_uf
    school.plan_frecuencia = tramo.frecuencia
    return info
