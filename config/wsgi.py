"""
WSGI config for config project.

It exposes the WSGI callable as a module-level variable named ``application``.

For more information on this file, see
https://docs.djangoproject.com/en/5.2/howto/deployment/wsgi/
"""

import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

application = get_wsgi_application()

# Charge le modèle d'embedding dès le démarrage du serveur (environ 4 s), et non à la
# première question d'un utilisateur. Seulement en hébergement (EMBEDDING_BACKEND défini).
if os.environ.get('EMBEDDING_BACKEND'):
    from juridique.services.embedding_service import get_model
    get_model()
