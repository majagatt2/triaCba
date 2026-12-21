from django.contrib import admin
from apps.inscripcion.models import *
from django import forms
from django.utils.html import format_html
from apps.registro.miniaturas import miniatura_html

# Register your models here.

# class EventoAsignacionDistanciaAdmin(admin.TabularInline):
#     model = EventoAsignacionDistancia
#     extra = 1


# class EventoAsignacionModalidadAdmin(admin.TabularInline):
#     model = EventoAsignacionModalidad
#     extra = 1


# class EventoAsignacionCategoriaAdmin(admin.TabularInline):
#     model = EventoAsignacionCategoria
#     extra = 1

class EventoAdmin(admin.ModelAdmin):
    #inlines = [EventoAsignacionDistanciaAdmin, EventoAsignacionModalidadAdmin,EventoAsignacionCategoriaAdmin]
    list_display = ('fechaEvento', 'tipo', 'nombreEvento', 'lugar', 'cupo', 'estado','inscribirse','inscripcion_terminada','seguro','publicar','time_control')
    list_editable = ('cupo', 'estado','inscribirse','inscripcion_terminada','seguro','publicar','time_control')
    search_fields = ('año', 'fechaEvento', 'temporada',
                     'tipo', 'nombreEvento', 'lugar', 'estado')
    list_filter = ('año',  'temporada', 'tipo', 'lugar', 'estado')

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if change and {'pide_certificado', 'pide_pago', 'pide_autorizacion_menor', 'deslinde_en_papel',
                       'fechaEvento'} & set(form.changed_data):
            from apps.requisitos.servicio import evento_cambiado
            evento_cambiado(obj, request.user)       # ajusta las inscripciones que todavia no estan aprobadas


class EventoCostoForm(forms.ModelForm):
    class Meta:
        model = EventoCosto
        fields = '__all__'

    def clean(self):
        datos = super().clean()
        evento, modalidades = datos.get('evento'), datos.get('modalidades')
        if evento and modalidades:
            ajenas = [m for m in modalidades if m.evento_id != evento.id]
            if ajenas:
                self.add_error('modalidades', 'Estas modalidades son de otro evento: '
                               + ', '.join(str(m.modalidad) for m in ajenas))
        return datos


class EventoCostoAdmin(admin.ModelAdmin):
    form = EventoCostoForm
    list_display = ('id', 'evento', 'asociado', 'formaPago', 'precio', 'para_modalidades')
    list_editable = ('precio',)
    list_display_links = ('evento',)
    list_filter = ('evento',)
    fields = ('evento', 'asociado', 'formaPago', 'precio', 'modalidades')

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('evento', 'formaPago').prefetch_related('modalidades__modalidad')

    @admin.display(description='Modalidades')
    def para_modalidades(self, obj):
        nombres = [str(m.modalidad) for m in obj.modalidades.all()]
        return ', '.join(nombres) if nombres else 'Todas'

    def formfield_for_manytomany(self, db_field, request, **kwargs):
        if db_field.name == 'modalidades':
            # Solo las modalidades del evento del costo (o, al crear uno nuevo, las de eventos proximos)
            object_id = request.resolver_match.kwargs.get('object_id') if request.resolver_match else None
            costo = EventoCosto.objects.filter(pk=object_id).first() if object_id else None
            qs = ModalidadEventos.objects.select_related('modalidad', 'evento')
            if costo:
                qs = qs.filter(evento=costo.evento)
            else:
                from datetime import timedelta
                from apps.inscripcion.models import hoy_cordoba
                qs = qs.filter(evento__fechaEvento__gte=hoy_cordoba() - timedelta(days=30))
            kwargs['queryset'] = qs.order_by('evento__fechaEvento', 'evento__nombreEvento', 'id')
            kwargs['widget'] = forms.CheckboxSelectMultiple
        field = super().formfield_for_manytomany(db_field, request, **kwargs)
        if db_field.name == 'modalidades':
            field.label_from_instance = lambda m: (
                f"{m.modalidad} — {m.evento.nombreEvento} ({m.evento.lugar}, {m.evento.fechaEvento:%d/%m/%Y})")
        return field


class EventoCategoriaAdmin(admin.ModelAdmin):
    list_display = ('id', 'categoria', 'sexo', 'edad_desde', 'edad_hasta')
    list_editable = ('edad_desde', 'edad_hasta')


class ModalidadEventosAdmin(admin.ModelAdmin):
    list_display = ('id',  'evento','modalidad',)
    list_editable = ('modalidad',)

class EventosDistanciaAdmin(admin.ModelAdmin):
    list_display = ('id',  'distancia')

class EventoFormasPagoAdmin(admin.ModelAdmin):
    list_display = ('id',  'formaPago')



