import json

from django.test import TestCase, override_settings
from django.urls import reverse


@override_settings(SECURE_SSL_REDIRECT=False, STATICFILES_STORAGE='django.contrib.staticfiles.storage.StaticFilesStorage')
class AppInstalableTests(TestCase):
    def test_manifest(self):
        r = self.client.get('/manifest.webmanifest')
        self.assertEqual(r['Content-Type'].split(';')[0], 'application/manifest+json')
        m = json.loads(r.content)
        self.assertEqual((m['short_name'], m['display'], m['scope']), ('TriaCba', 'standalone', '/'))
        self.assertEqual({i['purpose'] for i in m['icons']}, {'any', 'maskable'})
        self.assertTrue(any(i['sizes'] == '512x512' for i in m['icons']))

    def test_service_worker(self):
        r = self.client.get('/sw.js')
        self.assertEqual(r['Service-Worker-Allowed'], '/')
        self.assertEqual(r['Cache-Control'], 'no-cache')
        js = r.content.decode()
        self.assertIn("req.method !== 'GET'", js)       # nunca intercepta formularios
        self.assertIn("caches.match('/offline/')", js)

    def test_paginas_publicas(self):
        self.assertContains(self.client.get('/offline/'), 'Sin conexión')
        r = self.client.get('/app/')
        self.assertContains(r, 'Instalá la app')
        self.assertContains(r, 'Agregar a inicio')
        self.assertContains(self.client.get(reverse('login')), 'rel="manifest"')


class RutasSueltasTests(TestCase):
    """La raiz, robots.txt y los iconos que piden los navegadores ya no dan 404."""

    def test_raiz_va_al_inicio(self):
        r = self.client.get('/', secure=True)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r['Location'], '/registro/index')

    def test_robots(self):
        r = self.client.get('/robots.txt', secure=True)
        self.assertEqual(r.status_code, 200)
        self.assertIn('Disallow: /', r.content.decode())
        self.assertIn('Allow: /resultados/', r.content.decode())

    def test_iconos(self):
        for url in ('/favicon.ico', '/apple-touch-icon.png', '/apple-touch-icon-precomposed.png'):
            r = self.client.get(url, secure=True)
            self.assertEqual(r.status_code, 302, url)
            self.assertIn('/static/registro/', r['Location'])
