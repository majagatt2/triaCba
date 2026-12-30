"""Lectura del importe y la fecha de un comprobante de pago (29/12/2026). Datos ficticios."""
import io
from datetime import date
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase

from apps.socio import lector_comprobante as lector

HOY = date(2026, 12, 29)


class LectorTests(SimpleTestCase):
    def test_importes_de_distintos_comprobantes(self):
        casos = {
            'Comprobante de transferencia\nLunes, 1 de diciembre de 2026 a las 10:32 hs\n$ 103.125\nCUIT 20-11111111-2': 103125,
            'Banco X\nFecha: 05/12/2026\nImporte transferido\n$ 116.875,00\nCBU 0000003100012345678901': 116875,
            'Total: $185.625,50\nComision $ 0,00': 185625,
            'Monto 68750.00\nOperacion 123456789': 68750,
            'Enviaste\n$ 50.000\nA Juan Perez\nSaldo disponible $ 1.250.000': 50000,
            'Sin importes, solo el numero de operacion 93847562934': None,
            'Importe\n$ 175\nOperacion 12345678': None,                     # menos de $1.000: mal leido
            'Pagaste $ 175\nTotal $ 175.000': 175000,
        }
        for texto, monto in casos.items():
            self.assertEqual(lector.buscar_monto(texto), monto, texto)

    def test_fechas(self):
        self.assertEqual(lector.buscar_fecha('Lunes, 1 de diciembre de 2026 a las 10:32', HOY), date(2026, 12, 1))
        self.assertEqual(lector.buscar_fecha('Fecha: 05/12/26 Hora 10:32', HOY), date(2026, 12, 5))
        self.assertEqual(lector.buscar_fecha('15 dic 2026', HOY), date(2026, 12, 15))
        self.assertIsNone(lector.buscar_fecha('Vence 10/01/2027', HOY))          # futura
        self.assertIsNone(lector.buscar_fecha('Codigo 31/02/2026', HOY))         # no existe

    def test_pdf_con_texto(self):
        from reportlab.pdfgen import canvas
        datos = io.BytesIO()
        c = canvas.Canvas(datos)
        for i, linea in enumerate(['Comprobante de pago', 'Fecha 02/12/2026', 'Importe $ 68.750,00']):
            c.drawString(72, 750 - 20 * i, linea)
        c.save()
        leido = lector.leer(SimpleUploadedFile('c.pdf', datos.getvalue(), content_type='application/pdf'))
        self.assertEqual(leido['monto'], 68750)
        self.assertEqual(leido['fecha'], date(2026, 12, 2))

    def test_foto_por_ocr_y_archivo_roto(self):
        from PIL import Image
        img = io.BytesIO()
        Image.new('RGB', (40, 20), 'white').save(img, 'PNG')
        with mock.patch.object(lector, '_ocr', return_value='Transferiste\n$ 116.875\n03/12/2026'):
            self.assertEqual(lector.leer(SimpleUploadedFile('c.png', img.getvalue()))['monto'], 116875)
        with self.assertLogs('apps.socio.lector_comprobante', 'WARNING'):
            self.assertEqual(lector.leer(SimpleUploadedFile('c.jpg', b'no es una imagen')), {'monto': None, 'fecha': None})