from zoneinfo import ZoneInfo
ZONA_AR = ZoneInfo('America/Argentina/Cordoba')


class InscripcionAdmin(admin.ModelAdmin):
    list_display = ('persona','sexo', 'comprobante', 'control_pago', 'emmac_foto', 'foto_dni', 'confirm_pago','acreditacion','numero','numero_chip','modalidad','distancia', 'categoria', 'edad_31_Dic', 'forma_de_pago', 'montoAbonado','grupo', 'fechaPago',
                      'eventoRelacionado', 'inscripto_el')
    # las ultimas inscripciones arriba, segun cuando se inscribieron (no la fecha de pago que tipea el atleta)
    ordering = ('-creado', '-id')
    readonly_fields = ('creado',)

    def get_readonly_fields(self, request, obj=None):
        # las inscripciones viejas (sin requisitos) se siguen corrigiendo a mano
        if obj is None or obj.requisitos.exists():
            return self.readonly_fields + ('control_pago', 'confirm_pago')
        return self.readonly_fields

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if not change and obj.eventoRelacionado and not obj.eventoRelacionado.ya_paso:
            from apps.requisitos.servicio import asegurar
            asegurar(obj, request.user)

    @admin.display(description='Inscripto el', ordering='creado')
    def inscripto_el(self, obj):
        from django.utils import timezone
        return timezone.localtime(obj.creado, ZONA_AR).strftime('%d/%m/%Y %H:%M')

    def comprobante(self, obj):
        return miniatura_html(obj.comprobPago)


    def emmac_foto(self, obj):
        return miniatura_html(obj.emmac_file)

    def foto_dni(self, obj):

        return miniatura_html(obj.persona.fotoDni)


    def get_name(self, obj):
        nombre = obj.persona.last_name + " " + obj.persona.first_name
        return nombre.title()
    get_name.admin_order_field = 'nombre'
    get_name.short_description = 'Nombre'

    def sexo(self,obj):
        sexo = obj.persona.sexo
        return sexo

    def forma_de_pago(self, obj):
        id_forma = obj.formaPago
        forma = EventoCosto.objects.filter(id = id_forma)
        for f in forma:
            return f.formaPago


    # 'persona' como filtro cargaba las 1.600+ personas en la barra lateral: ahora se busca con el buscador
    list_filter = ('eventoRelacionado','distancia', 'categoria','grupo', 'confirm_pago','acreditacion', 'montoAbonado')
    search_fields = ('persona__last_name', 'persona__first_name', 'persona__cuil', 'persona__dni', 'persona__email')
    list_select_related = ('persona', 'eventoRelacionado__tipo')
    # CP y Aprobado los calculan los requisitos (Administracion > Aprobaciones): aca solo se ven
    list_editable = ['categoria','acreditacion','numero','numero_chip',]
    list_per_page = 20


admin.site.register(Eventos, EventoAdmin)
admin.site.register(ModalidadEventos, ModalidadEventosAdmin)
admin.site.register(Inscripcion, InscripcionAdmin)
admin.site.register(EventoTipo)
admin.site.register(EventoDistancia)
admin.site.register(EventoModalidade)
admin.site.register(EventoCategoria, EventoCategoriaAdmin)
admin.site.register(EventoBici)
admin.site.register(EventoCosto, EventoCostoAdmin)
admin.site.register(EventoFormasPago, EventoFormasPagoAdmin)



# ---- Resultados de carrera (cronometraje) ----
from .models import ImportacionResultados, Resultado


@admin.register(ImportacionResultados)
class ImportacionResultadosAdmin(admin.ModelAdmin):
    list_display = ('evento', 'creado', 'archivo', 'filas', 'vinculados', 'confirmada')
    list_filter = ('confirmada',)
    readonly_fields = ('evento', 'proveedor', 'archivo', 'titulo', 'creado', 'creado_por', 'filas', 'vinculados')


@admin.register(Resultado)
class ResultadoAdmin(admin.ModelAdmin):
    """Para vincular a mano un resultado que no se encontró: elegir la inscripción (con la lupa) y guardar."""
    list_display = ('nombre', 'evento', 'modalidad', 'posicion', 'tiempo_texto', 'persona', 'vinculo')
    list_filter = ('vinculo', 'evento')
    search_fields = ('nombre', 'dorsal', 'persona__last_name', 'persona__first_name', 'persona__dni')
    raw_id_fields = ('inscripcion', 'persona')
    readonly_fields = ('importacion', 'evento', 'posiciones_archivo')

    def save_model(self, request, obj, form, change):
        if obj.inscripcion_id and (not obj.persona_id or 'inscripcion' in form.changed_data):
            obj.persona_id = obj.inscripcion.persona_id
            obj.vinculo = 'manual'
        super().save_model(request, obj, form, change)
