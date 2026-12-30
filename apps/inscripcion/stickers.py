"""
Pliego de stickers con QR (etapa 3 del QR, 30/12/2026). Modelo: NUMEROS_KIT_2027_*.pdf de Ale.

Pliego de 320 x 470 mm, todo adhesivo, con 3 juegos por pagina, con las medidas del modelo (31/12: margenes,
alto de cada pieza, tamaños y posiciones). Cada juego (155 mm) tiene dos filas:
- Bici (90 mm): banderita que se dobla en el caño del asiento. Lleva el numero en cada mitad y un QR en cada
  punta (se lee de los dos lados de la bici). Al medio, "BICI" y el logo.
- Canasto (240 x 65 mm, con un QR), 10 mm de blanco (corte) y casco (70 x 65 mm: "CASCO", numero y logo
  girados y un QR chico a la derecha).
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
FUENTE = 'Helvetica-Bold'                       # mismas medidas que Arial Bold
LOGO = os.path.join(os.path.dirname(__file__), '..', 'registro', 'static', 'registro', 'logo_triatloncba.png')

# Medidas del modelo de Ale (NUMEROS KIT 2027, medido el 30/12/2026). En puntos y desde ARRIBA de cada pieza.
MARGEN_SUP = 2.4 * mm                           # blanco arriba (abajo quedan otros 2,5 mm)
JUEGO = 155 * mm                                # alto de un juego: bici + canasto/casco
BICI_ALTO = 90 * mm                             # tira de bici, de punta a punta del pliego
FILA2_ALTO = 65 * mm                            # canasto y casco
CANASTO_ANCHO = 240 * mm
CASCO_X = 250 * mm                              # 10 mm de blanco entre canasto y casco (linea de corte)
DESCENSO = 0.212                                # Arial: baseline = abajo de la caja - 0,212 x tamaño
QR_LADO = 17 * mm
QR_CASCO = 12 * mm
CASCO_CORRER = 3 * mm                           # numero, CASCO y logo corridos a la izquierda para hacer lugar al QR
QR_CASCO_MARGEN = 6 * mm                        # del QR del casco al borde derecho (corte)
LOGO_BICI_SUBIR = 8 * mm                        # pedido de Ale (30/12): el logo de la bici, 8 mm mas arriba que en el modelo
ALTO_LETRA = 3.2 * mm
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


def _qr(c, texto, letra, x, y, lado=QR_LADO, borde=2 * mm):
    """QR negro sobre un cuadrado blanco, con la letra de la pieza abajo. (x, y) es la esquina inferior izquierda."""
    matriz = _matriz(texto)
    n = len(matriz)
    alto_letra = ALTO_LETRA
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


def _texto(c, texto, tam, cx, base_top, top):
    """Texto centrado en cx con la baseline a base_top puntos debajo de 'top' (borde superior de la pieza)."""
    c.setFont(FUENTE, tam)
    c.drawCentredString(cx, ALTO - top - base_top, texto)


def _logo_en(c, logo, prop, x0, ancho, top_logo):
    c.drawImage(logo, x0, ALTO - top_logo - ancho * prop, ancho, ancho * prop, mask='auto')


def _qr_centrado(c, texto, letra, cx, cy_top, lado, borde=2 * mm):
    """QR (con su letra) centrado en (cx, cy_top), cy_top medido desde arriba del pliego."""
    _qr(c, texto, letra, cx - lado / 2, ALTO - cy_top - (lado + ALTO_LETRA) / 2, lado, borde)


def _bici(c, top, n, juego, base, logo, prop):
    num = str(n)
    for cx in (220.6, 695.3):
        _texto(c, num, 130.3, cx, 122.7, top)
    _texto(c, 'BICI', 12, 458.5, 106.5, top)
    _logo_en(c, logo, prop, 389.6, 132, top + 185.7 - LOGO_BICI_SUBIR)
    centro = top + 122.7 - 0.36 * 130.3            # mitad del alto de los numeros
    _qr_centrado(c, url(base, n, juego, 'B'), 'B', 75.7 / 2, centro, QR_LADO)
    _qr_centrado(c, url(base, n, juego, 'B'), 'B', (840.2 + ANCHO) / 2, centro, QR_LADO)


def _canasto(c, top, n, juego, base, logo, prop):
    _texto(c, str(n), 119.6, 219.3, 105.3, top)
    _texto(c, 'CANASTO', 20, 430.4, 98.0, top)
    _logo_en(c, logo, prop, 525.1, 112.6, top + 75.8)
    _qr_centrado(c, url(base, n, juego, 'K'), 'K', 86.3 / 2, top + 105.3 - 0.36 * 119.6, QR_LADO)


def _casco(c, top, n, juego, base, logo, prop):
    """Numero, "CASCO" y logo girados: se leen de abajo hacia arriba."""
    cy = ALTO - top - 89.6                          # centro vertical de lo girado
    for texto, tam, x_base in (('CASCO', 12, 742.8), (str(n), 54.2, 805.5)):
        c.saveState()
        c.translate(x_base - CASCO_CORRER, cy)
        c.rotate(90)
        c.setFont(FUENTE, tam)
        c.drawCentredString(0, 0, texto)
        c.restoreState()
    largo = 54.7
    c.saveState()
    c.translate(851.65 - CASCO_CORRER + largo * prop / 2, cy)
    c.rotate(90)
    c.drawImage(logo, -largo / 2, 0, largo, largo * prop, mask='auto')
    c.restoreState()
    _qr_centrado(c, url(base, n, juego, 'C'), 'C', ANCHO - QR_CASCO_MARGEN - QR_CASCO / 2, top + 89.6, QR_CASCO, 1.5 * mm)


def pdf(desde, hasta, juego, fondo='#FFED00', letras='#000000', base='https://portal.triatloncordoba.org'):
    """Bytes del PDF con los juegos del desde al hasta (inclusive), 3 por pagina."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(ANCHO, ALTO))
    c.setTitle(f'Stickers {desde} a {hasta} ({juego})')
    logo, prop = _logo(letras)
    numeros = list(range(desde, hasta + 1))
    for i in range(0, len(numeros), JUEGOS_POR_PAGINA):
        for j, n in enumerate(numeros[i:i + JUEGOS_POR_PAGINA]):
            top = MARGEN_SUP + j * JUEGO
            fila2 = top + BICI_ALTO
            c.setFillColor(HexColor(fondo))             # fondos; lo demas queda blanco, como en el modelo
            c.rect(0, ALTO - fila2, ANCHO, BICI_ALTO, stroke=0, fill=1)
            c.rect(0, ALTO - fila2 - FILA2_ALTO, CANASTO_ANCHO, FILA2_ALTO, stroke=0, fill=1)
            c.rect(CASCO_X, ALTO - fila2 - FILA2_ALTO, ANCHO - CASCO_X, FILA2_ALTO, stroke=0, fill=1)
            c.setFillColor(HexColor(letras))
            _bici(c, top, n, juego, base, logo, prop)
            _canasto(c, fila2, n, juego, base, logo, prop)
            _casco(c, fila2, n, juego, base, logo, prop)
        c.showPage()
    c.save()
    return buf.getvalue()
