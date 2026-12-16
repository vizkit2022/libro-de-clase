"""Sitio público de Recreo Edu: landing y captura de solicitudes de demo."""
import json
import os
import re
import urllib.request

from datetime import date

from flask import (Blueprint, request, jsonify, send_from_directory, Response,
                   abort)
from flask_jwt_extended import jwt_required, get_jwt

from models import db, PlanCatalogo, SolicitudDemo

sitio_bp = Blueprint('sitio', __name__)

LANDING_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'landing')
EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')


# La raíz muestra el sitio público. Va antes del catch-all de React, que
# de otro modo entrega la app y termina rebotando al login.
@sitio_bp.route('/')
@sitio_bp.route('/inicio')
@sitio_bp.route('/inicio/')
def landing():
    with open(os.path.join(LANDING_DIR, 'index.html'), encoding='utf-8') as f:
        return Response(_con_tramos(f.read()), mimetype='text/html')


def _uf(valor):
    return ('%.2f' % valor).rstrip('0').rstrip('.').replace('.', ',') + ' UF'


def _rango(t):
    return str(t.usuarios_min) if t.usuarios_min == t.usuarios_max else f'{t.usuarios_min} a {t.usuarios_max}'


def _resumen_tramos(tramos):
    primero, ultimo = tramos[0], tramos[-1]
    texto = f'desde {_uf(primero.monto_uf)} para {_rango(primero)} alumnos'
    if len(tramos) > 1:
        texto += f' hasta {_uf(ultimo.monto_uf)} para {_rango(ultimo)}'
    return texto


def _con_tramos(html):
    """Escribe los precios en el HTML del servidor, y no con JavaScript, para que también
    los lean los buscadores. El catálogo de planes es la única fuente de los valores."""
    tramos = PlanCatalogo.tramos_activos()
    tope = tramos[-1].usuarios_max if tramos else 0
    inicio = min(180, tope) or 1

    def uf_de(n):
        return next((t.monto_uf for t in tramos if t.usuarios_min <= n <= t.usuarios_max), None)

    ejemplo = uf_de(180)
    uf_inicial = uf_de(inicio)
    ofertas = ''.join(
        json.dumps({'@type': 'Offer', 'name': f'Plan Base, {_rango(t)} alumnos',
                    'price': ('%.2f' % t.monto_uf).rstrip('0').rstrip('.'), 'priceCurrency': 'CLF',
                    'description': f'{_uf(t.monto_uf)} al mes para colegios con {_rango(t)} alumnos '
                                   'matriculados. Docentes, administradores y apoderados no se cobran.',
                    'availability': 'https://schema.org/InStock'}, ensure_ascii=False) + ',\n'
        for t in tramos)
    valores = {
        'OFERTAS_TRAMOS': ofertas.rstrip('\n'),
        'FILAS_TRAMOS': '\n'.join(f'            <tr><td>{_rango(t)}</td><td>{_uf(t.monto_uf)}</td></tr>'
                                  for t in tramos),
        'RESUMEN_TRAMOS': _resumen_tramos(tramos) if tramos else 'según la cantidad de alumnos',
        'EJEMPLO_30': f'paga {_uf(ejemplo)} al mes' if ejemplo else 'conversa un Plan Especial',
        'PRECIO_DESDE': _uf(tramos[0].monto_uf) if tramos else 'Conversemos',
        'TOPE': str(tope),
        'MAX_CALCULADORA': str(tope + 1),
        'INICIO_CALCULADORA': str(inicio),
        'UF_INICIAL': _uf(uf_inicial) if uf_inicial else 'Conversemos',
        'TRAMOS_JS': json.dumps([[t.usuarios_max, t.monto_uf] for t in tramos]),
    }
    for clave, valor in valores.items():
        html = html.replace('{{%s}}' % clave, valor)
    return html


@sitio_bp.route('/inicio/img/<path:archivo>')
def landing_img(archivo):
    """Imágenes del sitio público."""
    return send_from_directory(os.path.join(LANDING_DIR, 'img'), archivo,
                               max_age=60 * 60 * 24 * 7)


@sitio_bp.route('/api/leads', methods=['POST'])
def crear_lead():
    """Público a propósito: lo llama el formulario del sitio, sin sesión."""
    d = request.get_json(silent=True) or request.form or {}
    nombre = (d.get('nombre') or '').strip()
    email = (d.get('email') or '').strip()

    if not nombre or not email:
        return jsonify({'error': 'El nombre y el correo son obligatorios'}), 400
    if not EMAIL_RE.match(email):
        return jsonify({'error': 'El correo no parece válido'}), 400

    def corto(valor, tope):
        return (str(valor).strip()[:tope] or None) if valor else None

    lead = SolicitudDemo(
        nombre=nombre[:200], email=email[:200],
        telefono=corto(d.get('telefono'), 50),
        colegio=corto(d.get('colegio'), 200),
        mensaje=corto(d.get('mensaje'), 2000),
        origen=corto(d.get('origen'), 60) or 'sitio',
    )
    db.session.add(lead)
    db.session.commit()
    return jsonify({'ok': True, 'mensaje': 'Solicitud recibida'}), 201


