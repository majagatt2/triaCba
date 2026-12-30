"""
Pliego de stickers con QR (etapa 3 del QR, 30/12/2026). Modelo: NUMEROS_KIT_2027_*.pdf de Ale.

Pliego de 320 x 470 mm, todo adhesivo, con 3 juegos por pagina. Cada juego ocupa dos filas:
- Bici: banderita que se dobla en el caño del asiento y se pega por detras. Lleva el numero en cada
  mitad y un QR en cada punta (se lee de los dos lados de la bici). Al medio, "BICI" y el logo.
- Canasto (con un QR) y, despues de una franja blanca, casco (numero girado y un QR chico).
Cada QR es /n/<numero>-<juego>-<pieza>/ con la pieza B (bici), K (canasto) o C (casco), y lleva la letra
en chiquito abajo. El QR va siempre negro sobre blanco, sea cual sea el color del pliego.

No depende de Django: pdf(...) devuelve los bytes. La impresion se guarda en ImpresionStickers.
"""
import io
import os
from functools import lru_cache

from PIL import Image
from reportlab.graphics.barcode.qrencoder import QRCode, QRErrorCorrectLevel
from reportlab.lib.colors import HexColor, black, white
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

ANCHO, ALTO = 320 * mm, 470 * mm
JUEGOS_POR_PAGINA = 3
MAXIMO = 300                                    # numeros por impresion (tarda unos segundos)
FILA = ALTO / (2 * JUEGOS_POR_PAGINA)          # 78,3 mm
FUENTE = 'Helvetica-Bold'                       # mismas medidas que Arial Bold
CASCO_X = 258 * mm                              # donde empieza el casco (antes, la franja blanca)
FRANJA = 4 * mm
QR_LADO = 17 * mm
LOGO = os.path.join(os.path.dirname(__file__), '..', 'registro', 'static', 'registro', 'logo_triatloncba.png')

COLORES = {'Amarillo': '#FFED00', 'Rojo': '#E30613', 'Blanco': '#FFFFFF', 'Azul': '#1D4F9E', 'Negro': '#000000'}


def url(base, numero, juego, pieza):
    return f"{base.rstrip('/')}/n/{numero}-{juego}-{pieza}/"


def _logo(color):
    """El logo pintado del color de las letras (se usa la transparencia del PNG)."""
    original = Image.open(LOGO).convert('RGBA')
    liso = Image.new('RGBA', original.size, _rgb(color) + (255,))
    liso.putalpha(original.getchannel('A'))
    return ImageReader(liso), original.size[1] / original.size[0]


def _rgb(color):
    c = HexColor(color)
    return tuple(round(v * 255) for v in (c.red, c.green, c.blue))


@lru_cache(maxsize=8)
def _matriz(texto):
    q = QRCode(None, QRErrorCorrectLevel.M)
    q.addData(texto)
    q.make()
    n = q.getModuleCount()
    return [[bool(q.isDark(f, col)) for col in range(n)] for f in range(n)]


def _qr(c, texto, letra, x, y, lado=QR_LADO):
    """QR negro sobre un cuadrado blanco, con la letra de la pieza abajo. (x, y) es la esquina inferior izquierda."""
    matriz = _matriz(texto)
    n = len(matriz)
    borde, alto_letra = 2 * mm, 3.2 * mm
    c.saveState()
    c.setFillColor(white)
    c.rect(x, y, lado, lado + alto_letra, stroke=0, fill=1)
    m = (lado - 2 * borde) / n
    c.setFillColor(black)
    p = c.beginPath()
    for f in range(n):
        for col in range(n):
            if matriz[f][col]:
                p.rect(x + borde + col * m, y + alto_letra + lado - borde - (f + 1) * m, m, m)
    c.drawPath(p, stroke=0, fill=1)
    c.setFont(FUENTE, 7)
    c.drawCentredString(x + lado / 2, y + 1 * mm, letra)
    c.restoreState()


