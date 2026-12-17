from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from django.http import HttpResponse


def healthz(request):
    """Sonde de santé pour l'hébergeur : ne touche pas la base."""
    return HttpResponse('ok', content_type='text/plain')


urlpatterns = [
    path('healthz/', healthz),
    path('admin/', admin.site.urls),
    path('gestion/', include('juridique.gestion_urls')),
    path('api/auth/', include('authentification.urls')),    
    path('api/', include('juridique.urls')),
     path('api/documents/', include('documents.urls')),
    ] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)