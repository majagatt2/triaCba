"""Solo para consultar: se aprueba y se rechaza desde el escritorio, asi queda el historial y salen los avisos."""
from django.contrib import admin

from apps.requisitos.models import Requisito, RequisitoCambio


class SoloLectura:
    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        # sin esto, el Admin no dejaria borrar una inscripcion (borra tambien sus requisitos)
        # (lo mismo con un asociado)
        return request.user.has_perm('inscripcion.delete_inscripcion') or request.user.has_perm('socio.delete_asociado')


class CambioInline(SoloLectura, admin.TabularInline):
    model = RequisitoCambio
    extra = 0
    can_delete = False
    fields = ('fecha', 'usuario', 'estado', 'detalle', 'archivo_anterior')


@admin.register(Requisito)
class RequisitoAdmin(SoloLectura, admin.ModelAdmin):
    list_display = ('persona', 'inscripcion', 'asociado', 'tipo', 'estado', 'motivo', 'automatico', 'revisado_por', 'revisado_en')
    list_filter = ('estado', 'tipo')
    search_fields = ('inscripcion__persona__last_name', 'inscripcion__persona__dni', 'asociado__persona__last_name', 'asociado__persona__dni')
    list_select_related = ('inscripcion__persona', 'asociado__persona', 'revisado_por')
    inlines = [CambioInline]
