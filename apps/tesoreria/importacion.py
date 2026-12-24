"""
Importa la planilla "MOVIMIENTO CAJA Y BANCO" (hoja CAJA + hoja Proveedores) al modulo de Tesoreria.

Se puede correr las veces que haga falta mientras AppSheet siga en uso: cada renglon tiene una
clave (cod + planilla + fecha + importe), los que ya estan se actualizan y los nuevos se agregan.
Al importar se unifican los nombres escritos de varias formas ("Cuota asociativa" / "cuota asociativa"),
el tipo de comprobante ("Fc B", "FC B", "fac b" -> Factura B) y cada caja de efectivo queda como
su propia cuenta (Caja Alejandro, Caja Rubén...).
"""
import re
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.db import transaction

from .models import Categoria, Comprobante, Cuenta, Gestion, Movimiento, Proveedor, Unidad

CUENTAS_PLANILLA = {
    'nacion': ('Banco Nación', Cuenta.BANCO, 1),
    'bancor': ('Bancor', Cuenta.BANCO, 2),
    'mercado pago': ('Mercado Pago', Cuenta.BILLETERA, 3),
}
CAJA_SIN_ASIGNAR = 'Caja sin asignar'
RENOMBRAR_CATEGORIA = {'gb': 'Gastos bancarios'}
CATEGORIAS_INTERNAS = {'transferencia', 'anticipo'}
CATEGORIAS_INGRESO = {'recaudación', 'cuota asociativa', 'cuota escuela', 'donacion', 'otros ingresos',
                      'subsidio', 'reintegros'}


def _texto(v):
    if v is None:
        return ''
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _monto(v):
    if v in (None, ''):
        return Decimal('0')
    try:
        return Decimal(str(v)).quantize(Decimal('0.01'))
    except InvalidOperation:
        return Decimal('0')


def _fecha(v):
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    t = _texto(v)
    for fmt in ('%d/%m/%Y', '%Y-%m-%d', '%m/%d/%Y'):
        try:
            return datetime.strptime(t, fmt).date()
        except ValueError:
            pass
    return None


def tipo_comprobante(texto):
    """Unifica el tipo de comprobante: "Fc B", "FC  B", "fac b", "fcb" -> Factura B, "tk", "Tck" -> Ticket..."""
    t = re.sub(r'[\s.]+', '', (texto or '').lower())
    if not t:
        return ''
    if t in ('fc', 'fac', 'fact', 'factura'):
        return Comprobante.FACTURA
    m = re.match(r'^(factura|fact|fac|fc|f)([abc])$', t)
    if m:
        return {'a': Comprobante.FACTURA_A, 'b': Comprobante.FACTURA_B, 'c': Comprobante.FACTURA_C}[m.group(2)]
    if t in ('tcb', 'tkfcb'):
        return Comprobante.FACTURA_B
    if re.match(r'^(fc|fac|fact|factura)', t):
        return Comprobante.FACTURA
    if re.match(r'^(tk|tck|tique|ticket|etk)', t):
        return Comprobante.TICKET
    if re.match(r'^(rc|recibo|rx|r|rs)$', t) or t.startswith(('recibo', 'rcx', 'rcegreso')):
        return Comprobante.RECIBO
    if t in ('tr', 't') or t.startswith(('transfer', 'mercadopago')):
        return Comprobante.TRANSFERENCIA
    if t in ('s', 's/t', 's/c', 'sc', 'sn', 's/n', 'st', '-', 'sinfactura', 'nofiscal'):
        return Comprobante.SIN
    return Comprobante.OTRO


def _canonicos(valores):
    """{'cuota asociativa': 'Cuota asociativa', ...}: para cada nombre, la forma mas usada."""
    por_clave = defaultdict(Counter)
    for v in valores:
        if v:
            por_clave[v.lower()][v] += 1
    elegido = {k: c.most_common(1)[0][0] for k, c in por_clave.items()}
    return {k: v[:1].upper() + v[1:] for k, v in elegido.items()}   # "cuota asociativa" -> "Cuota asociativa"


FKS = {'cuenta', 'categoria', 'gestion', 'unidad', 'proveedor'}


def _distinto(m, campo, valor):
    if campo in FKS:   # se compara el id, sin traer el objeto relacionado de la base
        return getattr(m, campo + '_id') != (valor.pk if valor else None)
    return getattr(m, campo) != valor


