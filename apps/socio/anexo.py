"""Anexo I de la Agencia Cordoba Deportes (pileta del Kempes): nomina de deportistas por entrenador.

Regla (decidida con Mariano, 17/12/2026): va quien tiene el carnet vigente y aprobado, el EMMAC
vigente y ese entrenador asignado en su ultimo carnet. Alto Rendimiento (id 21) es su propia lista.
El staff puede incluir o excluir a alguien con motivo (AnexoAjuste); el ultimo ajuste activo manda.

El PDF se arma escribiendo sobre el formulario oficial F5 en blanco (tamaño carta, 28 filas);
si hay mas de 28 sigue en otra hoja ("Hoja 1 de 2"). Las firmas van a mano.
El EMMAC es dato de salud: solo staff.
"""
import io
from datetime import timedelta
from pathlib import Path

from apps.socio.models import AnexoAjuste, AnexoConfig, Asociado, EntrenadoresKempe
from apps.socio.situacion import hoy_cordoba

ENTRENADOR_SIN = 12                     # "Sin entrenador": no tiene lista
DIAS_CARNET_VENCIDO_VISIBLE = 120       # los que vencieron hace poco se muestran (sin tildar) para revisar
PLANTILLA = Path(__file__).parent / 'anexo' / 'F5-anexo-agencia.pdf'
FILAS_POR_HOJA = 28


def entrenadores():
    return EntrenadoresKempe.objects.exclude(pk=ENTRENADOR_SIN).order_by('-habilitado', 'nombre')


def _carnet_vigente(carnets, hoy):
    for a in reversed(carnets):
        if a.estado and a.inicio_periodo <= hoy <= a.get_vencimiento:
            return a
    return None


def filas(entrenador_id, hoy=None):
    """Personas cuyo ultimo carnet tiene ese entrenador. Cada fila dice si cumple la regla y si va."""
    hoy = hoy or hoy_cordoba()
    por_persona = {}
    for a in (Asociado.objects.exclude(persona=None).select_related('persona', 'tipoAsociado', 'entrenador')
              .prefetch_related('persona__emmacs').order_by('id')):
        por_persona.setdefault(a.persona_id, []).append(a)
    ajustes = {}
    for aj in AnexoAjuste.objects.filter(activo=True).select_related('usuario').order_by('fecha', 'id'):
        ajustes[aj.persona_id] = aj                 # queda el mas nuevo

    resultado = []
    for carnets in por_persona.values():
        ultimo = carnets[-1]
        if ultimo.entrenador_id != entrenador_id:
            continue
        vigente = _carnet_vigente(carnets, hoy)
        if not vigente and ultimo.get_vencimiento < hoy - timedelta(days=DIAS_CARNET_VENCIDO_VISIBLE):
            continue                                 # ex socios: no se muestran
        persona = ultimo.persona
        emmac = ultimo.emmac_actual
        vence_emmac = ultimo.get_vencimiento_emmac if (emmac or ultimo.fecha_emision_emmac) else None
        faltas = []
        if not vigente:
            faltas.append('Carnet a aprobar' if not ultimo.estado and ultimo.get_vencimiento >= hoy else 'Carnet vencido')
        if not vence_emmac or vence_emmac.year == 2000:
            faltas.append('Sin EMMAC')
            vence_emmac = None
        elif vence_emmac < hoy:
            faltas.append('EMMAC vencido')
        ajuste = ajustes.get(persona.pk)
        cumple = not faltas
        incluido = ajuste.incluir if ajuste else cumple
        # estado para la pantalla: lo que hay que mirar es "arreglar" (no cumple y nadie lo resolvio)
        if ajuste:
            estado = 'ajustado' if incluido else 'excluido'
        else:
            estado = 'cumple' if cumple else 'arreglar'
        resultado.append({
            'persona': persona, 'asociado': vigente or ultimo, 'emmac': emmac, 'vence_emmac': vence_emmac,
            'faltas': faltas, 'cumple': cumple, 'ajuste': ajuste, 'incluido': incluido, 'estado': estado,
        })
    resultado.sort(key=lambda f: ((f['persona'].last_name or '').lower(), (f['persona'].first_name or '').lower()))
    return resultado


def ajustar(persona, incluir, motivo, usuario):
    """Nuevo ajuste (desactiva los anteriores de la persona)."""
    AnexoAjuste.objects.filter(persona=persona, activo=True).update(activo=False)
    return AnexoAjuste.objects.create(persona=persona, incluir=incluir, motivo=motivo.strip(), usuario=usuario)


def quitar_ajuste(persona):
    return AnexoAjuste.objects.filter(persona=persona, activo=True).update(activo=False)


# --------------------------------------------------------------------------------------------- PDF
# Coordenadas medidas sobre el F5 (puntos, desde arriba). reportlab cuenta desde abajo: y = 792 - top.
ALTO = 792
LIMITES_FILAS = [249.8, 265.2, 280.8, 296.2, 311.8, 327.2, 342.8, 358.2, 373.8, 388.8, 404.5, 419.8, 435.2,
                 450.8, 466.2, 481.8, 497.2, 512.8, 528.2, 543.8, 559.2, 574.2, 590.2, 605.2, 620.8, 636.2,
                 651.8, 667.2, 682.8]
