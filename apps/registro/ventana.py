"""
Ventana emergente (23/12/2026, ver static/registro/js/ventana.js).

Los enlaces con data-ventana abren la misma pantalla de siempre en una ventana encima de la lista. Al guardar, la vista
redirige como siempre; si lo que sigue ya no es una pantalla de detalle, en vez de cargar la lista adentro de la ventana
se avisa "listo": la ventana se cierra y la lista de atras se actualiza donde estaba, con sus filtros.
Sin JavaScript, o con Ctrl + clic, todo funciona como paginas comunes.
"""
import json
from urllib.parse import urlsplit

from django.http import HttpResponse
from django.urls import Resolver404, resolve

# pantallas que siguen adentro de la ventana despues de guardar
DE_DETALLE = {'aprobaciones_ficha', 'aprobaciones_condicion', 'inscripcion_pago', 'persona_ficha', 'tesoreria_movimiento_editar', 'tesoreria_movimiento_nuevo',
              'tesoreria_buscar_pago', 'tesoreria_buscar_ingreso', 'account_login', 'login'}
DEL_ADMIN = ('_change', '_add', '_delete')

LISTO = """<!DOCTYPE html><html lang="es"><meta charset="utf-8"><title>Listo</title><p>Listo.</p>
<script>(function(){var V;try{V=window.frameElement&&parent.Ventana}catch(e){}
if(V)V.listo();else location.replace(%s)})()</script></html>"""


def _es_detalle(url):
    try:
        r = resolve(urlsplit(url).path)
    except Resolver404:
        return False
    return r.url_name in DE_DETALLE or ('admin' in r.app_names and (r.url_name or '').endswith(DEL_ADMIN))


class VentanaMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        r = self.get_response(request)
        if request.method != 'POST' or r.status_code not in (301, 302, 303) or '_ventana' not in request.POST or _es_detalle(r['Location']):
            return r
        # el aviso de guardado (messages) queda para la pagina de atras
        listo = HttpResponse(LISTO % json.dumps(r['Location']).replace('<', '\\u003c'))
        listo.cookies = r.cookies
        listo['Cache-Control'] = 'no-store'
        return listo
