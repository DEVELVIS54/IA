"""Quotas d'appels à l'IA, comptés par utilisateur et par heure.

On compte juste avant ce qui coûte (l'appel à l'IA), et non à l'entrée de la vue : une
question vide ou un fichier refusé ne doit pas consommer le quota de l'utilisateur.
Si l'IA est en panne et n'a rien répondu, l'essai est rendu : ce n'est pas à lui de payer.
"""
from django.core.cache import cache
from django_ratelimit.exceptions import Ratelimited

from authentification import antibruteforce

HEURE = 3600
QUESTIONS = ('questions_ia', 30)     # commun à /ask/ et /ask/stream/
ANALYSES = ('analyses_pdf', 10)
# Tous les envois de fichiers, même refusés : les recevoir et les lire occupe le serveur.
ENVOIS = ('envois_pdf', 40)


def compter(request, quota):
    """Compte un usage, ou lève Ratelimited si la limite est dépassée.

    Renvoie le compteur utilisé, à donner à rendre() si l'IA tombe en panne.
    """
    nom, maximum = quota
    cle = f'quota:{nom}:{request.user.pk}'
    if antibruteforce.compter(cle, HEURE) > maximum:
        rendre(cle)  # une demande refusée n'est pas un usage
        raise Ratelimited()
    return cle


def rendre(cle):
    try:
        cache.decr(cle)
    except ValueError:  # l'heure est passée : le compteur est déjà reparti de zéro
        pass