@sitio_bp.route('/api/leads', methods=['GET'])
@jwt_required()
def listar_leads():
    if get_jwt().get('role') != 'super_admin':
        return jsonify({'error': 'Acceso denegado'}), 403
    filas = SolicitudDemo.query.order_by(SolicitudDemo.created_at.desc()).all()
    return jsonify([f.to_dict() for f in filas]), 200


@sitio_bp.route('/api/leads/<int:lead_id>', methods=['PUT'])
@jwt_required()
def marcar_lead(lead_id):
    if get_jwt().get('role') != 'super_admin':
        return jsonify({'error': 'Acceso denegado'}), 403
    lead = SolicitudDemo.query.get_or_404(lead_id)
    d = request.get_json() or {}
    if 'atendida' in d:
        lead.atendida = bool(d['atendida'])
    db.session.commit()
    return jsonify(lead.to_dict()), 200


# ── Valor de la UF ────────────────────────────────────────────────────

# Lo pide la calculadora del sitio. Va por el servidor y no directo desde
# el navegador por dos razones: evita depender del CORS de un tercero y
# permite cachear, para no golpear el servicio una vez por visita.
#
# Hay dos fuentes porque mindicador.cl se cayó (502) el mismo día que se
# publicó la calculadora. Se consultan en orden y basta con que una
# responda.
_UF_CACHE = {'dia': None, 'valor': None, 'fecha': None}


def _leer_json(url):
    peticion = urllib.request.Request(
        url, headers={'User-Agent': 'RecreoEdu/1.0 (+https://kolevia.cl)'})
    with urllib.request.urlopen(peticion, timeout=8) as r:
        return json.loads(r.read().decode('utf-8'))


def _uf_gael():
    d = _leer_json('https://api.gael.cloud/general/public/monedas/UF')
    # Llega como texto y a la chilena: "41157,43"
    return float(str(d['Valor']).replace('.', '').replace(',', '.')), \
        str(d.get('Fecha') or '')[:10]


def _uf_mindicador():
    punto = (_leer_json('https://mindicador.cl/api/uf').get('serie') or [])[0]
    return float(punto['valor']), str(punto.get('fecha') or '')[:10]


_UF_FUENTES = (('gael', _uf_gael), ('mindicador', _uf_mindicador))


def _consultar_uf():
    """(respuesta, fallas). La respuesta es None si no hay ningún valor disponible."""
    hoy = date.today()
    if _UF_CACHE['dia'] == hoy and _UF_CACHE['valor']:
        return {'valor': _UF_CACHE['valor'], 'fecha': _UF_CACHE['fecha']}, []

    fallas = []
    for nombre, obtener in _UF_FUENTES:
        try:
            valor, fecha = obtener()
            valor = round(valor, 2)
            # Red de seguridad: si la fuente cambia de formato o devuelve
            # una cifra absurda, es preferible no mostrar pesos a mostrarlos
            # mal. La UF se mueve despacio, así que el rango es holgado.
            if not 10000 < valor < 200000:
                raise ValueError('valor fuera de rango: %s' % valor)
            _UF_CACHE.update({'dia': hoy, 'valor': valor, 'fecha': fecha})
            return {'valor': valor, 'fecha': fecha}, []
        except Exception as e:
            fallas.append('%s: %s' % (nombre, str(e)[:60]))

    # Último recurso: el valor bueno más reciente, aunque sea de otro día.
    # La página muestra la fecha, así que no engaña a nadie, y la UF cambia
    # centésimas al día: mejor eso que dejar la calculadora sin pesos.
    if _UF_CACHE['valor']:
        return {'valor': _UF_CACHE['valor'], 'fecha': _UF_CACHE['fecha'],
                'rezagado': True}, fallas
    return None, fallas


def valor_uf_hoy():
    """El valor de la UF para calcular un cobro, o None si no se pudo obtener."""
    respuesta, _ = _consultar_uf()
    return respuesta['valor'] if respuesta else None


def uf_vigente_para_cobro():
    """Como valor_uf_hoy, pero sin aceptar un valor rezagado: cambia cobros ya suscritos."""
    respuesta, _ = _consultar_uf()
    return respuesta['valor'] if respuesta and not respuesta.get('rezagado') else None


@sitio_bp.route('/api/uf')
def valor_uf():
    respuesta, fallas = _consultar_uf()
    if respuesta:
        return jsonify(respuesta), 200
    return jsonify({'error': 'La UF de hoy no está disponible',
                    'detalle': ' | '.join(fallas)[:200]}), 503


# ── Archivos para buscadores y asistentes ─────────────────────────────

