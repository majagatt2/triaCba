from django.urls import include, path
from django.views.generic import RedirectView

from . import social

urlpatterns = [
    path('elegir/', social.elegir, name='social_elegir'),
    path('sin-cuenta/', social.sin_cuenta, name='social_sin_cuenta'),
    path('vincular/', social.vincular, name='social_vincular'),
    # las pantallas propias de allauth no se usan: el ingreso y el registro son los del portal
    path('login/', RedirectView.as_view(pattern_name='login', query_string=True)),
    path('signup/', RedirectView.as_view(pattern_name='registro_usuarios', query_string=True)),
    path('', include('allauth.urls')),
]
