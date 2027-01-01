from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from django.http import HttpResponse
from django_ratelimit.decorators import ratelimit

from authentification import deux_facteurs


def healthz(request):
    """Sonde de santé pour l'hébergeur : ne touche pas la base."""
    return HttpResponse('ok', content_type='text/plain')


def reveil(request):
    """Appelée par le site web dès son ouverture : réveille le serveur (endormi après
    15 min sans visite sur le plan gratuit) et la base Neon, pendant que l'utilisateur
    se connecte, au lieu de lui faire attendre ce réveil à sa première question."""
    from django.db import connection
    try:
        with connection.cursor() as c:
            c.execute('SELECT 1')
    except Exception:
        pass
    return HttpResponse('ok', content_type='text/plain')


def _ip_client(group, request):
    # Vraie adresse du visiteur, déjà rétablie par config.middleware.AdresseReelleMiddleware.
    return request.META.get('REMOTE_ADDR', '')


# Anti-force brute sur la connexion à l'administration Django (<ADMIN_CHEMIN>login/).
# Garder la vue d'origine : recharger ce fichier (tests de ADMIN_CHEMIN) ne doit pas empiler la limite.
admin.site._login_sans_limite = getattr(admin.site, '_login_sans_limite', admin.site.login)
admin.site.login = ratelimit(key=_ip_client, rate='10/m', method='POST', block=True)(admin.site._login_sans_limite)


urlpatterns = [
    path('healthz/', healthz),
    path('reveil/', reveil),
    # Adresse de l'administration : ADMIN_CHEMIN (une adresse secrète en ligne, « admin/ » par défaut).
    # 2fa/ avant : sinon l'administration de Django prendrait cette adresse pour la sienne.
    path(f'{settings.ADMIN_CHEMIN}2fa/', deux_facteurs.verifier, name='deux-facteurs'),
    path(settings.ADMIN_CHEMIN, admin.site.urls),
    path('gestion/', include('juridique.gestion_urls')),
    path('api/auth/', include('authentification.urls')),    
    path('api/', include('juridique.urls')),
     path('api/documents/', include('documents.urls')),
    ] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)