def leer_hojas(archivo):
    from openpyxl import load_workbook
    libro = load_workbook(archivo, read_only=True, data_only=True)
    hojas = {}
    for nombre in ('CAJA', 'Proveedores'):
        if nombre not in libro.sheetnames:
            raise ValueError(f'La planilla no tiene la hoja "{nombre}".')
        filas = libro[nombre].iter_rows(values_only=True)
        encabezado = [_texto(c) for c in next(filas)]
        hojas[nombre] = [dict(zip(encabezado, f)) for f in filas if any(c not in (None, '') for c in f)]
    libro.close()
    return hojas


def importar(archivo, log=print):
    hojas = leer_hojas(archivo)
    caja, provs = hojas['CAJA'], hojas['Proveedores']
    from django.conf import settings
    desde_mp = getattr(settings, 'TESORERIA_MP_DESDE', date.max)
    from .models import ExtractoBanco
    desde_banco = {}
    for e in ExtractoBanco.objects.select_related('cuenta').order_by('-desde'):
        desde_banco[e.cuenta.nombre] = e.desde
    resumen = {'leidos': len(caja), 'nuevos': 0, 'actualizados': 0, 'sin_fecha': 0, 'proveedores': 0, 'omitidos_mp': 0,
               'omitidos_nacion': 0}

    with transaction.atomic():
        # ---- proveedores (por su id de AppSheet)
        existentes = {p.id_appsheet: p for p in Proveedor.objects.exclude(id_appsheet='')}
        nuevos_p = []
        for f in provs:
            pid = _texto(f.get('id_proveedor'))
            if not pid or pid in existentes:
                continue
            nuevos_p.append(Proveedor(id_appsheet=pid, nombre=_texto(f.get('Nombre'))[:120] or f'Proveedor {pid}',
                                      contacto=_texto(f.get('contacto'))[:80], rubro=_texto(f.get('rubro'))[:80],
                                      email=_texto(f.get('Email'))[:120],
                                      telefono=' / '.join(x for x in (_texto(f.get('Telefono')), _texto(f.get('Celular'))) if x)[:60],
                                      cuit=re.sub(r'\D', '', _texto(f.get('Cuit')))[:13]))
        Proveedor.objects.bulk_create(nuevos_p)
        resumen['proveedores'] = len(nuevos_p)
        proveedores = {p.id_appsheet: p for p in Proveedor.objects.exclude(id_appsheet='')}

        # ---- catalogos con los nombres unificados
        cat_canon = _canonicos(_texto(f.get('Contabilidad')) for f in caja)
        ges_canon = _canonicos(_texto(f.get('Gestión')) for f in caja)
        uni_canon = _canonicos(_texto(f.get('UNIDAD')) for f in caja)

        def catalogo(modelo, canon, extra=None):
            cache = {o.nombre.lower(): o for o in modelo.objects.all()}

            def obtener(valor):
                clave = valor.lower()
                if not clave:
                    return None
                nombre = (extra or {}).get(clave) or canon.get(clave, valor)
                if nombre.lower() not in cache:
                    datos = {}
                    if modelo is Categoria:
                        datos['es_movimiento_interno'] = clave in CATEGORIAS_INTERNAS
                        if clave in CATEGORIAS_INGRESO:
                            datos['tipo'] = Categoria.INGRESO
                    cache[nombre.lower()] = modelo.objects.create(nombre=nombre[:60 if modelo is not Unidad else 80], **datos)
                cache[clave] = cache[nombre.lower()]
                return cache[clave]
            return obtener

        categoria = catalogo(Categoria, cat_canon, RENOMBRAR_CATEGORIA)
        gestion = catalogo(Gestion, ges_canon)
        unidad = catalogo(Unidad, uni_canon)

        cuentas = {}

        def cuenta_de(planilla, caja_de):
            p = planilla.lower()
            if p in CUENTAS_PLANILLA:
                nombre, tipo, orden = CUENTAS_PLANILLA[p]
                origen = planilla
            else:
                nombre = caja_de if caja_de.lower().startswith('caja ') else CAJA_SIN_ASIGNAR
                tipo, orden, origen = Cuenta.CAJA, 20 if nombre == 'Caja Alejandro' else 30, caja_de or planilla
            if nombre not in cuentas:
                c, creada = Cuenta.objects.get_or_create(
                    nombre=nombre, defaults={'tipo': tipo, 'orden': orden, 'nombre_en_planilla': origen,
                                             'responsable': nombre[5:] if tipo == Cuenta.CAJA and nombre != CAJA_SIN_ASIGNAR else ''})
                cuentas[nombre] = c
            return cuentas[nombre]

        # ---- movimientos
        actuales = {m.clave_origen: m for m in Movimiento.objects.filter(origen=Movimiento.ORIGEN_HISTORICO)}
        vistas = Counter()
        nuevos, cambiados = [], []
        campos = ['cuenta', 'fecha', 'importe', 'categoria', 'gestion', 'unidad', 'concepto', 'detalle_banco',
                  'referencia', 'proveedor', 'comprobante_tipo', 'comprobante_numero', 'comprobante_original',
                  'archivo_appsheet', 'observaciones', 'marca']
        for f in caja:
            fecha = _fecha(f.get('Fecha Comprob'))
            if not fecha:
                resumen['sin_fecha'] += 1
                continue
            planilla, caja_de = _texto(f.get('Planilla')), _texto(f.get('Caja de'))
            importe = _monto(f.get('INGRESOS')) - _monto(f.get('EGRESOS'))
            base = f"{_texto(f.get('cod'))}|{planilla}|{fecha:%Y-%m-%d}|{importe}"
            vistas[base] += 1
            clave = base if vistas[base] == 1 else f'{base}#{vistas[base]}'
            cuenta = cuenta_de(planilla, caja_de)
            if cuenta.nombre == 'Mercado Pago' and fecha >= desde_mp and clave not in actuales:
                resumen['omitidos_mp'] += 1          # desde esa fecha Mercado Pago viene de la API
                continue
            if fecha >= desde_banco.get(cuenta.nombre, date.max) and clave not in actuales:
                resumen['omitidos_nacion'] += 1      # desde esa fecha viene del extracto del banco (nacion.py)
                continue
            tc = _texto(f.get('TC'))
            valores = dict(
                cuenta=cuenta, fecha=fecha, importe=importe,
                categoria=categoria(_texto(f.get('Contabilidad'))), gestion=gestion(_texto(f.get('Gestión'))),
                unidad=unidad(_texto(f.get('UNIDAD'))), concepto=_texto(f.get('Concepto'))[:250],
                detalle_banco=(caja_de if not cuenta.es_caja else '')[:250],
                referencia=_texto(f.get('Referencia'))[:60], proveedor=proveedores.get(_texto(f.get('Proveedor'))),
                comprobante_tipo=tipo_comprobante(tc), comprobante_numero=_texto(f.get('Nº'))[:60],
                comprobante_original=tc[:60], archivo_appsheet=_texto(f.get('Foto'))[:200],
                observaciones=_texto(f.get('Observac'))[:250], marca=_texto(f.get('C'))[:10])
            m = actuales.get(clave)
            if m is None:
                nuevos.append(Movimiento(origen=Movimiento.ORIGEN_HISTORICO, clave_origen=clave, **valores))
            elif any(_distinto(m, k, v) for k, v in valores.items()):
                for k, v in valores.items():
                    setattr(m, k, v)
                cambiados.append(m)
        Movimiento.objects.bulk_create(nuevos, batch_size=2000)
        if cambiados:
            Movimiento.objects.bulk_update(cambiados, campos, batch_size=1000)
        resumen['nuevos'], resumen['actualizados'] = len(nuevos), len(cambiados)
        claves_archivo = {k for k in vistas} | {f'{k}#{n}' for k, c in vistas.items() for n in range(2, c + 1)}
        resumen['ya_no_estan'] = sum(1 for k in actuales if k not in claves_archivo)
    log(f"Leídos {resumen['leidos']} · nuevos {resumen['nuevos']} · actualizados {resumen['actualizados']} · "
        f"proveedores nuevos {resumen['proveedores']} · sin fecha {resumen['sin_fecha']} · "
        f"en el sistema pero ya no en la planilla {resumen['ya_no_estan']} · "
        f"de Mercado Pago omitidos (vienen de la API) {resumen['omitidos_mp']} · "
        f"de los bancos omitidos (vienen del extracto) {resumen['omitidos_nacion']}")
    return resumen
