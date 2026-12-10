"""Carga la asistencia diaria desde los «Informe de Asistencia Mensual» en PDF
del sistema anterior (un PDF por curso y mes).

Cada día de cada alumno es un ícono dibujado (no texto); se lee por su color:
  verde  ✓ → presente (P)          naranjo ✗ → ausente (A)
  rojo   ⊗ → sin clases (no se graba)  azul ⊖ → aún no matriculado (no se graba)
La columna «A» del PDF (días asistidos) se usa para comprobar la lectura.

Por cada curso y mes reemplaza la asistencia que hubiera en ese mes.
No importa app.py (eso correría las migraciones contra la base).
Requiere PyMuPDF (pip install pymupdf). Sin --aplicar solo muestra lo que haría.

    cd backend
    DATABASE_URL=postgresql://... python3 scripts/importar_asistencia_pdf.py \\
        --colegio "Franz Liszt" ~/Downloads/*Asistencia*.pdf
    ... --aplicar
"""
import argparse
import calendar
import os
import re
import sys
import unicodedata
from datetime import date, datetime

import fitz  # PyMuPDF
from sqlalchemy import MetaData, Table, create_engine, text

MESES = {m: i for i, m in enumerate(
    ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto',
     'septiembre', 'octubre', 'noviembre', 'diciembre'], start=1)}
# Color de relleno del ícono → estado (None: día sin registro)
COLORES = {
    (0.09, 0.54, 0.19): 'P',
    (0.73, 0.54, 0.02): 'A',
    (0.71, 0.07, 0.17): None,   # sin clases
    (0.12, 0.21, 0.6): None,    # no matriculado aún
}


def norm(s):
    s = unicodedata.normalize('NFKD', str(s or '')).encode('ascii', 'ignore').decode()
    return ' '.join(re.sub(r'[^a-z0-9 ]', ' ', s.lower()).split())