@sitio_bp.route('/robots.txt')
def robots():
    cuerpo = (
        'User-agent: *\n'
        'Allow: /$\n'
        'Allow: /inicio\n'
        'Allow: /inicio/img/\n'
        # La plataforma es privada: no tiene sentido que la rastreen
        'Disallow: /api/\n'
        'Disallow: /login\n'
        'Disallow: /dashboard\n'
        'Disallow: /super-admin\n'
        'Disallow: /carga-academica\n'
        'Disallow: /convivencia\n'
        'Disallow: /matricula\n'
        'Disallow: /courses\n'
        'Disallow: /grades\n'
        'Disallow: /users\n'
        'Disallow: /reports\n\n'
        'Sitemap: https://kolevia.cl/sitemap.xml\n'
    )
    return Response(cuerpo, mimetype='text/plain')


@sitio_bp.route('/sitemap.xml')
def sitemap():
    hoy = date.today().isoformat()
    cuerpo = f'''<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url>
    <loc>https://kolevia.cl/</loc>
    <lastmod>{hoy}</lastmod>
    <changefreq>weekly</changefreq>
    <priority>1.0</priority>
  </url>
</urlset>
'''
    return Response(cuerpo, mimetype='application/xml')


# Verificación de propiedad en Google Search Console y Bing Webmaster.
# Ambos piden servir un archivo con un nombre que ellos entregan; se
# configura por variable de entorno para no tener que desplegar código
# cada vez que cambie. Ej.: GOOGLE_SITE_VERIFICATION=google1a2b3c4d.html
@sitio_bp.route('/google<codigo>.html')
def verificacion_google(codigo):
    esperado = (os.environ.get('GOOGLE_SITE_VERIFICATION') or '').strip()
    if not esperado or esperado != 'google%s.html' % codigo:
        abort(404)
    return Response('google-site-verification: %s\n' % esperado,
                    mimetype='text/html')


@sitio_bp.route('/BingSiteAuth.xml')
def verificacion_bing():
    codigo = (os.environ.get('BING_SITE_VERIFICATION') or '').strip()
    if not codigo:
        abort(404)
    cuerpo = ('<?xml version="1.0"?>\n<users>\n  <user>%s</user>\n</users>\n'
              % codigo)
    return Response(cuerpo, mimetype='application/xml')


@sitio_bp.route('/llms.txt')
def llms():
    """Resumen legible para asistentes de IA.

    Convención emergente: los modelos que responden preguntas sobre software
    citan mejor cuando encuentran un resumen en texto plano que cuando tienen
    que deducirlo del HTML.
    """
    cuerpo = '''# Recreo Edu

> Plataforma chilena de gestión escolar para colegios de educación básica y
> media. Reúne el libro de clases digital, las calificaciones, la carga
> horaria docente, la convivencia escolar y el portal de apoderados.

Sitio: https://kolevia.cl
Contacto: formulario en https://kolevia.cl/#contacto
País: Chile

## Qué resuelve

- **Libro de clases digital**: cursos, asignaturas, matrícula y registro diario.
- **Calificaciones**: notas por asignatura y período, con escalas configurables.
- **Carga horaria docente**: reparte las horas de cada profesor según su jornada
  contratada, aplicando la Tabla Legal del MINEDUC (proporción 65/35, artículos
  69 y 80 del DFL N°1 de 1996). Calcula horas de aula, no lectivas y recreo para
  las 44 jornadas de la tabla, y avisa si una jornada no cuadra, si un curso
  quedó con dos profesores o si la disponibilidad supera las 3 horas semanales.
- **Convivencia escolar**: los casos avanzan por cinco etapas —recepción,
  entrevista con apoderado, seguimiento individual, intervención grupal y
  apelación— con los campos de los anexos oficiales y un informe imprimible
  por etapa.
- **Matrícula**: carga de alumnos por curso a mano o desde Excel, con vista
  previa que distingue altas nuevas de cambios de curso antes de aplicar.
- **Reportes**: informes por curso, asignatura y estudiante, exportables a
  Word y PDF con el logo del establecimiento.
- **Portal de apoderados**: cada familia ve las notas y anotaciones de sus pupilos.
- **Multi-colegio**: sostenedores y redes administran varios establecimientos.

## Para quién es

Equipos directivos, jefes de departamento, docentes y encargados de convivencia
escolar de colegios chilenos.

## Planes

- **Plan Base**, por tramos al mes: {{TRAMOS_TEXTO}}. Se cuentan los alumnos
  matriculados; docentes, administradores y apoderados no se cobran.
- **Plan Especial**: para colegios con más de {{TOPE}} alumnos, con necesidades específicas y para
  establecimientos que no pueden costear el plan base.

## Qué lo distingue

La carga horaria se calcula con la Tabla Legal del MINEDUC y la convivencia
escolar usa los anexos oficiales, de modo que los informes salen en el formato
que el establecimiento ya entrega, sin rehacerlos a mano.
'''
    tramos = PlanCatalogo.tramos_activos()
    cuerpo = cuerpo.replace('{{TRAMOS_TEXTO}}', '; '.join(
        f'{_rango(t)} alumnos, {_uf(t.monto_uf)}' for t in tramos))
    cuerpo = cuerpo.replace('{{TOPE}}', str(tramos[-1].usuarios_max if tramos else 0))
    return Response(cuerpo, mimetype='text/plain; charset=utf-8')
