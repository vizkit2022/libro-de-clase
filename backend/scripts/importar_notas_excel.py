"""Carga notas desde las planillas Excel del sistema anterior (una por curso,
asignatura y semestre).

Cada planilla trae en A1:B3 «Curso:», «Asignatura:» y «Profesor:», en la fila 5
los encabezados («Nombre», «Nota 1\\n16 / 04», …, «Promedio») y desde la fila 6
un alumno por fila («APELLIDOS, NOMBRES»). El semestre sale del nombre del
archivo («1er Semestre» / «sem1»).

Por cada curso + asignatura + semestre:
  · crea la asignación curso–asignatura si no existe (con el profesor si calza);
  · borra las notas que hubiera en ese semestre y graba las de la planilla,
    publicadas, con «Nota k · dd/mm» en la descripción.

Las planillas con conceptos (MB, B, OL…) se saltan mientras la base no tenga
la columna grades.concepto.

No importa app.py a propósito: eso correría las migraciones contra la base.
Sin --aplicar solo muestra lo que haría (y deshace todo).

    cd backend
    DATABASE_URL=postgresql://... python3 scripts/importar_notas_excel.py \\
        --colegio "Franz Liszt" --anio 2026 ~/Downloads/*Basica*.xlsx
    ... --aplicar
"""
import argparse
import hashlib
import os
import re
import sys
import unicodedata
from datetime import datetime

import openpyxl
from sqlalchemy import MetaData, Table, create_engine, inspect, text

CONCEPTOS = {'MB', 'B', 'S', 'I', 'OL', 'OD', 'ONL', 'NO'}


def norm(s):
    s = unicodedata.normalize('NFKD', str(s or '')).encode('ascii', 'ignore').decode()
    s = re.sub(r'[^a-z0-9 ]', ' ', s.lower())
    s = re.sub(r'\bcs\b', 'ciencias', s)
    return ' '.join(s.split())


def semestre_de(nombre_archivo):
    n = norm(nombre_archivo)
    if re.search(r'\b(1er semestre|sem1)\b', n):
        return 1
    if re.search(r'\b(2do semestre|sem2)\b', n):
        return 2
    return None


def leer_planilla(ruta):
    ws = openpyxl.load_workbook(ruta, data_only=True).active
    filas = list(ws.iter_rows(values_only=True))
    cab = {str(f[0]).strip().rstrip(':').lower(): f[1] for f in filas[:4] if f and f[0]}
    enc = filas[4]
    cols = []   # (indice, numero de nota, 'dd/mm')
    for i, h in enumerate(enc):
        m = re.match(r'Nota\s*(\d+)\s*(?:\n\s*(\d+)\s*/\s*(\d+))?', str(h or ''))
        if m:
            fecha = f'{int(m.group(2)):02d}/{int(m.group(3)):02d}' if m.group(2) else None
            cols.append((i, int(m.group(1)), fecha))
    i_prom = next((i for i, h in enumerate(enc) if str(h or '').strip() == 'Promedio'), None)
    alumnos = []
    for f in filas[5:]:
        if not f or not f[1]:
            continue
        notas = []
        for i, k, fecha in cols:
            v = f[i]
            if isinstance(v, (int, float)):
                notas.append((k, fecha, round(float(v), 1), None))
            elif isinstance(v, str) and v.strip().upper() in CONCEPTOS:
                notas.append((k, fecha, None, v.strip().upper()))
            elif v not in (None, '-', ''):
                raise ValueError(f'{os.path.basename(ruta)}: valor raro {v!r} en {f[1]}')
        alumnos.append({'nombre': str(f[1]).strip(), 'notas': notas,
                        'promedio': f[i_prom] if i_prom is not None else None})
    return {'curso': cab.get('curso'), 'asignatura': cab.get('asignatura'),
            'profesor': cab.get('profesor'), 'alumnos': alumnos,
            'huella': hashlib.md5(repr(filas).encode()).hexdigest()}


def clave_curso(texto):
    """'6° B (BáSICA)' / level '6° Básico' + letra 'B' → '6 basico b'."""
    n = norm(texto)
    m = re.match(r'(\d+)\s+([a-z])\s+basica', n)
    return f'{m.group(1)} basico {m.group(2)}' if m else None


def promedio_chileno(vs):
    if not vs:
        return None
    return int(sum(vs) / len(vs) * 10 + 0.5 + 1e-9) / 10


