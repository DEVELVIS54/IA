"""Verrou anti-force brute, par compte.

Le throttle DRF (scope « login », voir settings) limite déjà les connexions PAR
ADRESSE IP : 5 par minute. Cela gêne un attaquant isolé mais ne protège pas un
compte précis visé depuis beaucoup d'adresses différentes (attaque distribuée).

Ce module complète la défense en comptant les échecs PAR ADRESSE EMAIL : après
MAX_ECHECS mots de passe faux, le compte est bloqué DUREE_BLOCAGE secondes, quelle
que soit l'IP. Le compteur se remet à zéro dès qu'une connexion réussit.

Le comptage passe par le cache Django (Redis en Docker ; table « fasox_cache » en
base sur l'hébergement gratuit). L'email n'est jamais stocké en clair : la clé est
une empreinte SHA-256.
"""
import hashlib
import time

from django.core.cache import cache

MAX_ECHECS = 5            # tentatives ratées tolérées avant blocage
DUREE_BLOCAGE = 15 * 60   # durée du blocage, en secondes (15 minutes)
FENETRE = 15 * 60         # un échec isolé expire après ce délai sans nouvel essai


def _empreinte(email):
    return hashlib.sha256((email or '').strip().lower().encode('utf-8')).hexdigest()


def _cle_compteur(email):
    return f'login_echecs:{_empreinte(email)}'


def _cle_blocage(email):
    return f'login_blocage:{_empreinte(email)}'


def secondes_restantes(email):
    """Renvoie 0 si le compte n'est pas bloqué, sinon les secondes avant déblocage."""
    jusqu_a = cache.get(_cle_blocage(email))
    if not jusqu_a:
        return 0
    return max(0, int(jusqu_a - time.time()))


def enregistrer_echec(email):
    """À appeler après chaque identifiant refusé. Pose le blocage à la MAX_ECHECS-ième fois."""
    cle = _cle_compteur(email)
    try:
        nombre = cache.incr(cle)
    except ValueError:
        # Clé absente (premier échec, ou expirée) : on (re)démarre le compteur.
        cache.set(cle, 1, FENETRE)
        nombre = 1
    if nombre >= MAX_ECHECS:
        cache.set(_cle_blocage(email), time.time() + DUREE_BLOCAGE, DUREE_BLOCAGE)
        cache.delete(cle)


def reinitialiser(email):
    """À appeler après une connexion réussie : efface le compteur et tout blocage."""
    cache.delete(_cle_compteur(email))
    cache.delete(_cle_blocage(email))
