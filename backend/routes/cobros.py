"""Cobros del colegio a las familias: matrícula, centro de padres y mensualidades.

  GET  /api/cobros/config?year=              valores del año (los 4 conceptos)
  PUT  /api/cobros/config?year=              guarda valores y cuáles están activos
  GET  /api/cobros/alumnos/<id>?year=        estado de cuenta del alumno
  POST /api/cobros/alumnos/<id>/pagos        registra un pago
  DELETE /api/cobros/pagos/<id>              anula un pago mal ingresado
  GET  /api/cobros/informe.xlsx?year=        informe de alumnos y sus pagos

Solo admin y directivo: es información financiera de las familias.
"""
import io
from datetime import date, datetime
from functools import wraps

from flask import Blueprint, request, jsonify, Response
from flask_jwt_extended import jwt_required, get_jwt

from models import (db, User, Course, Enrollment, StudentFamilyMember,
                    CobroConcepto, PagoAlumno, CONCEPTOS_COBRO)

cobros_bp = Blueprint('cobros', __name__)

ROLES = ('admin', 'directivo')
MEDIOS = ('Efectivo', 'Transferencia', 'Tarjeta', 'Cheque', 'Otro')
MESES = ['Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio', 'Agosto',
         'Septiembre', 'Octubre', 'Noviembre', 'Diciembre']
VIGENTES = ('activo', 'por_confirmar')


def colegio_required(f):
    @wraps(f)
    @jwt_required()
    def wrapper(*args, **kwargs):
        c = get_jwt()
        if not c.get('school_id') or c.get('role') not in ROLES:
            return jsonify({'error': 'Sin permisos'}), 403
        return f(*args, **kwargs)
    return wrapper


def _sid():
    return get_jwt().get('school_id')


def _year():
    return request.args.get('year', date.today().year, type=int)


def _uid():
    try:
        return int(get_jwt().get('sub') or 0) or None
    except (TypeError, ValueError):
        return None


def _entero(v, minimo=0, maximo=None):
    try:
        n = int(round(float(str(v).replace('.', '').replace('$', '').strip() or 0)))
    except (TypeError, ValueError):
        return None
    if n < minimo or (maximo is not None and n > maximo):
        return None
    return n


# ── Configuración ────────────────────────────────────────────────────────────

def configuracion(sid, year):
    """Los 4 conceptos del año, existan o no en la BD (los que faltan, inactivos)."""
    filas = {c.concepto: c for c in CobroConcepto.query.filter_by(school_id=sid, year=year).all()}
    out = []
    for clave, (nombre, mensual) in CONCEPTOS_COBRO.items():
        c = filas.get(clave)
        out.append({
            'concepto': clave, 'nombre': nombre, 'mensual': mensual,
            'monto': (c.monto or 0) if c else 0,
            'activo': bool(c.activo) if c else False,
            'cuotas': (c.cuotas or 10) if c else 10,
            'mes_inicio': (c.mes_inicio or 3) if c else 3,
        })
    return out


@cobros_bp.route('/config', methods=['GET'])
@colegio_required
def ver_config():
    year = _year()
    return jsonify({'year': year, 'conceptos': configuracion(_sid(), year),
                    'medios': list(MEDIOS)})


@cobros_bp.route('/config', methods=['PUT'])
@colegio_required
def guardar_config():
    sid, year = _sid(), _year()
    data = request.get_json(silent=True) or {}
    lista = data.get('conceptos')
    if not isinstance(lista, list):
        return jsonify({'error': 'Formato inválido'}), 400
    for item in lista:
        clave = (item or {}).get('concepto')
        if clave not in CONCEPTOS_COBRO:
            continue
        nombre, mensual = CONCEPTOS_COBRO[clave]
        monto = _entero(item.get('monto'), 0, 100_000_000)
        if monto is None:
            return jsonify({'error': f'Valor inválido en {nombre}'}), 400
        activo = bool(item.get('activo'))
        if activo and monto <= 0:
            return jsonify({'error': f'{nombre}: indica un valor mayor a 0 para activarlo'}), 400
        c = CobroConcepto.query.filter_by(school_id=sid, year=year, concepto=clave).first()
        if c is None:
            c = CobroConcepto(school_id=sid, year=year, concepto=clave)
            db.session.add(c)
        c.monto, c.activo = monto, activo
        if mensual:
            cuotas = _entero(item.get('cuotas'), 1, 12)
            mes = _entero(item.get('mes_inicio'), 1, 12)
            if cuotas is None or mes is None:
                return jsonify({'error': f'{nombre}: cuotas entre 1 y 12 y mes de inicio válido'}), 400
            c.cuotas, c.mes_inicio = cuotas, mes
    db.session.commit()
    return jsonify({'year': year, 'conceptos': configuracion(sid, year)})


