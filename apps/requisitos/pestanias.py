"""
La navegacion de Aprobaciones (29/12/2026): primero se elige que se aprueba y debajo aparecen las pestañas de esa parte.

- Inscripciones: para revisar y esperando al atleta.
- Asociados: altas y renovaciones para revisar, esperando al asociado, aprobados y cambios de condicion.
- Certificados: los que no dependen de una sola cosa (sirven para inscribirse y para asociarse). Guada no los ve.
El numero rojo de cada parte es lo que espera a la Asociacion; el gris, lo que espera al atleta.
"""
from apps.requisitos.models import Requisito


def armar(activa, tipos):
    """Lo que usa _pestanias.html. `activa` es la clave de la pestaña abierta."""
    from apps.requisitos import asociados, servicio
    todo = Requisito.CERTIFICADO in tipos                       # Alejandro; Guada aprueba solo pagos
    n_altas = asociados.a_revisar(tipos).values('asociado').distinct().count()
    # (clave, titulo, url, cantidad, espera al atleta)
    partes = [
        ('Inscripciones', 'bi-flag-fill', [
            ('cola', 'Para revisar', 'aprobaciones', servicio.a_revisar(tipos).values('inscripcion').distinct().count(), False),
            ('esperando', 'Esperando al atleta', 'aprobaciones_esperando', servicio.esperando(tipos).count(), True)]),
        ('Asociados', 'bi-person-vcard-fill', [
            ('asociados', 'Para revisar', 'aprobaciones_asociados', n_altas, False),
            ('asociados_esperando', 'Esperando al asociado', 'aprobaciones_asociados_esperando', asociados.esperando(tipos).count(), True),
            ('asociados_aprobados', 'Últimos aprobados', 'aprobaciones_asociados_aprobados', 0, False)]),
    ]
    if todo:
        from apps.socio.condicion import a_revisar as cambios
        from apps.socio.emmac import cantidad_pendientes
        partes[1][2].append(('condiciones', 'Cambios de condición', 'aprobaciones_condiciones', cambios().count(), False))
        partes.append(('Certificados', 'bi-file-earmark-medical-fill', [
            ('certificados', 'A verificar', 'emmac_a_verificar', cantidad_pendientes(), False),
            ('corregir', 'Corregir', 'aprobaciones_certificados', 0, False),
            ('carga', 'Carga inicial', 'carga_inicial', 0, False)]))
    areas, area, pestanias = [], '', []
    for titulo, icono, tabs in partes:
        abierta = any(t[0] == activa for t in tabs)
        areas.append({'titulo': titulo, 'icono': icono, 'url': tabs[0][2], 'activa': abierta, 'n': sum(t[3] for t in tabs if not t[4])})
        if abierta:
            area = titulo
            pestanias = [{'titulo': t[1], 'url': t[2], 'n': t[3], 'gris': t[4], 'activa': t[0] == activa} for t in tabs]
    return {'areas': areas, 'area': area, 'pestanias': pestanias}
