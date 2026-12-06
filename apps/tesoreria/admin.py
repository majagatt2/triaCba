from django.contrib import admin
from django.db.models import Count, Max

from .models import Categoria, Cuenta, Gestion, Movimiento, Proveedor, SincronizacionMP, Transferencia, Unidad


@admin.register(Cuenta)
class CuentaAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'tipo', 'responsable', 'activa', 'orden')
    list_editable = ('activa', 'orden')


class ActivableAdmin(admin.ModelAdmin):
    """Catalogos que se pueden desactivar: los inactivos no se ofrecen al cargar movimientos.
    Muestra cuantos movimientos tiene cada uno y cuando se uso por ultima vez, para decidir que desactivar."""
    list_editable = ('activa',)
    list_filter = ('activa',)
    search_fields = ('nombre',)
    actions = ['activar', 'desactivar']
    relacion = 'movimientos'

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(
            _usos=Count(self.relacion, distinct=True), _ultimo=Max(self.relacion + '__fecha'))

    @admin.display(description='Movimientos', ordering='_usos')
    def usos(self, obj):
        return obj._usos

    @admin.display(description='Último uso', ordering='_ultimo')
    def ultimo_uso(self, obj):
        return obj._ultimo.strftime('%d/%m/%Y') if obj._ultimo else '—'

    @admin.action(description='Activar los seleccionados')
    def activar(self, request, queryset):
        n = queryset.update(activa=True)
        self.message_user(request, f'{n} activado(s).')

    @admin.action(description='Desactivar los seleccionados (dejan de aparecer al cargar)')
    def desactivar(self, request, queryset):
        n = queryset.update(activa=False)
        self.message_user(request, f'{n} desactivado(s). Los movimientos que ya los usan no cambian.')


@admin.register(Categoria)
class CategoriaAdmin(ActivableAdmin):
    list_display = ('nombre', 'tipo', 'es_movimiento_interno', 'activa', 'usos', 'ultimo_uso')
    list_editable = ('tipo', 'es_movimiento_interno', 'activa')


@admin.register(Gestion, Unidad)
class CatalogoAdmin(ActivableAdmin):
    list_display = ('nombre', 'activa', 'usos', 'ultimo_uso')


@admin.register(Proveedor)
class ProveedorAdmin(ActivableAdmin):
    list_display = ('nombre', 'cuit', 'rubro', 'activa', 'usos', 'ultimo_uso')
    search_fields = ('nombre', 'cuit')


@admin.register(Movimiento)
class MovimientoAdmin(admin.ModelAdmin):
    list_display = ('fecha', 'cuenta', 'importe', 'categoria', 'gestion', 'unidad', 'concepto', 'origen', 'revisar')
    list_filter = ('cuenta', 'origen', 'revisar', 'categoria')
    search_fields = ('concepto', 'detalle_banco', 'referencia', 'id_externo')
    date_hierarchy = 'fecha'
    raw_id_fields = ('proveedor', 'transferencia')
    list_select_related = ('cuenta', 'categoria', 'gestion', 'unidad')


@admin.register(Transferencia)
class TransferenciaAdmin(admin.ModelAdmin):
    list_display = ('fecha', 'origen', 'destino', 'importe', 'concepto', 'creado_por')


@admin.register(SincronizacionMP)
class SincronizacionMPAdmin(admin.ModelAdmin):
    list_display = ('pedido_en', 'desde', 'hasta', 'estado', 'nuevos', 'unidos', 'saldo_mp', 'importado_en', 'pedido_por')
    list_filter = ('estado',)
    readonly_fields = [f.name for f in SincronizacionMP._meta.fields]
