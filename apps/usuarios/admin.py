#from importlib import resources
from django.contrib import admin
from apps.usuarios.models import Persona
from import_export import resources
from import_export.admin import ImportExportModelAdmin


# Register your models here.

class PersonaResource(resources.ModelResource):
    class meta:
        model = Persona
        fields = ('cuil','first_name','last_name',)
        #fields = ('author__name',) si siguiera la relacion hacia arriba
        #exclude = ()
        export_order = ('first_name', 'last_name', 'cuil',)


class PersonaAdmin(ImportExportModelAdmin,admin.ModelAdmin):
    list_display = ('cuil', 'is_staff','last_login', 'first_name', 'last_name',
                    'username', 'email', 'sexo', 'get_edad')

    search_fields = ('cuil', 'first_name', 'last_name', 'username', 'email', 'domicilio',
                     'ciudad',  'telefono', 'fechaNacimiento', 'sexo')

    list_display_links = ('last_name','first_name', 'username','email',)

    resource_classes= [PersonaResource]


    resource_classes= [PersonaResource]

    list_filter = ('sexo', 'is_staff', ('groups', admin.RelatedOnlyFieldListFilter))

    #date_hierarchy = 'fechaNacimiento' #si quiero que el filtro aparezca arriba. Debe ser tipo DateField




admin.site.register(Persona,PersonaAdmin)

# ---- Grupos: en la pagina de cada grupo se ve quienes lo integran ----
from django.contrib.auth.admin import GroupAdmin as GroupAdminBase
from django.contrib.auth.models import Group
from django.urls import reverse
from django.utils.html import format_html, format_html_join


class GroupAdmin(GroupAdminBase):
    list_display = ('name', 'cantidad')
    readonly_fields = ('integrantes',)
    fields = ('name', 'integrantes', 'permissions')

    @admin.display(description='Integrantes')
    def cantidad(self, obj):
        return obj.user_set.count()

    @admin.display(description='Integrantes')
    def integrantes(self, obj):
        if not obj.pk:
            return 'Se ven al guardar el grupo.'
        personas = obj.user_set.order_by('last_name', 'first_name')
        if not personas:
            return 'Nadie todavía. Para sumar a alguien: Personas → la persona → Grupos.'
        filas = format_html_join(
            '', '<li><a href="{}">{} {}</a> <span style="color:#666">({})</span></li>',
            ((reverse('admin:usuarios_persona_change', args=[p.pk]), p.last_name, p.first_name, p.email or p.username)
             for p in personas))
        todos = reverse('admin:usuarios_persona_changelist') + f'?groups__id__exact={obj.pk}'
        return format_html('<ul style="margin:0;padding-left:18px">{}</ul><p style="margin:6px 0 0">'
                           '<a href="{}">Ver como lista en Personas</a></p>', filas, todos)


admin.site.unregister(Group)
admin.site.register(Group, GroupAdmin)
