import io
import tempfile
from pathlib import Path

from pypdf import PdfReader
from django.conf import settings
from django.test import override_settings
from django.urls import reverse

from apps.inscripcion import stickers
from apps.inscripcion.models import ImpresionStickers, Inscripcion
from apps.requisitos.tests import Base


@override_settings(PRIVADO_ROOT=tempfile.mkdtemp())
class StickersTests(Base):
    def datos(self, **kw):
        return {'desde': '1001', 'hasta': '1004', 'uso': 'Niños',
                'color_fondo': '#ffed00', 'color_letras': '#000000', **kw}

    def test_pdf(self):
        contenido = stickers.pdf(1001, 1004, 'K7')
        self.assertTrue(contenido.startswith(b'%PDF'))
        self.assertEqual(len(PdfReader(io.BytesIO(contenido)).pages), 2)        # 4 juegos: 2 paginas

    def test_solo_staff(self):
        url = reverse('acreditacion_stickers')
        self.client.force_login(self.persona('mesa', 'Vale'))
        self.assertNotEqual(self.client.get(url).status_code, 200)
        self.client.force_login(self.ale)
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_generar(self):
        self.client.force_login(self.ale)
        url = reverse('acreditacion_stickers')
        r = self.client.post(url, self.datos())
        imp = ImpresionStickers.objects.get()
        self.assertRedirects(r, f'{url}?nueva={imp.pk}')
        self.assertEqual((len(imp.juego), imp.creada_por), (2, self.ale))
        ruta = Path(settings.PRIVADO_ROOT) / 'stickers' / f'stickers_{imp.desde}-{imp.hasta}_{imp.juego}.pdf'
        self.assertTrue(ruta.exists())
        r = self.client.get(reverse('acreditacion_stickers_pdf', args=[imp.pk]))
        self.assertEqual(r['Content-Type'], 'application/pdf')
        self.assertIn('attachment', r['Content-Disposition'])
        self.assertIn(f'{imp.juego}', r['Content-Disposition'])
        self.assertTrue(b''.join(r.streaming_content).startswith(b'%PDF'))
        r.close()
        otra = ImpresionStickers.objects.create(desde=1, hasta=2)
        self.assertNotEqual(otra.juego, imp.juego)

    def test_errores(self):
        self.client.force_login(self.ale)
        url = reverse('acreditacion_stickers')
        self.assertContains(self.client.post(url, self.datos(hasta='900')), 'mayor o igual')
        self.assertContains(self.client.post(url, self.datos(hasta='2000')), 'por tanda')
        self.assertContains(self.client.post(url, self.datos(color_letras='#FFED00')), 'igual al fondo')
        self.assertFalse(ImpresionStickers.objects.exists())

    def test_impresa_y_eliminar(self):
        self.client.force_login(self.ale)
        self.client.post(reverse('acreditacion_stickers'), self.datos())
        imp = ImpresionStickers.objects.get()
        url = reverse('acreditacion_stickers_impresa', args=[imp.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.post(url)
        imp.refresh_from_db()
        self.assertEqual(imp.impresa_por, self.ale)
        r = self.client.post(reverse('acreditacion_stickers_eliminar', args=[imp.pk]), follow=True)
        self.assertContains(r, 'marcada como impresa')
        self.assertTrue(ImpresionStickers.objects.exists())
        self.client.post(url)
        imp.refresh_from_db()
        self.assertIsNone(imp.impresa_en)
        i = self.inscribir()
        Inscripcion.objects.filter(pk=i.pk).update(numero=1001, juego_stickers=imp.juego)
        r = self.client.post(reverse('acreditacion_stickers_eliminar', args=[imp.pk]), follow=True)
        self.assertContains(r, 'No se puede eliminar')
        self.assertTrue(ImpresionStickers.objects.exists())
        Inscripcion.objects.filter(pk=i.pk).update(juego_stickers='')
        ruta = Path(settings.PRIVADO_ROOT) / 'stickers' / f'stickers_{imp.desde}-{imp.hasta}_{imp.juego}.pdf'
        self.assertTrue(ruta.exists())
        r = self.client.post(reverse('acreditacion_stickers_eliminar', args=[imp.pk]), follow=True)
        self.assertContains(r, 'eliminada')
        self.assertFalse(ImpresionStickers.objects.exists())
        self.assertFalse(ruta.exists())
