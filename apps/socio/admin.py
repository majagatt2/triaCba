from django.contrib import admin
# from import_export.Admin import ImportExportMixin
from apps.socio.models import *
from django.utils.html import format_html
from apps.registro.miniaturas import miniatura_html

# Register your models here.


class AsociadoAdmin(admin.ModelAdmin):
    list_display = ('id','persona', 'fecha', 'inicio', 'tipoAsociado', 'entrenador', 'estado', 'asiste','fecha_emision_emmac', 'emmac_foto', 'get_vencimiento')
    list_editable = ['entrenador', 'fecha_emision_emmac', 'asiste', 'inicio']      # `estado` se calcula: apps/requisitos/asociados.py
    list_filter = ('tipoAsociado',  'con_entrenador',  'entrenador', 'estado','asiste','persona',)
    list_display_links = ('persona',)
    #search_fields = ('persona',)

    list_per_page= 10

    def emmac_foto(self, obj):
        return miniatura_html(obj.emmac_file)

    def save_model(self, request, obj, form, change):
        obj._usuario_emmac = request.user          # el EMMAC del carnet queda con quien lo cargo
        super().save_model(request, obj, form, change)
        from apps.requisitos.asociados import asegurar, en_tramite
        if obj.persona_id and obj.get_vigente and (en_tramite(obj) if change else True):
            asegurar(obj, usuario=request.user)

    def get_readonly_fields(self, request, obj=None):
        # el alta se aprueba en Aprobaciones > Asociados; los carnets viejos (sin requisitos) se corrigen a mano
        if obj is None or obj.requisitos.exists():
            return tuple(self.readonly_fields) + ('estado',)
        return self.readonly_fields


class EmmacCambioInline(admin.TabularInline):
    model = EmmacCambio
    extra = 0
    can_delete = False
    fields = ('fecha', 'usuario', 'campo', 'antes', 'despues', 'motivo')
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


class EmmacAdmin(admin.ModelAdmin):
    """Los cambios se guardan con apps.socio.emmac.actualizar, asi quedan en el historial."""
    list_display = ('persona', 'vencimiento', 'fuente_vencimiento', 'origen', 'verificado', 'archivo_foto', 'registrado')
    list_filter = ('origen', 'fuente_vencimiento', 'verificado')
    search_fields = ('persona__last_name', 'persona__first_name', 'persona__dni')
    autocomplete_fields = ()
    raw_id_fields = ('persona', 'asociado')
    readonly_fields = ('creado_por', 'modificado_por', 'modificado_en', 'verificado_por', 'verificado_en')
    inlines = [EmmacCambioInline]
    list_per_page = 25

    def archivo_foto(self, obj):
        return miniatura_html(obj.archivo) if obj.archivo else '—'
    archivo_foto.short_description = 'Comprobante'

    def save_model(self, request, obj, form, change):
        from apps.socio import emmac as srv
        if not change:
            obj.creado_por = obj.modificado_por = request.user
            super().save_model(request, obj, form, change)
            EmmacCambio.objects.create(emmac=obj, usuario=request.user, campo='alta',
                                       despues=f'vence {obj.vencimiento:%d/%m/%Y}', motivo='Alta desde el admin')
            return
        original = Emmac.objects.get(pk=obj.pk)
        campos = {c: form.cleaned_data[c] for c in form.changed_data if c in srv.CAMPOS_EDITABLES}
        for c in campos:                      # se aplican desde el original para registrar el "antes"
            setattr(obj, c, getattr(original, c))
        otros = [c for c in form.changed_data if c not in srv.CAMPOS_EDITABLES]
        if otros:
            super().save_model(request, obj, form, change)
        srv.actualizar(obj, usuario=request.user, motivo='Editado desde el admin', **campos)


class AsociadoTipoAdmin(admin.ModelAdmin):
    list_display = ['tipoAsociado', 'duracion', 'acceso_kempes']
    list_editable = ('duracion', 'acceso_kempes')