# ── Estado de cuenta ─────────────────────────────────────────────────────────

def _mes_de(conf, cuota):
    return MESES[(conf['mes_inicio'] - 1 + cuota - 1) % 12]


def estado_cuenta(conf, pagos, year, hoy=None):
    """Cargos de los conceptos activos con lo pagado en cada uno.

    Una cuota está 'pagado' si lo abonado cubre el valor, 'parcial' si hay algo,
    'vencido' si es mensual, nada pagado y su mes ya pasó; si no, 'pendiente'.
    """
    hoy = hoy or date.today()
    por_cargo = {}
    for p in pagos:
        por_cargo.setdefault((p.concepto, p.cuota or 0), []).append(p)
    cargos = []
    for c in conf:
        if not c['activo']:
            continue
        numeros = range(1, c['cuotas'] + 1) if c['mensual'] else [0]
        for n in numeros:
            ps = por_cargo.get((c['concepto'], n), [])
            pagado = sum(p.monto for p in ps)
            if n:
                k = c['mes_inicio'] - 1 + n - 1          # meses desde enero del año
                mes_cuota = (year + k // 12, k % 12 + 1)
            else:
                mes_cuota = None
            if pagado >= c['monto']:
                est = 'pagado'
            elif pagado > 0:
                est = 'parcial'
            elif mes_cuota is not None and (hoy.year, hoy.month) > mes_cuota:
                est = 'vencido'
            else:
                est = 'pendiente'
            cargos.append({
                'concepto': c['concepto'], 'nombre': c['nombre'], 'cuota': n,
                'detalle': _mes_de(c, n) if n else None,
                'monto': c['monto'], 'pagado': pagado,
                'saldo': max(c['monto'] - pagado, 0), 'estado': est,
                'pagos': [{'id': p.id, 'monto': p.monto, 'fecha': p.fecha.isoformat(),
                           'medio': p.medio, 'nota': p.nota} for p in ps],
            })
    return cargos


def _resumen(cargos):
    total = sum(c['monto'] for c in cargos)
    pagado = sum(min(c['pagado'], c['monto']) for c in cargos)
    return {'total': total, 'pagado': pagado, 'saldo': total - pagado,
            'vencidas': sum(1 for c in cargos if c['estado'] == 'vencido')}


def _alumno(student_id, sid):
    a = User.query.filter_by(id=student_id, school_id=sid, role='alumno').first()
    if a is None:
        from werkzeug.exceptions import NotFound
        raise NotFound('Alumno no encontrado')
    return a


@cobros_bp.route('/alumnos/<int:student_id>', methods=['GET'])
@colegio_required
def cuenta_alumno(student_id):
    sid, year = _sid(), _year()
    _alumno(student_id, sid)
    conf = configuracion(sid, year)
    pagos = PagoAlumno.query.filter_by(school_id=sid, student_id=student_id, year=year)\
        .order_by(PagoAlumno.fecha, PagoAlumno.id).all()
    cargos = estado_cuenta(conf, pagos, year)
    return jsonify({'year': year, 'cargos': cargos, 'resumen': _resumen(cargos),
                    'hay_activos': any(c['activo'] for c in conf), 'medios': list(MEDIOS)})


@cobros_bp.route('/alumnos/<int:student_id>/pagos', methods=['POST'])
@colegio_required
def registrar_pago(student_id):
    sid, year = _sid(), _year()
    _alumno(student_id, sid)
    d = request.get_json(silent=True) or {}
    clave = d.get('concepto')
    conf = {c['concepto']: c for c in configuracion(sid, year)}
    c = conf.get(clave)
    if c is None or not c['activo']:
        return jsonify({'error': 'Ese cobro no está activo para el año'}), 400
    cuota = _entero(d.get('cuota', 0), 0, 12)
    if c['mensual'] and not (cuota and cuota <= c['cuotas']):
        return jsonify({'error': 'Elige la cuota (mes) que se paga'}), 400
    if not c['mensual']:
        cuota = 0
    monto = _entero(d.get('monto'), 1, 100_000_000)
    if not monto:
        return jsonify({'error': 'Indica el monto pagado'}), 400
    try:
        fecha = datetime.strptime(d.get('fecha') or '', '%Y-%m-%d').date()
    except ValueError:
        return jsonify({'error': 'Fecha inválida'}), 400
    medio = d.get('medio') if d.get('medio') in MEDIOS else None
    nota = (d.get('nota') or '').strip()[:300] or None
    p = PagoAlumno(school_id=sid, student_id=student_id, year=year, concepto=clave,
                   cuota=cuota, monto=monto, fecha=fecha, medio=medio, nota=nota,
                   created_by=_uid())
    db.session.add(p)
    db.session.commit()
    return jsonify({'id': p.id}), 201


@cobros_bp.route('/pagos/<int:pago_id>', methods=['DELETE'])
@colegio_required
def anular_pago(pago_id):
    p = PagoAlumno.query.filter_by(id=pago_id, school_id=_sid()).first()
    if p is None:
        return jsonify({'error': 'Pago no encontrado'}), 404
    db.session.delete(p)
    db.session.commit()
    return jsonify({'ok': True})


# ── Informe Excel ────────────────────────────────────────────────────────────

def _filas_informe(sid, year, course_id=None):
    q = Enrollment.query.join(Course, Enrollment.course_id == Course.id)\
        .filter(Course.school_id == sid, Enrollment.year == year)
    if course_id:
        q = q.filter(Course.id == course_id)
    con_pagos = {p.student_id for p in PagoAlumno.query.filter_by(school_id=sid, year=year)
                 .with_entities(PagoAlumno.student_id).all()}
    vistos, filas = set(), []
    for e in q.all():
        estado = e.status or ('activo' if e.is_active else 'retirado')
        if estado not in VIGENTES and e.student_id not in con_pagos:
            continue
        if e.student_id in vistos:
            continue
        vistos.add(e.student_id)
        filas.append((e, estado))
    cursos = {c.id: c for c in Course.query.filter_by(school_id=sid).all()}
    filas.sort(key=lambda x: (cursos[x[0].course_id].name or '' if x[0].course_id in cursos else '',
                              (x[0].student.last_name or '').lower() if x[0].student else ''))
    return filas


@cobros_bp.route('/informe.xlsx', methods=['GET'])
@colegio_required
def informe():
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter

    sid, year = _sid(), _year()
    course_id = request.args.get('course_id', type=int)
    conf = configuracion(sid, year)
    activos = [c for c in conf if c['activo']]
    if not activos:
        return jsonify({'error': f'No hay cobros activos para {year}. Actívalos en Parámetros del colegio.'}), 400

    filas = _filas_informe(sid, year, course_id)
    ids = [e.student_id for e, _ in filas]
    pagos_por_alumno = {}
    for p in PagoAlumno.query.filter(PagoAlumno.school_id == sid, PagoAlumno.year == year,
                                     PagoAlumno.student_id.in_(ids or [0]))\
            .order_by(PagoAlumno.fecha, PagoAlumno.id).all():
        pagos_por_alumno.setdefault(p.student_id, []).append(p)
    titulares = {m.student_id: m for m in StudentFamilyMember.query.filter(
        StudentFamilyMember.student_id.in_(ids or [0]),
        StudentFamilyMember.guardian_role == 'titular').all()}

    negrita = Font(bold=True, color='FFFFFF')
    fondo = PatternFill('solid', fgColor='2B1B14')
    rojo = PatternFill('solid', fgColor='FDE2D7')
    verde = PatternFill('solid', fgColor='DDF0E6')
    amarillo = PatternFill('solid', fgColor='FFF0C7')
    pesos = '"$"#,##0'

    def cabecera(h, titulos, anchos):
        h.append(titulos)
        for i, w in enumerate(anchos, start=1):
            cel = h.cell(row=1, column=i)
            cel.font, cel.fill = negrita, fondo
            cel.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
            h.column_dimensions[get_column_letter(i)].width = w
        h.freeze_panes = 'D2'

    wb = Workbook()

    # Hoja 1: resumen por alumno
    h = wb.active
    h.title = 'Resumen'
    tit = ['Curso', 'Alumno', 'RUT', 'Estado matrícula', 'Apoderado', 'Teléfono apoderado']
    anchos = [14, 32, 14, 14, 28, 16]
    for c in activos:
        tit.append(f"{c['nombre']}" + (f" (cuotas pagadas de {c['cuotas']})" if c['mensual'] else ''))
        anchos.append(18)
    tit += ['Total a pagar', 'Total pagado', 'Saldo', 'Cuotas vencidas']
    anchos += [14, 14, 14, 12]
    cabecera(h, tit, anchos)
    totales = {'total': 0, 'pagado': 0, 'saldo': 0}
    cuentas = {}
    for e, estado in filas:
        a = e.student
        curso = db.session.get(Course, e.course_id)
        cargos = estado_cuenta(conf, pagos_por_alumno.get(e.student_id, []), year)
        cuentas[e.student_id] = cargos
        r = _resumen(cargos)
        t = titulares.get(e.student_id)
        fila = [curso.name if curso else '', f'{a.last_name}, {a.first_name}' if a else '',
                a.rut if a else '', estado.replace('_', ' ').capitalize(),
                t.full_name if t else '', t.phone if t else '']
        colores = []
        for c in activos:
            mios = [x for x in cargos if x['concepto'] == c['concepto']]
            if c['mensual']:
                n = sum(1 for x in mios if x['estado'] == 'pagado')
                fila.append(f"{n} de {c['cuotas']}")
                colores.append(verde if n == c['cuotas'] else rojo if any(x['estado'] == 'vencido' for x in mios) else None)
            else:
                x = mios[0]
                fila.append('Pagado' if x['estado'] == 'pagado' else
                            f"Abonó ${x['pagado']:,}".replace(',', '.') if x['estado'] == 'parcial' else 'Pendiente')
                colores.append(verde if x['estado'] == 'pagado' else amarillo if x['estado'] == 'parcial' else rojo)
        fila += [r['total'], r['pagado'], r['saldo'], r['vencidas']]
        h.append(fila)
        fil = h.max_row
        for i, color in enumerate(colores):
            if color:
                h.cell(row=fil, column=7 + i).fill = color
        for k in totales:
            totales[k] += r[k]
    base = 7 + len(activos)
    h.append([''] * (base - 2) + ['TOTAL', '', totales['total'], totales['pagado'], totales['saldo']])
    for cel in h[h.max_row]:
        cel.font = Font(bold=True)
    for fila in h.iter_rows(min_row=2, min_col=base, max_col=base + 2):
        for cel in fila:
            cel.number_format = pesos
    h.auto_filter.ref = f'A1:{get_column_letter(len(tit))}{max(h.max_row - 1, 1)}'

    # Una hoja por cobro mensual: alumno × mes
    for c in [c for c in activos if c['mensual']]:
        hm = wb.create_sheet(c['nombre'][:31])
        meses = [_mes_de(c, n) for n in range(1, c['cuotas'] + 1)]
        cabecera(hm, ['Curso', 'Alumno', 'RUT'] + meses + ['Pagado', 'Saldo'],
                 [14, 32, 14] + [12] * len(meses) + [14, 14])
        for e, _ in filas:
            a = e.student
            curso = db.session.get(Course, e.course_id)
            mios = [x for x in cuentas[e.student_id] if x['concepto'] == c['concepto']]
            hm.append([curso.name if curso else '', f'{a.last_name}, {a.first_name}' if a else '',
                       a.rut if a else ''] + [x['pagado'] or None for x in mios]
                      + [sum(min(x['pagado'], x['monto']) for x in mios), sum(x['saldo'] for x in mios)])
            fil = hm.max_row
            for i, x in enumerate(mios):
                cel = hm.cell(row=fil, column=4 + i)
                cel.number_format = pesos
                cel.fill = {'pagado': verde, 'parcial': amarillo, 'vencido': rojo}.get(x['estado'], PatternFill())
            for col in (4 + len(mios), 5 + len(mios)):
                hm.cell(row=fil, column=col).number_format = pesos

    # Detalle de todos los pagos
    hd = wb.create_sheet('Detalle de pagos')
    cabecera(hd, ['Fecha', 'Curso', 'Alumno', 'Concepto', 'Cuota', 'Monto', 'Medio de pago', 'Nota'],
             [12, 14, 32, 30, 12, 14, 16, 30])
    hd.freeze_panes = 'A2'
    nombres = {c['concepto']: c for c in conf}
    for e, _ in filas:
        a = e.student
        curso = db.session.get(Course, e.course_id)
        for p in pagos_por_alumno.get(e.student_id, []):
            c = nombres.get(p.concepto)
            hd.append([p.fecha, curso.name if curso else '', f'{a.last_name}, {a.first_name}' if a else '',
                       c['nombre'] if c else p.concepto,
                       _mes_de(c, p.cuota) if c and p.cuota else '', p.monto, p.medio or '', p.nota or ''])
            hd.cell(row=hd.max_row, column=1).number_format = 'DD-MM-YYYY'
            hd.cell(row=hd.max_row, column=6).number_format = pesos

    # Valores del año
    hv = wb.create_sheet('Valores')
    cabecera(hv, ['Concepto', 'Valor', 'Cuotas', 'Desde'], [32, 14, 10, 14])
    hv.freeze_panes = 'A2'
    for c in activos:
        hv.append([c['nombre'], c['monto'], c['cuotas'] if c['mensual'] else 1,
                   MESES[c['mes_inicio'] - 1] if c['mensual'] else ''])
        hv.cell(row=hv.max_row, column=2).number_format = pesos

    buf = io.BytesIO()
    wb.save(buf)
    nombre = f'informe_pagos_{year}.xlsx'
    return Response(buf.getvalue(),
                    mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition': f'attachment; filename="{nombre}"',
                             'Cache-Control': 'private, no-store'})
