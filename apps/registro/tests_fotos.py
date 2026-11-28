import os
import tempfile
from io import BytesIO, StringIO

from django.core.management import call_command
from django.test import SimpleTestCase, override_settings
from PIL import Image

MEDIA = tempfile.mkdtemp(prefix='media_fotos_')


def foto_grande(ruta, orientacion=None, formato='JPEG', size=(4000, 3000)):
    import random
    img = Image.effect_noise(size, 60).convert('RGB')   # ruido: comprime mal, como una foto real
    exif = Image.Exif()
    if orientacion:
        exif[0x0112] = orientacion
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    img.save(ruta, formato, quality=95, **({'exif': exif} if formato == 'JPEG' else {}))
    return os.path.getsize(ruta)


@override_settings(MEDIA_ROOT=MEDIA)
class AchicarFotosTests(SimpleTestCase):
    def setUp(self):
        self.dir = os.path.join(MEDIA, 'media', 'fotoDni')
        self.jpg = os.path.join(self.dir, 'dni.JPG')
        self.png = os.path.join(self.dir, 'dni.png')
        self.pdf = os.path.join(self.dir, 'dni.pdf')
        foto_grande(self.jpg, orientacion=6)      # girada 90 grados por EXIF, como las del celular
        foto_grande(self.png, formato='PNG', size=(2400, 1800))
        with open(self.pdf, 'wb') as f:
            f.write(b'%PDF-1.4' + b'x' * 600000)

    def correr(self, *args):
        salida = StringIO()
        call_command('achicar_fotos', *args, stdout=salida, stderr=StringIO())
        return salida.getvalue()

    def test_prueba_no_cambia_nada(self):
        antes = {p: os.path.getsize(p) for p in (self.jpg, self.png, self.pdf)}
        texto = self.correr('fotoDni')
        self.assertIn('PRUEBA', texto)
        self.assertEqual(antes, {p: os.path.getsize(p) for p in antes})

    def test_aplicar_achica_y_endereza(self):
        antes = os.path.getsize(self.jpg)
        mtime = os.path.getmtime(self.jpg)
        self.correr('fotoDni', '--aplicar')
        self.assertLess(os.path.getsize(self.jpg), antes / 3)
        with Image.open(self.jpg) as img:
            self.assertEqual(img.format, 'JPEG')
            self.assertEqual(img.size, (1200, 1600))   # 4000x3000 girada -> vertical, lado mayor 1600
            self.assertNotIn(0x0112, img.getexif())
        with Image.open(self.png) as img:
            self.assertEqual((img.format, max(img.size)), ('PNG', 1600))
        self.assertEqual(os.path.getsize(self.pdf), 600008)          # los PDF no se tocan
        self.assertEqual(os.path.getmtime(self.jpg), mtime)
        self.assertFalse([f for f in os.listdir(self.dir) if f.startswith('.achicando-')])
        # una segunda pasada ya no cambia nada
        chico = os.path.getsize(self.jpg)
        self.correr('fotoDni', '--aplicar')
        self.assertEqual(os.path.getsize(self.jpg), chico)

    def test_foto_danada_no_frena(self):
        with open(os.path.join(self.dir, 'rota.jpg'), 'wb') as f:
            f.write(b'no es una foto' * 50000)
        self.assertIn('TOTAL', self.correr('fotoDni', '--aplicar'))