def _numero(c, texto, cx, cy, ancho_max, alto_max):
    """Numero lo mas grande posible dentro de ancho_max x alto_max, centrado en (cx, cy)."""
    tam = min(alto_max / 0.72, ancho_max / (c.stringWidth(texto, FUENTE, 1)))
    c.setFont(FUENTE, tam)
    c.drawCentredString(cx, cy - tam * 0.36, texto)


def _bici(c, y, n, juego, base, logo, prop):
    medio = ANCHO / 2
    c.setFont(FUENTE, 9)
    c.drawCentredString(medio, y + FILA * 0.68, 'BICI')
    ancho_logo = 34 * mm
    c.drawImage(logo, medio - ancho_logo / 2, y + FILA * 0.3, ancho_logo, ancho_logo * prop, mask='auto')
    qy = y + (FILA - QR_LADO - 3.2 * mm) / 2
    for qx, cx in ((6 * mm, 80 * mm), (ANCHO - 6 * mm - QR_LADO, ANCHO - 80 * mm)):
        _qr(c, url(base, n, juego, 'B'), 'B', qx, qy)
        _numero(c, str(n), cx, y + FILA / 2, 100 * mm, 36 * mm)


def _canasto_casco(c, y, n, juego, base, logo, prop):
    qy = y + (FILA - QR_LADO - 3.2 * mm) / 2
    _qr(c, url(base, n, juego, 'K'), 'K', 6 * mm, qy)
    _numero(c, str(n), 85 * mm, y + FILA / 2, 100 * mm, 36 * mm)
    c.setFont(FUENTE, 11)
    c.drawCentredString(162 * mm, y + FILA / 2 - 4, 'CANASTO')
    ancho_logo = 50 * mm
    c.drawImage(logo, 203 * mm, y + FILA / 2 - ancho_logo * prop / 2, ancho_logo, ancho_logo * prop, mask='auto')
    # franja blanca y casco
    c.saveState()
    c.setFillColor(white)
    c.rect(CASCO_X, y, FRANJA, FILA, stroke=0, fill=1)
    c.restoreState()
    lado = 14 * mm
    _qr(c, url(base, n, juego, 'C'), 'C', CASCO_X + FRANJA + 3 * mm, y + 3 * mm, lado)
    c.saveState()                                   # numero, "CASCO" y logo girados (se leen de abajo hacia arriba)
    c.translate(ANCHO - 4 * mm, y)
    c.rotate(90)
    _numero(c, str(n), FILA / 2, 17 * mm, FILA - 6 * mm, 30 * mm)
    c.setFont(FUENTE, 7)
    c.drawString(lado + 6 * mm, 40 * mm, 'CASCO')
    chico = 22 * mm
    c.drawImage(logo, FILA - chico - 3 * mm, 37 * mm, chico, chico * prop, mask='auto')
    c.restoreState()


def pdf(desde, hasta, juego, fondo='#FFED00', letras='#000000', base='https://portal.triatloncordoba.org'):
    """Bytes del PDF con los juegos del desde al hasta (inclusive), 3 por pagina."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(ANCHO, ALTO))
    c.setTitle(f'Stickers {desde} a {hasta} ({juego})')
    logo, prop = _logo(letras)
    numeros = list(range(desde, hasta + 1))
    for i in range(0, len(numeros), JUEGOS_POR_PAGINA):
        c.setFillColor(HexColor(fondo))
        c.rect(0, 0, ANCHO, ALTO, stroke=0, fill=1)
        for j, n in enumerate(numeros[i:i + JUEGOS_POR_PAGINA]):
            y = ALTO - (2 * j + 1) * FILA
            c.setFillColor(HexColor(letras))
            _bici(c, y, n, juego, base, logo, prop)
            c.setFillColor(HexColor(letras))
            _canasto_casco(c, y - FILA, n, juego, base, logo, prop)
        c.showPage()
    c.save()
    return buf.getvalue()