class AsociadoExportarAdmin(admin.ModelAdmin):
    list_display = ['get_name', 'fecha',
                    'tipoAsociado',  'con_entrenador', 'estado']


class AsociadoPagosAdmin(admin.ModelAdmin):
    list_display = ('personaAsociada','tipoAsociadoPago','fechaPago','montoAbonado','formaPago','comprobante','confirm_pago' )
    list_filter = ('confirm_pago','personaAsociada',)
    list_display_links = ('personaAsociada',)

    def get_readonly_fields(self, request, obj=None):
        # el pago de un alta o renovacion se aprueba en Aprobaciones > Asociados
        if obj is not None and obj.requisitos.exists():
            return tuple(self.readonly_fields) + ('confirm_pago',)
        return self.readonly_fields

    ordering = ('-fechaPago',)
    list_per_page = 10

    def comprobante(self, obj):
        return miniatura_html(obj.comprobPago, 30)

    # def get_name(self, obj):
    #     nombre = obj.asociado.last_name + " " + obj.asociado.first_name
    #     return nombre
    # get_name.admin_order_field = 'nombre'
    # get_name.short_description = 'Nombre'  # Renames column head


class EntrenamientoTurnoAdmin(admin.ModelAdmin):
    list_display = ('id', 'nombre', 'cupo_turno', 'desde', 'hasta')
    list_editable = ('cupo_turno', 'desde', 'hasta')


class EntrenadorAdmin(admin.ModelAdmin):
    list_display = ('id', 'nombre', 'cupo_entrenador', 'turno', 'habilitado','seguro')
    list_editable = ('cupo_entrenador', 'turno', 'habilitado','seguro')

class AsociadoCostoAdmin(admin.ModelAdmin):

    list_display = ( 'id','tipoSocio','formaPago','precio')
    list_editable = ('precio',)
    list_filter = ('tipoSocio','formaPago')

class AsociadoRequisitosAdmin(admin.ModelAdmin):
    list_display = ('id',)

class AsociadoTiposAdmin(admin.ModelAdmin):
    list_display = ('id','tipoAsociado')

class FormaPagoAdmin(admin.ModelAdmin):
    list_display = ( 'id','formaPago')




admin.site.register(Asociado, AsociadoAdmin)
admin.site.register(AsociadoTipo, AsociadoTipoAdmin)
admin.site.register(AsociadoPagos, AsociadoPagosAdmin)
admin.site.register(AsociadoFormasPago, FormaPagoAdmin)
admin.site.register(AsociadoCosto, AsociadoCostoAdmin)
admin.site.register(EntrenamientoTurno, EntrenamientoTurnoAdmin)
admin.site.register(EntrenadoresKempe, EntrenadorAdmin)
admin.site.register(AsociadoRequisitos, AsociadoRequisitosAdmin)
admin.site.register(Emmac, EmmacAdmin)


class AnexoAjusteAdmin(admin.ModelAdmin):
    list_display = ('persona', 'incluir', 'motivo', 'activo', 'usuario', 'fecha')
    list_filter = ('incluir', 'activo')
    search_fields = ('persona__last_name', 'persona__first_name', 'persona__dni')
    raw_id_fields = ('persona', 'usuario')


class AnexoConfigAdmin(admin.ModelAdmin):
    list_display = ('entidad', 'domicilio', 'telefono', 'contacto_emergencia', 'telefono_emergencia')

    def has_add_permission(self, request):
        return not AnexoConfig.objects.exists()


admin.site.register(AnexoAjuste, AnexoAjusteAdmin)
admin.site.register(AnexoConfig, AnexoConfigAdmin)


@admin.register(CambioCondicion)
class CambioCondicionAdmin(admin.ModelAdmin):
    """Solo para consultar: se resuelven en Aprobaciones."""
    list_display = ('persona', 'tipo_anterior', 'tipo_nuevo', 'diferencia', 'bonificacion', 'estado', 'creado', 'resuelto_por')
    list_filter = ('estado', 'tipo_nuevo')
    search_fields = ('persona__last_name', 'persona__first_name', 'persona__dni')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