COLUMNAS = {'orden': (36.2, 94.8), 'nombre': (94.8, 301.8), 'dni': (301.8, 392.2), 'emmac': (392.2, 482.8),
            'nacimiento': (482.8, 573.2)}
ENCABEZADO = {   # campo: (x, top de la etiqueta, ancho maximo)
    'entidad': (142, 86.9, 425), 'domicilio': (88, 113.5, 190), 'telefono': (303, 113.5, 265),
    'responsable': (176, 140.4, 130), 'dni_responsable': (337, 140.4, 230),
    'domicilio_responsable': (88, 167.1, 190), 'tel_responsable': (303, 167.1, 265),
    'contacto': (199, 195.0, 122), 'tel_contacto': (346, 195.0, 222),
}


def _texto_que_entra(c, texto, fuente, tam, ancho):
    from reportlab.pdfbase.pdfmetrics import stringWidth
    texto = str(texto or '')
    while texto and stringWidth(texto, fuente, tam) > ancho:
        texto = texto[:-1]
    return texto


def _fecha(d):
    return d.strftime('%d/%m/%Y') if d else ''


def _dni(texto):
    return str(texto or '').replace('.', '').strip()


def datos_encabezado(entrenador):
    cfg = AnexoConfig.actual()
    tel_ent = str(entrenador.telefono) if entrenador.telefono else ''
    return {
        'entidad': cfg.entidad, 'domicilio': cfg.domicilio, 'telefono': cfg.telefono,
        'responsable': entrenador.nombre, 'dni_responsable': str(entrenador.dni or ''),
        'domicilio_responsable': '', 'tel_responsable': tel_ent,
        'contacto': cfg.contacto_emergencia, 'tel_contacto': cfg.telefono_emergencia,
    }


def generar_pdf(entrenador, incluidas, nota='', hoy=None):
    """Bytes del PDF: el F5 con el encabezado y una fila por persona incluida (28 por hoja)."""
    from pypdf import PdfReader, PdfWriter
    from reportlab.pdfgen import canvas

    hoy = hoy or hoy_cordoba()
    encabezado = datos_encabezado(entrenador)
    hojas = [incluidas[i:i + FILAS_POR_HOJA] for i in range(0, len(incluidas), FILAS_POR_HOJA)] or [[]]
    total = len(hojas)
    salida = PdfWriter()
    for n, hoja in enumerate(hojas, start=1):
        buf = io.BytesIO()
        c = canvas.Canvas(buf, pagesize=(612, ALTO))
        c.setFont('Helvetica', 8.5)
        for campo, (x, top, ancho) in ENCABEZADO.items():
            tam = 7.5 if campo in ('contacto', 'tel_contacto') else 8.5
            c.setFont('Helvetica', tam)
            c.drawString(x, ALTO - top - 7.5, _texto_que_entra(c, encabezado[campo], 'Helvetica', tam, ancho))
        c.setFont('Helvetica', 7.5)
        c.drawRightString(566, ALTO - 46, f'Hoja {n} de {total}')
        c.setFont('Helvetica', 8.5)
        for i, f in enumerate(hoja):
            base = ALTO - LIMITES_FILAS[i + 1] + 4.6
            orden = (n - 1) * FILAS_POR_HOJA + i + 1
            p = f['persona']
            nombre = f"{(p.last_name or '').title()} {(p.first_name or '').title()}".strip()
            x0, x1 = COLUMNAS['orden']
            c.drawCentredString((x0 + x1) / 2, base, str(orden))
            x0, x1 = COLUMNAS['nombre']
            c.drawString(x0 + 4, base, _texto_que_entra(c, nombre, 'Helvetica', 8.5, x1 - x0 - 8))
            for col, valor in (('dni', _dni(p.dni)), ('emmac', _fecha(f['vence_emmac'])),
                               ('nacimiento', _fecha(p.fechaNacimiento))):
                x0, x1 = COLUMNAS[col]
                c.drawCentredString((x0 + x1) / 2, base, valor)
        if nota and n == total:
            c.setFont('Helvetica', 7.5)
            y = ALTO - 694
            for renglon in _renglones(c, nota, 270)[:5]:
                c.drawString(300, y, renglon)
                y -= 9.5
        c.setFont('Helvetica', 6.5)
        c.drawRightString(566, ALTO - 745, f'Emitido el {_fecha(hoy)}')
        c.save()
        buf.seek(0)
        pagina = salida.add_page(PdfReader(str(PLANTILLA)).pages[0])     # primero al writer (pypdf 7)
        pagina.merge_page(PdfReader(buf).pages[0])
    out = io.BytesIO()
    salida.write(out)
    return out.getvalue()


def _renglones(c, texto, ancho):
    from reportlab.pdfbase.pdfmetrics import stringWidth
    renglones = []
    for parrafo in str(texto).splitlines():
        actual = ''
        for palabra in parrafo.split():
            prueba = f'{actual} {palabra}'.strip()
            if stringWidth(prueba, 'Helvetica', 7.5) <= ancho:
                actual = prueba
            else:
                if actual:
                    renglones.append(actual)
                actual = palabra
        renglones.append(actual)
    return renglones
