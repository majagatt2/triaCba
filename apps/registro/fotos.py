"""
Achica fotos ya guardadas: lado mas largo a 1600 px y JPEG calidad 80 (lo mismo que hace el
navegador con las fotos nuevas). Conserva el nombre, la carpeta y el formato del archivo, asi
la base de datos sigue apuntando al mismo lugar. Los PDF y los archivos que no son imagen no se tocan.
"""
import os
import tempfile
from io import BytesIO

from PIL import Image, ImageOps

EXTENSIONES = {'.jpg': 'JPEG', '.jpeg': 'JPEG', '.png': 'PNG', '.webp': 'WEBP'}
LADO_MAX = 1600
CALIDAD = 80
AHORRO_MINIMO = 0.10      # si no baja al menos 10 %, se deja como esta


def achicar_bytes(original, formato, lado=LADO_MAX, calidad=CALIDAD):
    """Devuelve los bytes de la foto achicada (o None si no conviene cambiarla)."""
    with Image.open(BytesIO(original)) as img:
        img = ImageOps.exif_transpose(img)   # las fotos del celular vienen giradas por EXIF; el EXIF se descarta
        if formato == 'JPEG' and img.mode not in ('RGB', 'L'):
            img = img.convert('RGB')
        if max(img.size) > lado:
            img.thumbnail((lado, lado), Image.LANCZOS)
        salida = BytesIO()
        if formato == 'JPEG':
            img.save(salida, 'JPEG', quality=calidad, optimize=True, progressive=True)
        elif formato == 'WEBP':
            img.save(salida, 'WEBP', quality=calidad)
        else:
            img.save(salida, 'PNG', optimize=True)
    nuevo = salida.getvalue()
    return nuevo if len(nuevo) <= len(original) * (1 - AHORRO_MINIMO) else None


def achicar_archivo(ruta, aplicar=False, **opciones):
    """(tamaño antes, tamaño despues). En modo prueba no escribe nada."""
    formato = EXTENSIONES.get(os.path.splitext(ruta)[1].lower())
    antes = os.path.getsize(ruta)
    if not formato:
        return antes, antes
    with open(ruta, 'rb') as f:
        original = f.read()
    nuevo = achicar_bytes(original, formato, **opciones)
    if nuevo is None:
        return antes, antes
    if aplicar:
        info = os.stat(ruta)
        fd, temporal = tempfile.mkstemp(dir=os.path.dirname(ruta), prefix='.achicando-')
        try:
            with os.fdopen(fd, 'wb') as f:
                f.write(nuevo)
            os.chmod(temporal, info.st_mode & 0o777)
            os.replace(temporal, ruta)                      # se cambia de una vez: nunca queda a medias
            os.utime(ruta, (info.st_atime, info.st_mtime))  # conserva la fecha original del archivo
        finally:
            if os.path.exists(temporal):
                os.remove(temporal)
    return antes, len(nuevo)
