"""Asistencia mensual: grilla curso × mes, con guardado inmediato por marca.

El profesor ve los cursos donde es jefe o hace clases; admin y directivo, todos.
Sábados y domingos no se registran. Los días antes de la matrícula o después
del retiro del alumno quedan fuera (no se pueden marcar).
"""
import calendar
from datetime import date

from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required, get_jwt

from models import db, Asistencia, ASISTENCIA_ESTADOS
from routes.access import ensure_course_open
from routes.personalidad import (staff_required, _cursos_visibles, _curso, _matriculas,
                                 _estado, _uid, _year_de)

asistencia_bp = Blueprint('asistencia', __name__)


def _rango(m):
    """(desde, hasta) en que el alumno pertenece al curso; None = sin límite."""
    desde = m.enrollment_date
    hasta = m.withdrawal_date if _estado(m) != 'activo' else None
    return desde, hasta


def _en_rango(dia, desde, hasta):
    return (desde is None or dia >= desde) and (hasta is None or dia <= hasta)


@asistencia_bp.route('/cursos', methods=['GET'])
@jwt_required()
@staff_required
def cursos():
    year = request.args.get('year', date.today().year, type=int)
    return jsonify([{'id': c.id, 'nombre': c.name, 'year': c.year}
                    for c in _cursos_visibles(year)]), 200


@asistencia_bp.route('/cursos/<int:course_id>', methods=['GET'])
@jwt_required()
@staff_required
def grilla(course_id):
    c = _curso(course_id)
    year = _year_de(c)
    mes = request.args.get('mes', date.today().month, type=int)
    if not 1 <= mes <= 12:
        return jsonify({'error': 'Mes inválido'}), 400
    n = calendar.monthrange(year, mes)[1]
    ini, fin = date(year, mes, 1), date(year, mes, n)

    ms = _matriculas(c)
    ids = [m.student_id for m in ms]
    marcas = {}
    if ids:
        for a in Asistencia.query.filter(Asistencia.course_id == c.id,
                                         Asistencia.student_id.in_(ids),
                                         Asistencia.fecha >= ini, Asistencia.fecha <= fin):
            marcas.setdefault(a.student_id, {})[a.fecha.day] = a.estado

    alumnos = []
    for m in ms:
        desde, hasta = _rango(m)
        alumnos.append({
            'id': m.student_id,
            'nombre': m.student.first_name, 'apellido': m.student.last_name,
            'estado': _estado(m),
            'desde': desde.isoformat() if desde else None,
            'hasta': hasta.isoformat() if hasta else None,
            'marcas': {str(d): e for d, e in marcas.get(m.student_id, {}).items()},
        })
    return jsonify({
        'curso': {'id': c.id, 'nombre': c.name, 'year': year},
        'mes': mes, 'dias': n,
        'hoy': date.today().isoformat(),
        'alumnos': alumnos,
    }), 200


@asistencia_bp.route('/cursos/<int:course_id>', methods=['PUT'])
@jwt_required()
@staff_required
def guardar(course_id):
    """Body: {marcas: [{student_id, fecha: 'YYYY-MM-DD', estado: 'P'|'A'|null}]}.

    estado null borra la marca. Devuelve cuántas se guardaron.
    """
    c = _curso(course_id)
    ensure_course_open(c)
    data = request.get_json(silent=True) or {}
    marcas = data.get('marcas')
    if not isinstance(marcas, list) or not marcas:
        return jsonify({'error': 'Faltan marcas'}), 400

    rangos = {m.student_id: _rango(m) for m in _matriculas(c)}
    hoy = date.today()
    uid = _uid()
    limpias = []
    for x in marcas:
        try:
            sid = int(x.get('student_id'))
            dia = date.fromisoformat(x.get('fecha'))
        except (TypeError, ValueError, AttributeError):
            return jsonify({'error': 'Marca inválida'}), 400
        estado = x.get('estado')
        if estado is not None and estado not in ASISTENCIA_ESTADOS:
            return jsonify({'error': 'Estado inválido'}), 400
        if sid not in rangos:
            return jsonify({'error': 'El alumno no es de este curso'}), 400
        if dia.year != _year_de(c) or dia.weekday() >= 5:
            return jsonify({'error': 'Ese día no se registra asistencia'}), 400
        if dia > hoy:
            return jsonify({'error': 'No se puede registrar asistencia de días futuros'}), 400
        if not _en_rango(dia, *rangos[sid]):
            continue  # fuera de su matrícula: se ignora sin cortar el lote
        limpias.append((sid, dia, estado))

    if limpias:
        existentes = {(a.student_id, a.fecha): a for a in Asistencia.query.filter(
            Asistencia.course_id == c.id,
            Asistencia.student_id.in_({s for s, _, _ in limpias}),
            Asistencia.fecha.in_({d for _, d, _ in limpias}))}
        for sid, dia, estado in limpias:
            fila = existentes.get((sid, dia))
            if estado is None:
                if fila:
                    db.session.delete(fila)
            elif fila:
                fila.estado, fila.registrado_por = estado, uid
            else:
                fila = Asistencia(school_id=c.school_id, course_id=c.id, student_id=sid,
                                  fecha=dia, estado=estado, registrado_por=uid)
                db.session.add(fila)
                existentes[(sid, dia)] = fila
        db.session.commit()
    return jsonify({'guardadas': len(limpias)}), 200
