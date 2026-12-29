"""
Envio de los mails del sistema (confirmaciones de inscripcion, socios, pagos, recuperar contraseña).

- El HTML sale de una plantilla que extiende email/base_email.html (liviana, estilos en linea).
- Se agrega una version en texto plano: los mails "solo HTML" tienen mas chances de ir a spam.
- Si Gmail falla (limite diario, red, etc.) se registra en el log y NO se corta lo que estaba haciendo
  el atleta: la inscripcion o el pago ya quedaron guardados. Antes eso terminaba en un error 500.
- Cada email a una persona queda anotado (avisos.EmailEnviado) y se ve en su ficha. Los avisos a la Asociacion, solo si fallan.
"""
import logging
import re
from email.mime.image import MIMEImage

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.utils.html import strip_tags

log = logging.getLogger(__name__)

EMAIL_ASOCIACION = 'triatloncba@gmail.com'


def texto_plano(html):
    """Version de texto del HTML (sin estilos ni etiquetas, con saltos de linea razonables)."""
    html = re.sub(r'(?is)<(head|style|script)\b.*?</\1>', '', html or '')
    html = re.sub(r'(?i)<br\s*/?>|</(p|tr|h1|h2|h3|div|li)>', '\n', html)
    html = re.sub(r'(?i)</td>', '  ', html)
    texto = strip_tags(html)
    texto = '\n'.join(' '.join(l.split()) for l in texto.splitlines())
    return re.sub(r'\n{3,}', '\n\n', texto).strip()


# plantillas cuyo texto se guarda. Las demas pueden llevar una clave (bienvenida, recuperar contraseña): solo el asunto
CON_TEXTO = {'email/requisito_rechazado.html', 'email/emmac_rechazado.html', 'email/qr_acreditacion.html', 'email/recordatorio_renovacion.html',
             'email/cambio_condicion.html'}


def _anotar(asunto, plantilla, contexto, destinatarios, persona, texto='', error=''):
    """Deja el email en el registro. Nunca corta el envio."""
    if plantilla.startswith('email/alerta_admin') and not error:
        return
    try:
        from django.db import transaction
        from apps.avisos.models import EmailEnviado
        from apps.usuarios.models import Persona
        persona = persona or contexto.get('persona') or contexto.get('user')
        if not isinstance(persona, Persona) or plantilla.startswith('email/alerta_admin'):
            persona = None
        texto = re.sub(r'https?://\S+', '[link]', texto)[:5000] if plantilla in CON_TEXTO else ''
        with transaction.atomic():
            EmailEnviado.objects.create(persona=persona, para=', '.join(destinatarios)[:300], asunto=' '.join(asunto.split())[:250],
                                        plantilla=plantilla[:80], texto=texto, ok=not error, error=error[:300])
    except Exception:
        log.exception('No se pudo anotar el mail "%s"', asunto)


def enviar_html(asunto, plantilla, contexto, destinatarios, reply_to=None, imagenes=None, persona=None):
    """Arma y envia el mail. Devuelve True si salio; si falla lo deja en el log y devuelve False.
    imagenes: {'qr': bytes_png} para mostrarlas adentro del mail con <img src="cid:qr">.
    persona: a quien es, para el registro, si no viene en el contexto."""
    destinatarios = [d for d in dict.fromkeys(destinatarios) if d]
    if not destinatarios:                   # sin email cargado: tampoco salio, y tiene que quedar a la vista
        _anotar(asunto, plantilla, contexto, destinatarios, persona, error='No tiene un email cargado')
        return False
    texto = ''
    try:
        html = render_to_string(plantilla, contexto)
        texto = texto_plano(html)
        msg = EmailMultiAlternatives(asunto, texto, settings.EMAIL_HOST_USER, destinatarios,
                                     reply_to=reply_to or [EMAIL_ASOCIACION])
        msg.attach_alternative(html, 'text/html')
        if imagenes:
            msg.mixed_subtype = 'related'
            for nombre, datos in imagenes.items():
                img = MIMEImage(datos, 'png')
                img.add_header('Content-ID', f'<{nombre}>')
                img.add_header('Content-Disposition', 'inline', filename=f'{nombre}.png')
                msg.attach(img)
        msg.send(fail_silently=False)
    except Exception as e:
        log.exception('No se pudo enviar el mail "%s" a %s', asunto, destinatarios)
        _anotar(asunto, plantilla, contexto, destinatarios, persona, texto, error=f'{e.__class__.__name__}: {e}')
        return False
    _anotar(asunto, plantilla, contexto, destinatarios, persona, texto)
    return True
