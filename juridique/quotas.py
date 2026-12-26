# juridique/quotas.py
"""Quotas d'appels à l'IA, comptés par utilisateur et par heure.

On compte juste avant ce qui coûte (l'appel à l'IA), et non à l'entrée de la vue : une
question vide ou un fichier refusé ne doit pas consommer le quota de l'utilisateur.
"""
from django_ratelimit.core import is_ratelimited
from django_ratelimit.exceptions import Ratelimited

QUESTIONS = ('questions_ia', '30/h')     # commun à /ask/ et /ask/stream/
ANALYSES = ('analyses_pdf', '10/h')
# Tous les envois de fichiers, même refusés : les recevoir et les lire occupe le serveur.
ENVOIS = ('envois_pdf', '40/h')


def compter(request, quota):
    """Compte un usage, ou lève Ratelimited si la limite est dépassée."""
    groupe, limite = quota
    if is_ratelimited(request, group=groupe, key='user', rate=limite, increment=True):
        raise Ratelimited()
