# juridique/services/client_ia.py
"""Accès à l'IA (Groq) : un seul client, un délai maximum et un nombre d'appels limité.

Le serveur gratuit n'a que quelques guichets (threads). Une réponse en cours d'écriture en
occupe un : sans limite, quelques réponses lentes empêchent tout le site de répondre.
"""
import functools
import threading
from contextlib import contextmanager

import httpx
from django.conf import settings
from openai import OpenAI

DELAI = httpx.Timeout(45, connect=5)  # secondes sans rien recevoir ; 600 par défaut
# Garder ce nombre sous celui des threads de gunicorn : la différence reste libre pour la
# connexion, les listes et la sonde de santé.
APPELS_MAX = getattr(settings, 'IA_APPELS_MAX', 15)

_places = threading.BoundedSemaphore(APPELS_MAX)


class IAOccupee(Exception):
    """Toutes les places sont prises : on le dit tout de suite au lieu de faire attendre."""
    message = 'Beaucoup de questions arrivent en même temps. Réessayez dans un instant.'


@functools.lru_cache(maxsize=1)
def get_client():
    """Client partagé par toutes les demandes (il est prévu pour servir plusieurs threads).

    Le recréer à chaque question rechargeait les certificats et rouvrait une connexion.
    """
    return OpenAI(
        api_key=settings.GROQ_API_KEY,
        base_url="https://api.groq.com/openai/v1",
        timeout=DELAI,
        max_retries=1,
    )


@contextmanager
def place_ia():
    """Réserve une place pour un appel à l'IA. La place est toujours rendue, même en cas
    d'erreur ou si l'utilisateur quitte la page."""
    if not _places.acquire(blocking=False):
        raise IAOccupee
    try:
        yield
    finally:
        _places.release()