def leer_pdf(ruta):
    """{'curso': '6°A Básica', 'anio', 'mes', 'alumnos': [{'n', 'nombre', 'dias': {d: 'P'|'A'|None}, 'total'}]}"""
    pag = fitz.open(ruta)[0]
    palabras = pag.get_text('words')   # (x0, y0, x1, y1, texto, bloque, línea, n)
    titulo = next(l for l in pag.get_text().splitlines() if re.search(r' - \w+ \d{4}$', l.strip()))
    m = re.match(r'(.*) - (\w+) (\d{4})$', titulo.strip())
    curso, mes, anio = m.group(1), MESES[m.group(2).lower()], int(m.group(3))
    n_dias = calendar.monthrange(anio, mes)[1]

    # Columnas de días: «01»…«31» en la fila de encabezado
    cab = [w for w in palabras if re.fullmatch(r'\d\d', w[4]) and 1 <= int(w[4]) <= 31]
    y_cab = min(w[1] for w in cab)
    cols = {int(w[4]): (w[0] + w[2]) / 2 for w in cab if abs(w[1] - y_cab) < 3}
    if sorted(cols) != list(range(1, n_dias + 1)):
        raise ValueError(f'{os.path.basename(ruta)}: columnas de días {sorted(cols)}')
    x_primer_dia = min(cols.values()) - 8
    ancho = (max(cols.values()) - min(cols.values())) / max(1, n_dias - 1)
    x_total = max(w[0] for w in palabras if w[4] == 'A' and abs(w[1] - y_cab) < 25)

    # Filas: el Nº en la columna de la izquierda (el encabezado «Nombre» va
    # centrado, así que el límite es el encabezado «Nº»)
    x_num = max(w[2] for w in palabras if w[4] in ('Nº', 'N°') and abs(w[1] - y_cab) < 25)
    filas = []
    for w in palabras:
        if w[1] > y_cab + 5 and w[0] < x_num and re.fullmatch(r'\d+', w[4]):
            filas.append({'n': int(w[4]), 'y': (w[1] + w[3]) / 2, 'x_fin_num': w[2], 'dias': {}})
    if not filas:
        raise ValueError(f'{os.path.basename(ruta)}: no hay alumnos')
    filas.sort(key=lambda f: f['y'])
    # Banda de cada fila: hasta la mitad de la distancia con la vecina (los
    # nombres largos se parten en dos líneas dentro de la misma fila)
    for i, f in enumerate(filas):
        arriba = (filas[i - 1]['y'] + f['y']) / 2 if i else f['y'] - 8
        abajo = (filas[i + 1]['y'] + f['y']) / 2 if i + 1 < len(filas) else f['y'] + 8
        en_fila = [p for p in palabras if arriba <= (p[1] + p[3]) / 2 < abajo]
        f['nombre'] = ' '.join(p[4] for p in sorted(en_fila, key=lambda p: (round(p[1]), p[0]))
                               if f['x_fin_num'] < p[0] < x_primer_dia)
        total = [p[4] for p in en_fila if p[0] >= x_total - 4]
        f['total'] = int(total[0]) if total and total[0].isdigit() else None
        f['banda'] = (arriba, abajo)

    # Íconos: cada trazo de color cae en una celda (día × alumno)
    for d in pag.get_drawings():
        color = tuple(round(c, 2) for c in (d.get('fill') or ()))
        if color not in COLORES:
            continue
        r = d['rect']
        xc, yc = (r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2
        dia = min(cols, key=lambda k: abs(cols[k] - xc))
        fila = next((f for f in filas if f['banda'][0] <= yc < f['banda'][1]), None)
        if fila is None or abs(cols[dia] - xc) > ancho * 0.6:
            continue
        previo = fila['dias'].get(dia, '-')
        estado = COLORES[color]
        if previo != '-' and previo != estado:
            raise ValueError(f'{os.path.basename(ruta)}: {fila["nombre"]} día {dia} con dos íconos')
        fila['dias'][dia] = estado
    for f in filas:
        for k in ('y', 'x_fin_num', 'banda'):
            f.pop(k)
    return {'curso': curso, 'anio': anio, 'mes': mes, 'n_dias': n_dias, 'alumnos': filas}


def clave_curso(texto):
    """'6°A Básica' → '6 basico a' · 'Kinder A' → 'kinder a'."""
    n = norm(texto)
    m = re.match(r'(\d+)\s*([a-z])\s+basic', n)
    if m:
        return f'{m.group(1)} basico {m.group(2)}'
    m = re.search(r'kinder\s+([a-z])\b', n)
    return f'kinder {m.group(1)}' if m else None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('pdfs', nargs='+')
    ap.add_argument('--colegio', required=True)
    ap.add_argument('--aplicar', action='store_true')
    args = ap.parse_args()

    url = os.environ.get('DATABASE_URL') or sys.exit('Falta DATABASE_URL')
    if url.startswith('postgres://'):
        url = url.replace('postgres://', 'postgresql://', 1)
    conexion = {'keepalives': 1, 'keepalives_idle': 30, 'keepalives_interval': 10,
                'keepalives_count': 5, 'connect_timeout': 20} if url.startswith('postgresql') else {}
    eng = create_engine(url, connect_args=conexion, pool_pre_ping=True)
    tabla = Table('asistencias', MetaData(), autoload_with=eng)
    con = eng.connect()
    tx = con.begin()
    if not args.aplicar and eng.dialect.name == 'postgresql':
        con.execute(text('SET TRANSACTION READ ONLY'))
    q = lambda sql, **kw: con.execute(text(sql), kw).fetchall()

    escuelas = q("select id, name from schools where lower(name) like lower(:n)", n=f'%{args.colegio}%')
    if len(escuelas) != 1:
        sys.exit(f'Se esperaba un colegio y hay {len(escuelas)}: {escuelas}')
    sid, sname = escuelas[0]
    print(f'\nColegio: {sname} (id {sid}) · {"APLICANDO" if args.aplicar else "vista previa"}\n')

    cursos, alumnos_curso, cerrados = {}, {}, set()
    tot = {'pdfs': 0, 'P': 0, 'A': 0, 'borradas': 0}
    avisos = []
    ahora = datetime.utcnow()
    for ruta in sorted(args.pdfs):
        archivo = os.path.basename(ruta)
        try:
            pdf = leer_pdf(ruta)
        except Exception as e:   # noqa: BLE001 — se informa y se sigue con los demás
            avisos.append(f'✗ {archivo}: no se pudo leer ({e})')
            continue
        anio = pdf['anio']
        if anio not in cursos:
            cursos[anio] = {}
            for cid, level, letter in q("select id, level, letter from courses where school_id=:s and year=:y",
                                        s=sid, y=anio):
                lv = norm(level)
                k = f'kinder {norm(letter)}' if 'kinder' in lv else f"{lv.replace(' basico', '')} basico {norm(letter)}"
                cursos[anio][k] = cid
            if q("select 1 from academic_years where school_id=:s and year=:y and status='cerrado'", s=sid, y=anio):
                cerrados.add(anio)
        if anio in cerrados:
            avisos.append(f'✗ {archivo}: el año {anio} está cerrado')
            continue
        cid = cursos[anio].get(clave_curso(pdf['curso']))
        if not cid:
            avisos.append(f'✗ {archivo}: curso «{pdf["curso"]}» {anio} no está en la plataforma')
            continue
        if cid not in alumnos_curso:
            alumnos_curso[cid] = [(u, norm(f'{ln} {fn}'), set(norm(f'{ln} {fn}').split())) for u, fn, ln in q(
                "select u.id, u.first_name, u.last_name from enrollments e join users u on u.id=e.student_id "
                "where e.course_id=:c", c=cid)]

        def buscar(nombre):
            n = norm(nombre)
            hits = [u for u, full, _t in alumnos_curso[cid] if full == n]
            if len(hits) != 1:
                toks = set(n.split())
                hits = [u for u, _f, t in alumnos_curso[cid] if t <= toks or toks <= t]
            return hits[0] if len(hits) == 1 else None

        filas, sin_alumno, no_cuadra, finde = [], [], [], 0
        for a in pdf['alumnos']:
            st = buscar(a['nombre'])
            if not st:
                sin_alumno.append(a['nombre'])
                continue
            presentes = sum(1 for e in a['dias'].values() if e == 'P')
            if a['total'] is not None and presentes != a['total']:
                no_cuadra.append(f"{a['nombre']} (leídos {presentes}, PDF {a['total']})")
            for d, estado in sorted(a['dias'].items()):
                if estado is None:
                    continue
                dia = date(anio, pdf['mes'], d)
                if dia.weekday() >= 5:
                    finde += 1
                    continue
                filas.append({'school_id': sid, 'course_id': cid, 'student_id': st, 'fecha': dia,
                              'estado': estado, 'registrado_por': None, 'updated_at': ahora})
        if no_cuadra:
            avisos.extend(f'✗ {archivo}: no cuadra {x}' for x in no_cuadra)
            print(f'  ✗ {archivo}: la lectura no cuadra con la columna A, no se carga')
            continue

        desde, hasta = date(anio, pdf['mes'], 1), date(anio, pdf['mes'], pdf['n_dias'])
        previas = q("select count(*) from asistencias where course_id=:c and fecha between :d and :h",
                    c=cid, d=desde, h=hasta)[0][0]
        if args.aplicar:
            con.execute(text("delete from asistencias where course_id=:c and fecha between :d and :h"),
                        {'c': cid, 'd': desde, 'h': hasta})
            if filas:
                con.execute(tabla.insert(), filas)
            tx.commit()   # cada PDF queda entero; si se corta, se vuelve a correr
            tx = con.begin()
        np_ = sum(1 for f in filas if f['estado'] == 'P')
        na = len(filas) - np_
        tot['pdfs'] += 1
        tot['P'] += np_
        tot['A'] += na
        tot['borradas'] += previas
        extra = f' · reemplaza {previas}' if previas else ''
        extra += f' · {finde} marcas en fin de semana omitidas' if finde else ''
        print(f'  ✓ {archivo:<42} {len(pdf["alumnos"]) - len(sin_alumno):>2}/{len(pdf["alumnos"])} alumnos · '
              f'{np_:>4} presentes · {na:>3} ausentes{extra}')
        avisos.extend(f'✗ {archivo}: alumno «{n}» no está en el curso' for n in sin_alumno)

    print('\nAvisos:' if avisos else '\nSin avisos.')
    for a in avisos:
        print('  ' + a)
    print(f"\nPDF cargados: {tot['pdfs']} · presentes: {tot['P']} · ausentes: {tot['A']} · "
          f"registros previos reemplazados: {tot['borradas']}")
    if args.aplicar:
        tx.commit()
        print('✅ Grabado.')
    else:
        tx.rollback()
        print('Vista previa: no se grabó nada. Agrega --aplicar para grabar.')


if __name__ == '__main__':
    main()
