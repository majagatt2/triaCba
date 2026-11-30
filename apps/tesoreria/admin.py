from django.contrib import admin

from .models import Categoria, Cuenta, Gestion, Movimiento, Proveedor, SincronizacionMP, Transferencia, Unidad


@admin.register(Cuenta)
class CuentaAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'tipo', 'responsable', 'activa', 'orden')
    list_editable = ('activa', 'orden')


@admin.register(Categoria)
class CategoriaAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'tipo', 'es_movimiento_interno', 'activa')
    list_editable = ('tipo', 'es_movimiento_interno', 'activa')
    search_fields = ('nombre',)


@admin.register(Gestion, Unidad)
class CatalogoAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'activa')
    list_editable = ('activa',)
    search_fields = ('nombre',)


@admin.register(Proveedor)
class ProveedorAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'cuit', 'rubro', 'email', 'telefono')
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
