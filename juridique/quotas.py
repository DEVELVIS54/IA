"""Quotas d'appels à l'IA : par utilisateur et par heure, par utilisateur et par jour, et pour
tout le site par jour.

On compte juste avant ce qui coûte (l'appel à l'IA), et non à l'entrée de la vue : une
question vide ou un fichier refusé ne doit pas consommer le quota de l'utilisateur.
Si l'IA est en panne et n'a rien répondu, l'essai est rendu : ce n'est pas à lui de payer.

Le plafond du site arrête l'attaque « denial of wallet » : un robot crée des centaines de
comptes, depuis autant d'adresses IP, et pose des questions jusqu'à vider le quota de la clé
Groq. Sans lui, plus personne n'aurait de réponse jusqu'au lendemain, ou la facture exploserait.
"""
from decouple import config
from django.core.cache import cache
from django_ratelimit.exceptions import Ratelimited

from authentification import antibruteforce

HEURE = 3600
JOUR = 24 * HEURE


class QuotaJourAtteint(Ratelimited):
    message = "Vous avez atteint la limite pour aujourd'hui. Réessayez demain."


class QuotaSiteAtteint(Ratelimited):
    message = ("FasoX IA a reçu beaucoup de demandes aujourd'hui et a atteint sa limite. "
               "Réessayez demain.")


class Quota:
    def __init__(self, nom, par_heure, par_jour, site_par_jour):
        self.nom = nom
        self.limites = (
            (f'quota:{nom}:{{pk}}', HEURE, par_heure, Ratelimited),
            (f'quota_jour:{nom}:{{pk}}', JOUR, par_jour, QuotaJourAtteint),
            (f'quota_site:{nom}', JOUR, site_par_jour, QuotaSiteAtteint),
        )


# Valeurs du site réglables dans Render (Environment), sans changer le code.
QUESTIONS = Quota('questions_ia', 30, 150,          # commun à /ask/ et /ask/stream/
                  config('QUOTA_SITE_QUESTIONS_JOUR', default=3000, cast=int))
ANALYSES = Quota('analyses_pdf', 10, 30,
                 config('QUOTA_SITE_ANALYSES_JOUR', default=300, cast=int))
# Tous les envois de fichiers, même refusés : les recevoir et les lire occupe le serveur.
ENVOIS = Quota('envois_pdf', 40, 120,
               config('QUOTA_SITE_ENVOIS_JOUR', default=1500, cast=int))


def compter(request, quota):
    """Compte un usage, ou lève Ratelimited (ou une de ses sortes) si une limite est dépassée.

    Renvoie les compteurs utilisés, à donner à rendre() si l'IA tombe en panne.
    """
    comptes = []
    for modele, duree, maximum, erreur in quota.limites:
        cle = modele.format(pk=request.user.pk)
        comptes.append(cle)
        if antibruteforce.compter(cle, duree) > maximum:
            rendre(comptes)  # une demande refusée n'est pas un usage
            raise erreur()
    return comptes


def rendre(cles):
    for cle in [cles] if isinstance(cles, str) else cles:
        try:
            cache.decr(cle)
        except ValueError:  # la période est passée : le compteur est déjà reparti de zéro
            pass
