"""Lee el importe y la fecha de un comprobante de pago (transferencia, Mercado Pago, deposito).

- PDF con texto: pypdf. PDF escaneado o foto: Tesseract (instalado en PythonAnywhere; si no esta, no se lee nada).
- Nunca falla: si no puede leer, devuelve {'monto': None, 'fecha': None} y el atleta carga los datos a mano.
- El importe leido se guarda en AsociadoPagos.monto_leido y la ficha de Aprobaciones avisa si no coincide con el declarado.
"""
import io
import logging
import re
import shutil
import subprocess
import tempfile
from datetime import date
from pathlib import Path

log = logging.getLogger(__name__)

MESES = {'ene': 1, 'feb': 2, 'mar': 3, 'abr': 4, 'may': 5, 'jun': 6, 'jul': 7, 'ago': 8, 'sep': 9, 'set': 9,
         'oct': 10, 'nov': 11, 'dic': 12}
CLAVES = re.compile(r'importe|monto|total|transferiste|pagaste|enviaste|abonado|abonaste|depositado|valor', re.I)
# $ 103.125,00 | $103.125 | 103.125,50 | 103125.00 | $ 103125
IMPORTE = re.compile(r'(\$\s*)?(\d{1,3}(?:[.\s]\d{3})+(?:,\d{1,2})?|\d+(?:[.,]\d{1,2})?)(?!\d)')
FECHA_NUM = re.compile(r'\b(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})\b')
FECHA_TXT = re.compile(r'\b(\d{1,2})\s*(?:de\s+)?([a-záéíóú]{3,10})\.?\s*(?:de\s+|del\s+)?(\d{4})\b', re.I)
SEGUNDOS = 40
MINIMO = 1000          # menos es un error de lectura: en la inscripcion 3217 leyo $175 por $175.000


def _entero(texto):
    """'103.125,00' -> 103125; '103125.00' -> 103125; None si no es un importe razonable (menos de $1.000 o mas de 99 millones)."""
    t = texto.replace(' ', '')
    if re.search(r',\d{1,2}$', t):
        t = t.rsplit(',', 1)[0]
    elif re.search(r'\.\d{1,2}$', t) and not re.search(r'\.\d{3}', t):
        t = t.rsplit('.', 1)[0]
    t = t.replace('.', '').replace(',', '')
    if not t.isdigit():
        return None
    n = int(t)
    return n if MINIMO <= n <= 99_999_999 else None


def buscar_monto(texto):
    """El importe del comprobante: primero el de una linea con 'importe', 'monto', 'total', etc.; si no, el mayor con $."""
    con_clave, con_signo = [], []
    lineas = texto.splitlines()
    for i, linea in enumerate(lineas):
        clave = CLAVES.search(linea)
        siguiente = lineas[i + 1] if i + 1 < len(lineas) else ''
        for zona, es_siguiente in ((linea, False), (siguiente, True)):
            for m in IMPORTE.finditer(zona):
                if FECHA_NUM.search(zona[max(0, m.start() - 6):m.end() + 6]) and not m.group(1):
                    continue                                    # parte de una fecha
                n = _entero(m.group(2))
                if n is None:
                    continue
                if clave and (not es_siguiente or not IMPORTE.search(linea[clave.end():])):
                    con_clave.append((bool(m.group(1)), n))
                if m.group(1) and not es_siguiente:
                    con_signo.append(n)
    if con_clave:
        con_signo_y_clave = [n for signo, n in con_clave if signo]
        return (con_signo_y_clave or [n for _, n in con_clave])[0]
    return max(con_signo) if con_signo else None


def buscar_fecha(texto, hoy=None):
    """La primera fecha razonable (no futura, de los ultimos 2 años)."""
    hoy = hoy or date.today()
    candidatas = []
    for m in FECHA_NUM.finditer(texto):
        d, mes, a = int(m.group(1)), int(m.group(2)), int(m.group(3))
        candidatas.append((m.start(), d, mes, a + 2000 if a < 100 else a))
    for m in FECHA_TXT.finditer(texto):
        mes = MESES.get(m.group(2).lower()[:3].replace('é', 'e'))
        if mes:
            candidatas.append((m.start(), int(m.group(1)), mes, int(m.group(3))))
    for _, d, mes, a in sorted(candidatas):
        try:
            f = date(a, mes, d)
        except ValueError:
            continue
        if hoy.replace(year=hoy.year - 2) <= f <= hoy:
            return f
    return None


def _correr(args):
    return subprocess.run(args, capture_output=True, timeout=SEGUNDOS, check=False)


def _ocr(ruta):
    if not shutil.which('tesseract'):
        return ''
    r = _correr(['tesseract', str(ruta), 'stdout', '--psm', '6'])
    return r.stdout.decode('utf-8', 'ignore')


def _texto_pdf(datos, carpeta):
    try:
        from pypdf import PdfReader
        texto = '\n'.join((p.extract_text() or '') for p in PdfReader(io.BytesIO(datos)).pages[:2])
    except Exception:                                      # PDF dañado o cifrado: se intenta como imagen
        texto = ''
    if len(texto.strip()) > 20 or not shutil.which('pdftoppm'):
        return texto
    pdf = Path(carpeta) / 'c.pdf'
    pdf.write_bytes(datos)
    _correr(['pdftoppm', '-r', '200', '-png', '-l', '1', str(pdf), str(Path(carpeta) / 'p')])
    return '\n'.join(_ocr(p) for p in sorted(Path(carpeta).glob('p*.png')))


def _imagen_preparada(datos, carpeta):
    """Escala de grises y, si es chica, al doble: Tesseract lee mucho mejor las capturas del celular."""
    from PIL import Image, ImageOps
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(datos))).convert('L')
    if img.width < 1400:
        img = img.resize((img.width * 2, img.height * 2))
    ruta = Path(carpeta) / 'c.png'
    img.save(ruta)
    return ruta


def texto_de(archivo):
    archivo.seek(0)
    datos = archivo.read()
    archivo.seek(0)
    nombre = (getattr(archivo, 'name', '') or '').lower()
    with tempfile.TemporaryDirectory() as carpeta:
        if datos[:4] == b'%PDF' or nombre.endswith('.pdf'):
            return _texto_pdf(datos, carpeta)
        return _ocr(_imagen_preparada(datos, carpeta))


def leer(archivo):
    """{'monto': int|None, 'fecha': date|None} del comprobante subido."""
    try:
        texto = texto_de(archivo)
    except Exception as e:                                # foto dañada, formato raro, Tesseract colgado
        log.warning('No se pudo leer el comprobante: %s', e)
        return {'monto': None, 'fecha': None}
    return {'monto': buscar_monto(texto), 'fecha': buscar_fecha(texto)}