class Alumnos:
    def __init__(self, filas):
        self.filas = [(sid, norm(ap), norm(nom)) for sid, nom, ap in filas]

    def buscar(self, nombre_planilla):
        ap, _, nom = nombre_planilla.partition(',')
        ap, nom = norm(ap), norm(nom)
        for prueba in (
            lambda a, n: a == ap and n == nom,
            lambda a, n: a == ap and n.split()[:1] == nom.split()[:1],
            lambda a, n: a == ap,
            lambda a, n: a.split()[:1] == ap.split()[:1] and n == nom,
        ):
            hits = [sid for sid, a, n in self.filas if prueba(a, n)]
            if len(hits) == 1:
                return hits[0]
            if len(hits) > 1:
                return None
        return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('planillas', nargs='+')
    ap.add_argument('--colegio', required=True)
    ap.add_argument('--anio', type=int, required=True)
    ap.add_argument('--aplicar', action='store_true')
    args = ap.parse_args()

    url = os.environ.get('DATABASE_URL') or sys.exit('Falta DATABASE_URL')
    if url.startswith('postgres://'):
        url = url.replace('postgres://', 'postgresql://', 1)
    conexion = {'keepalives': 1, 'keepalives_idle': 30, 'keepalives_interval': 10,
                'keepalives_count': 5, 'connect_timeout': 20} if url.startswith('postgresql') else {}
    eng = create_engine(url, connect_args=conexion, pool_pre_ping=True)
    cols_grades = {c['name'] for c in inspect(eng).get_columns('grades')}
    tabla_grades = Table('grades', MetaData(), autoload_with=eng)
    con = eng.connect()
    tx = con.begin()
    if not args.aplicar and eng.dialect.name == 'postgresql':
        con.execute(text('SET TRANSACTION READ ONLY'))
    q = lambda sql, **kw: con.execute(text(sql), kw).fetchall()

    def escribir(sql, params, contar=None):
        """En vista previa no escribe: devuelve lo que contaría `contar`."""
        if args.aplicar:
            return con.execute(text(sql), params)
        return contar

    escuelas = q("select id, name from schools where lower(name) like lower(:n)", n=f'%{args.colegio}%')
    if len(escuelas) != 1:
        sys.exit(f'Se esperaba un colegio y hay {len(escuelas)}: {escuelas}')
    sid, sname = escuelas[0]
    estado = q("select status from academic_years where school_id=:s and year=:y", s=sid, y=args.anio)
    if estado and estado[0][0] == 'cerrado':
        sys.exit(f'El año {args.anio} está cerrado en {sname}')
    periodos = {n: pid for pid, n in q(
        "select id, number from periods where school_id=:s and year=:y and period_type='semestral'",
        s=sid, y=args.anio)}
    cursos = {}
    for cid, nombre, level, letter in q(
            "select id, name, level, letter from courses where school_id=:s and year=:y", s=sid, y=args.anio):
        k = f"{norm(level).replace(' basico', '')} basico {norm(letter)}"
        cursos[k] = cid
    asignaturas = {norm(n): i for i, n in q("select id, name from subjects where school_id=:s", s=sid)}
    profes = [(uid, norm(fn), norm(ln)) for uid, fn, ln in q(
        "select id, first_name, last_name from users where school_id=:s and role in ('profesor','directivo','admin')",
        s=sid)]

    def buscar_profe(nombre):
        partes = norm(nombre).split()
        hits = [uid for uid, fn, ln in profes
                if fn.split()[:1] and fn.split()[0] in partes and all(p in partes for p in ln.split())]
        return hits[0] if len(hits) == 1 else None

    print(f'\nColegio: {sname} (id {sid}) · año {args.anio} · '
          f'{"APLICANDO" if args.aplicar else "vista previa"}\n')

    vistas = set()
    tot = {'planillas': 0, 'notas': 0, 'borradas': 0, 'asignaciones': 0, 'conceptos_saltados': 0}
    avisos = []
    alumnos_por_curso = {}
    nuevas = {}   # (curso, asignatura) → id creado (None en vista previa)
    ahora = datetime.utcnow()
    for ruta in sorted(args.planillas):
        archivo = os.path.basename(ruta)
        p = leer_planilla(ruta)
        sem = semestre_de(archivo)
        firma = (p['curso'], p['asignatura'], sem)
        if firma in vistas:
            print(f'  = {archivo}: repetida, se omite')
            continue
        vistas.add(firma)
        cid = cursos.get(clave_curso(p['curso']))
        subj = asignaturas.get(norm(p['asignatura']))
        pid = periodos.get(sem)
        if not (cid and subj and pid):
            avisos.append(f'✗ {archivo}: curso={cid} asignatura={subj} periodo={pid}')
            continue
        tiene_conceptos = any(c for a in p['alumnos'] for _, _, _, c in a['notas'])
        if tiene_conceptos and 'concepto' not in cols_grades:
            n = sum(1 for a in p['alumnos'] for _, _, _, c in a['notas'] if c)
            tot['conceptos_saltados'] += n
            print(f'  ⏸ {archivo}: {n} conceptos, pendiente hasta que el sistema los acepte')
            continue

        cs = q("select id, teacher_id from course_subjects where course_id=:c and subject_id=:s", c=cid, s=subj)
        if not cs and (cid, subj) in nuevas:
            cs = [(nuevas[(cid, subj)], profe)]
        profe = buscar_profe(p['profesor'] or '')
        if not profe:
            avisos.append(f'! {archivo}: profesor «{p["profesor"]}» no está en la plataforma')
        if cs:
            csid = cs[0][0]
            if profe and not cs[0][1]:
                escribir("update course_subjects set teacher_id=:t where id=:i", {'t': profe, 'i': csid})
        else:
            r = escribir("insert into course_subjects (course_id, subject_id, teacher_id, hours_per_week) "
                         "values (:c, :s, :t, 2) returning id", {'c': cid, 's': subj, 't': profe})
            csid = r.scalar() if r is not None else None
            nuevas[(cid, subj)] = csid
            tot['asignaciones'] += 1

        if cid not in alumnos_por_curso:
            alumnos_por_curso[cid] = Alumnos(q(
                "select u.id, u.first_name, u.last_name from enrollments e join users u on u.id=e.student_id "
                "where e.course_id=:c", c=cid))
        al = alumnos_por_curso[cid]

        previas = q("select count(*) from grades where course_subject_id=:c and period_id=:p",
                    c=csid, p=pid)[0][0] if csid else 0
        escribir("delete from grades where course_subject_id=:c and period_id=:p", {'c': csid, 'p': pid})
        borradas = previas
        tot['borradas'] += borradas
        n_notas, sin_alumno, prom_distinto = 0, [], 0
        lote = []
        for a in p['alumnos']:
            st = al.buscar(a['nombre'])
            if not st:
                sin_alumno.append(a['nombre'])
                continue
            nums = [v for _, _, v, _ in a['notas'] if v is not None]
            if isinstance(a['promedio'], (int, float)) and nums and \
                    abs(promedio_chileno(nums) - a['promedio']) > 0.05:
                prom_distinto += 1
            for k, fecha, valor, concepto in a['notas']:
                fila = {'student_id': st, 'course_subject_id': csid, 'period_id': pid, 'value': valor,
                        'description': f'Nota {k}' + (f' · {fecha}' if fecha else ''), 'grade_type': 'nota',
                        'created_by': profe, 'created_at': ahora, 'is_published': True, 'published_at': ahora}
                if 'columna' in cols_grades:
                    fila['columna'] = k
                if 'concepto' in cols_grades:
                    fila['concepto'] = concepto
                lote.append(fila)
                n_notas += 1
        if lote and args.aplicar:
            con.execute(tabla_grades.insert(), lote)   # en bloque: una ida a la base por planilla
        if args.aplicar:
            # Cada planilla queda grabada entera o no queda: si algo corta la
            # conexión se vuelve a correr y reemplaza lo ya cargado.
            tx.commit()
            tx = con.begin()
        tot['planillas'] += 1
        tot['notas'] += n_notas
        extra = f' · borra {borradas} previas' if borradas else ''
        extra += f' · {prom_distinto} promedios no cuadran' if prom_distinto else ''
        print(f'  ✓ {archivo:<62} {len(p["alumnos"]) - len(sin_alumno):>2}/{len(p["alumnos"])} alumnos · '
              f'{n_notas:>3} notas{extra}')
        for n in sin_alumno:
            avisos.append(f'✗ {archivo}: alumno «{n}» no está en el curso')

    print('\nAvisos:' if avisos else '\nSin avisos.')
    for a in sorted(set(avisos)):
        print('  ' + a)
    print(f"\nPlanillas cargadas: {tot['planillas']} · notas: {tot['notas']} · "
          f"asignaciones nuevas: {tot['asignaciones']} · notas previas borradas: {tot['borradas']} · "
          f"conceptos pendientes: {tot['conceptos_saltados']}")
    if args.aplicar:
        tx.commit()
        print('✅ Grabado.')
    else:
        tx.rollback()
        print('Vista previa: no se grabó nada. Agrega --aplicar para grabar.')


if __name__ == '__main__':
    main()
