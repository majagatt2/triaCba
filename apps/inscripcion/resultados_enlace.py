"""
Traer resultados desde un enlace publicado: la página de Time Control online, una planilla de Google Sheets,
un Excel en Google Drive o un enlace acortado (acortar.link, surl.li, onx.la...) que lleve a alguno de ellos.
Lo descarga el servidor y devuelve (proveedor, contenido) para resultados.preparar().
"""
import re
from urllib.parse import urlparse

import requests

AGENTE = {'User-Agent': 'Mozilla/5.0 (portal.triatloncordoba.org; resultados)'}
MAX_BYTES = 15 * 1024 * 1024
DESTINOS = re.compile(r'https://(?:www\.)?(?:timecontrolonline\.com\.ar/eventos/[0-9a-f]+'
                      r'|docs\.google\.com/spreadsheets/d/[\w-]+|drive\.google\.com/file/d/[\w-]+)[^\s"\'<>]*')


class EnlaceInvalido(ValueError):
    pass


def _get(url, intentos=3):
    import time
    for n in range(intentos):
        r = requests.get(url, headers=AGENTE, timeout=40, allow_redirects=True)
        if r.status_code in (403, 429, 500, 502, 503) and n < intentos - 1:
            time.sleep(4 * (n + 1))             # los acortadores cortan si se piden muchos seguidos
            continue
        break
    r.raise_for_status()
    if len(r.content) > MAX_BYTES:
        raise EnlaceInvalido('El archivo es demasiado grande.')
    return r


def _es_excel(contenido):
    return contenido[:2] == b'PK' or contenido[:4] == b'\xd0\xcf\x11\xe0'


def _planilla_google(id_archivo):
    """Primero como planilla de Google; si es un Excel subido a Drive, el archivo original."""
    for url in (f'https://docs.google.com/spreadsheets/d/{id_archivo}/export?format=xlsx',
                f'https://drive.google.com/uc?export=download&id={id_archivo}'):
        try:
            r = _get(url)
        except requests.RequestException:
            continue
        if _es_excel(r.content):
            return 'planilla', r.content
    raise EnlaceInvalido('No se pudo descargar la planilla. ¿Está compartida como "cualquier persona con el enlace"?')


def descargar(url, _saltos=0):
    url = (url or '').strip()
    if not url.startswith(('http://', 'https://')):
        raise EnlaceInvalido('Pegá el enlace completo (empieza con https://).')
    m = re.search(r'docs\.google\.com/spreadsheets/(?:u/\d+/)?d/([\w-]+)', url) or \
        re.search(r'drive\.google\.com/(?:file/d/|open\?id=)([\w-]+)', url)
    if m:
        return _planilla_google(m.group(1))
    m = re.search(r'timecontrolonline\.com\.ar/eventos/([0-9a-f]+)', url)
    if m:
        r = _get(f'https://www.timecontrolonline.com.ar/eventos/{m.group(1)}/resultados')
        return 'timecontrol_online', r.text
    # otro enlace (acortado): se sigue y se mira a dónde lleva
    if _saltos > 2:
        raise EnlaceInvalido('El enlace da demasiadas vueltas.')
    try:
        r = _get(url)
    except requests.RequestException as e:
        codigo = getattr(getattr(e, 'response', None), 'status_code', '')
        raise EnlaceInvalido(f'No se pudo abrir el enlace ({e.__class__.__name__} {codigo}).')
    if r.url != url and urlparse(r.url).netloc != urlparse(url).netloc:
        return descargar(r.url, _saltos + 1)
    if _es_excel(r.content):
        return 'planilla', r.content
    destino = DESTINOS.search(r.text or '')
    if destino:
        return descargar(destino.group(0).replace('&amp;', '&'), _saltos + 1)
    raise EnlaceInvalido('No reconozco ese enlace: tiene que ser de Time Control online, Google Sheets o Drive.')
