from django.contrib import admin

from apps.avisos.models import Aviso


@admin.register(Aviso)
class AvisoAdmin(admin.ModelAdmin):
    list_display = ('creado', 'persona', 'tipo', 'titulo', 'leido_en')
    list_filter = ('tipo',)
    search_fields = ('persona__last_name', 'persona__dni', 'titulo')
    raw_id_fields = ('persona',)
