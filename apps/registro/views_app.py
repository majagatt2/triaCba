"""
App instalable (PWA): el portal se instala como una app en el celular o la compu.

- /manifest.webmanifest : nombre, iconos y colores de la app.
- /sw.js                : service worker. Guarda en el telefono los archivos estaticos (estilos,
                          logos) para que cargue mas rapido, y muestra /offline/ si no hay conexion.
                          Las paginas del portal NO se guardan: siempre se piden al servidor
                          (son datos personales y cambian todo el tiempo).
- /offline/             : la pantalla "Sin conexion".
- /app/                 : pagina publica para instalar la app (boton en Android/PC, pasos en iPhone).
"""
import json

from django.http import HttpResponse
from django.shortcuts import render
from django.templatetags.static import static
from django.views.decorators.cache import cache_control

from apps.registro.templatetags.estaticos import version_estaticos

AZUL, BLANCO = '#104F78', '#FFFFFF'


# Cambiarla cada vez que se cambie el icono: los celulares ven otra direccion y bajan el nuevo.
ICONOS_V = '2'


def icono(nombre):
    return static('registro/app/' + nombre) + '?v=' + ICONOS_V


@cache_control(max_age=3600, public=True)
def manifest(request):
    datos = {
        'id': '/',
        'name': 'Triatlón Córdoba',
        'short_name': 'TriaCba',
        'description': 'Portal de la Asociación Cordobesa de Triatlón y Duatlón: inscripciones, carnet y pagos.',
        'lang': 'es-AR',
        'start_url': '/registro/index?origen=app',
        'scope': '/',
        'display': 'standalone',
        'orientation': 'portrait',
        'background_color': BLANCO,
        'theme_color': AZUL,
        'icons': [
            {'src': icono('icon-192.png'), 'sizes': '192x192', 'type': 'image/png', 'purpose': 'any'},
            {'src': icono('icon-512.png'), 'sizes': '512x512', 'type': 'image/png', 'purpose': 'any'},
            {'src': icono('icon-maskable-192.png'), 'sizes': '192x192', 'type': 'image/png',
             'purpose': 'maskable'},
            {'src': icono('icon-maskable-512.png'), 'sizes': '512x512', 'type': 'image/png',
             'purpose': 'maskable'},
        ],
    }
    return HttpResponse(json.dumps(datos, ensure_ascii=False), content_type='application/manifest+json; charset=utf-8')


SW = """// Service worker del portal TriaCba (version %(version)s)
const CACHE = 'triacba-%(version)s';
const PRECARGA = ['/offline/', '%(icono)s'];

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(PRECARGA)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys()
    .then((ks) => Promise.all(ks.filter((k) => k.startsWith('triacba-') && k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener('fetch', (e) => {
  const req = e.request;
  if (req.method !== 'GET') return;                       // formularios, pagos: siempre directo al servidor
  const url = new URL(req.url);
  if (url.origin !== location.origin) return;

  if (req.mode === 'navigate') {                          // paginas: siempre del servidor; sin red, "Sin conexion"
    e.respondWith(fetch(req).catch(() => caches.match('/offline/')));
    return;
  }
  if (url.pathname.startsWith('%(static)s')) {           // estilos, scripts, logos: del telefono y se actualizan atras
    e.respondWith(caches.open(CACHE).then((c) => c.match(req).then((guardado) => {
      const red = fetch(req).then((r) => { if (r.ok) c.put(req, r.clone()); return r; }).catch(() => guardado);
      return guardado || red;
    })));
  }
});
"""


def service_worker(request):
    from django.conf import settings
    js = SW % {'version': version_estaticos(), 'icono': icono('icon-192.png'),
               'static': '/' + settings.STATIC_URL.lstrip('/')}
    r = HttpResponse(js, content_type='application/javascript; charset=utf-8')
    r['Cache-Control'] = 'no-cache'
    r['Service-Worker-Allowed'] = '/'
    return r


def offline(request):
    return render(request, 'registro/app_offline.html')


def instalar(request):
    return render(request, 'registro/app_instalar.html')
