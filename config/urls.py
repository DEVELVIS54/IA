from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from django.http import HttpResponse
from django_ratelimit.decorators import ratelimit


def healthz(request):
    """Sonde de santé pour l'hébergeur : ne touche pas la base."""
    return HttpResponse('ok', content_type='text/plain')


def _ip_client(group, request):
    # Derrière le proxy de Render, REMOTE_ADDR est celle du proxy : on prend la dernière
    # entrée de X-Forwarded-For, ajoutée par le proxy lui-même (non falsifiable par le client).
    xff = request.META.get('HTTP_X_FORWARDED_FOR', '')
    if xff:
        return xff.split(',')[-1].strip()
    return request.META.get('REMOTE_ADDR', '')


# Anti-force brute sur la connexion à l'administration Django (/admin/login/).
admin.site.login = ratelimit(key=_ip_client, rate='10/m', method='POST', block=True)(admin.site.login)


urlpatterns = [
    path('healthz/', healthz),
    path('admin/', admin.site.urls),
    path('gestion/', include('juridique.gestion_urls')),
    path('api/auth/', include('authentification.urls')),    
    path('api/', include('juridique.urls')),
     path('api/documents/', include('documents.urls')),
    ] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)