"""Certificado de alumno regular, con el formato del colegio (una hoja A4)."""
import io
import re
from datetime import date
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from servicios.ficha_matricula_pdf import _img_from_data_url

ORDINALES = {1: 'PRIMER', 2: 'SEGUNDO', 3: 'TERCER', 4: 'CUARTO',
             5: 'QUINTO', 6: 'SEXTO', 7: 'SÉPTIMO', 8: 'OCTAVO'}
MESES = ['ENERO', 'FEBRERO', 'MARZO', 'ABRIL', 'MAYO', 'JUNIO', 'JULIO', 'AGOSTO',
         'SEPTIEMBRE', 'OCTUBRE', 'NOVIEMBRE', 'DICIEMBRE']
MARGEN = 25 * mm
ANCHO = A4[0] - 2 * MARGEN


def curso_texto(course):
    """«TERCER AÑO “A”» para «3° A» / «3° Básico»; si no se reconoce, el nombre tal cual."""
    nombre = (course.name or '').strip()
    letra = (course.letter or '').strip() or (nombre[-1] if nombre and nombre[-1].isalpha() else '')
    m = re.search(r'(\d)', f'{course.level or ""} {nombre}')
    if m and int(m.group(1)) in ORDINALES and letra:
        return f'{ORDINALES[int(m.group(1))]} AÑO “{letra.upper()}”'
    return (nombre or course.level or '').upper()


def nivel_texto(course):
    ref = f'{course.level or ""} {course.name or ""}'.lower()
    return 'de Educación Parvularia' if ('kinder' in ref or 'transici' in ref) else 'de Educación Básica'


def build_certificado_alumno_regular(alumno, school, course, year, numero, jornada, matricula,
                                     ciudad, hoy=None):
    """Devuelve los bytes del PDF. No toca la base de datos."""
    hoy = hoy or date.today()
    base = ParagraphStyle('base', fontName='Helvetica', fontSize=8.6, leading=11,
                          textColor=colors.HexColor('#111111'))
    cuerpo = ParagraphStyle('cuerpo', fontName='Helvetica', fontSize=11.5, leading=21,
                            alignment=TA_JUSTIFY, textColor=colors.black)
    titulo = ParagraphStyle('titulo', fontName='Helvetica-Bold', fontSize=15, leading=19,
                            alignment=TA_CENTER, textColor=colors.black)
    derecha = ParagraphStyle('der', parent=cuerpo, alignment=TA_RIGHT)
    firma = ParagraphStyle('firma', fontName='Helvetica-Bold', fontSize=10.5, leading=13,
                           alignment=TA_CENTER)
    firma_sub = ParagraphStyle('firmasub', fontName='Helvetica', fontSize=10, leading=12,
                               alignment=TA_CENTER)

    # Encabezado: datos del establecimiento y, si hay, el escudo
    lineas = [f'<b>{escape((school.name or "").upper())}</b>']
    if school.rbd:
        lineas[0] += f'  ·  R.B.D. {escape(school.rbd)}'
    if school.subtitulo:
        lineas.append(escape(school.subtitulo))
    datos = ' · '.join(x for x in [school.address, f'Fono: {school.phone}' if school.phone else None,
                                   school.email] if x)
    if datos:
        lineas.append(escape(datos))
    logo = _img_from_data_url(school.logo_url, 24 * mm, 24 * mm) if school.logo_url else None
    cab = Table([[Paragraph('<br/>'.join(lineas), base), logo or '']],
                colWidths=[ANCHO - 26 * mm, 26 * mm])
    cab.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'),
                             ('LEFTPADDING', (0, 0), (-1, -1), 0),
                             ('RIGHTPADDING', (0, 0), (-1, -1), 0)]))

    nombre = escape(f'{alumno.first_name or ""} {alumno.last_name or ""}'.strip().upper())
    rut = escape(alumno.rut or '—')
    curso = escape(curso_texto(course))
    nivel = nivel_texto(course)
    ciudad_mayus = escape((ciudad or '').upper())

    fila_nombre = Table([[Paragraph(f'<b>{nombre}</b>', cuerpo),
                          Paragraph(f'<b>RUN : {rut}</b>', cuerpo)]],
                        colWidths=[ANCHO * 0.66, ANCHO * 0.34])
    fila_nombre.setStyle(TableStyle([('LEFTPADDING', (0, 0), (-1, -1), 0),
                                     ('RIGHTPADDING', (0, 0), (-1, -1), 0),
                                     ('VALIGN', (0, 0), (-1, -1), 'BOTTOM')]))

    bloque_firma = Table([
        [''],
        [Paragraph(escape((school.rector or '').upper()), firma)],
        [Paragraph('Director(a)', firma_sub)],
    ], colWidths=[ANCHO * 0.7], rowHeights=[10 * mm, None, None])
    bloque_firma.setStyle(TableStyle([
        ('LINEABOVE', (0, 0), (0, 0), 0.8, colors.black),
        ('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0),
    ]))
    bloque_firma.hAlign = 'CENTER'

    historia = [
        cab,
        Spacer(1, 16 * mm),
        Paragraph(f'<u>CERTIFICADO DE ALUMNO REGULAR</u>', titulo),
        Paragraph(f'N° {numero}/{year}', derecha),
        Spacer(1, 10 * mm),
        Paragraph('Se Certifica que el/la alumno/a:', cuerpo),
        Spacer(1, 2 * mm),
        fila_nombre,
        Spacer(1, 6 * mm),
        Paragraph(
            'Se encuentra Matriculado en este Establecimiento Educacional en el Curso '
            f'correspondiente a <b>{curso}</b> {nivel} para el Año Escolar {year} - '
            f'Jornada {escape(jornada)}, teniendo el N° <b>{escape(matricula or "—")}</b> de '
            'Matrícula en el Registro Escolar del presente año.', cuerpo),
        Spacer(1, 8 * mm),
        Paragraph('Se extiende el presente Certificado a petición del Apoderado para los fines '
                  'que estime convenientes.', cuerpo),
        Spacer(1, 40 * mm),
        bloque_firma,
        Spacer(1, 18 * mm),
        Paragraph(f'{ciudad_mayus} - {hoy.day:02d} - {MESES[hoy.month - 1]} - {hoy.year}.-', base),
    ]
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=MARGEN, rightMargin=MARGEN,
                            topMargin=18 * mm, bottomMargin=18 * mm,
                            title=f'Certificado de alumno regular N° {numero}/{year}',
                            author=school.name or '')
    doc.build(historia)
    return buf.getvalue()
