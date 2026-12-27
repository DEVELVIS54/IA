"""Verrou anti-force brute sur la connexion (API et administration).

Force brute : essayer beaucoup de mots de passe jusqu'à trouver le bon. Deux seuils :

1. MAX_ECHECS (5) par COUPLE compte + adresse IP. L'attaquant est bloqué, mais pas la victime,
   qui se connecte depuis une autre adresse. Un seuil par compte seul permettait à n'importe
   qui de bloquer n'importe qui, administrateur compris, en se trompant exprès cinq fois.
2. MAX_ECHECS_COMPTE (50) par compte, toutes adresses confondues, contre une attaque répartie
   sur beaucoup d'adresses. Une adresse d'où le compte s'est déjà connecté y échappe : sans
   cela, un attaquant patient pourrait garder l'administrateur dehors.

Un essai est compté AVANT de vérifier le mot de passe : 40 essais envoyés en même temps
donnent 5 vérifications, pas 40. Un succès efface le compte. Un essai refusé n'est pas compté :
le blocage finit donc toujours DUREE_BLOCAGE secondes après avoir commencé.
Réinitialiser son mot de passe lève les deux blocages.

Tout passe par le cache Django. Emails et adresses IP n'y sont jamais en clair : les clés sont
des empreintes calculées avec SECRET_KEY.
"""
import time

from django.core.cache import cache
from django.utils.crypto import salted_hmac

MAX_ECHECS = 5                       # par compte et par adresse IP
MAX_ECHECS_COMPTE = 50               # par compte, toutes adresses confondues
DUREE_BLOCAGE = 15 * 60              # en secondes
FENETRE = 15 * 60                    # durée de vie d'un compteur
DUREE_ADRESSE_CONNUE = 30 * 24 * 3600


def empreinte(*morceaux):
    texte = '|'.join(str(m or '').strip().lower() for m in morceaux)
    # 'replace' : une moitié d'emoji isolée ne doit pas faire planter la connexion.
    return salted_hmac('fasox.antibruteforce', texte.encode('utf-8', 'replace'), algorithm='sha256').hexdigest()


def compter(cle, duree):
    """Ajoute 1 au compteur et renvoie sa valeur ; il disparaît `duree` secondes après sa création."""
    if cache.add(cle, 1, duree):
        return 1
    try:
        return cache.incr(cle)
    except ValueError:  # expiré entre les deux lignes
        cache.set(cle, 1, duree)
        return 1


def _cles(email, ip):
    """Clés du couple et du compte. Changer la « génération » les rend toutes introuvables."""
    generation = cache.get(f'login_generation:{empreinte(email)}', 0)
    return (f'login_couple:{empreinte(email, ip, generation)}',
            f'login_compte:{empreinte(email, generation)}')


def _cle_adresse_connue(email, ip):
    return f'login_connue:{empreinte(email, ip)}'


def _reste(cle):
    return max(0, int((cache.get(f'{cle}:blocage') or 0) - time.time()))


def _bloquer(cle):
    cache.set(f'{cle}:blocage', time.time() + DUREE_BLOCAGE, DUREE_BLOCAGE)


def demander_essai(email, ip):
    """À appeler avant de vérifier un mot de passe.

    Renvoie 0 si l'essai est permis (il est alors déjà compté), sinon les secondes d'attente.
    """
    couple, compte = _cles(email, ip)
    connue = cache.get(_cle_adresse_connue(email, ip))
    reste = _reste(couple) or (0 if connue else _reste(compte))
    if reste:
        return reste

    nombre = compter(couple, FENETRE)
    if nombre == MAX_ECHECS:
        _bloquer(couple)  # posé d'avance ; annulé si cet essai est le bon
    elif nombre > MAX_ECHECS:
        return DUREE_BLOCAGE

    total = compter(compte, FENETRE)
    if total == MAX_ECHECS_COMPTE:
        _bloquer(compte)
    elif total > MAX_ECHECS_COMPTE and not connue:
        return DUREE_BLOCAGE
    return 0


def essai_reussi(email, ip):
    """Le mot de passe était bon : efface l'essai et retient l'adresse comme connue."""
    couple, compte = _cles(email, ip)
    cache.delete_many([couple, f'{couple}:blocage'])
    try:
        # On ne retire que NOTRE essai : les échecs de l'attaquant restent comptés.
        if cache.decr(compte) == MAX_ECHECS_COMPTE - 1:
            cache.delete(f'{compte}:blocage')
    except ValueError:
        pass
    cache.set(_cle_adresse_connue(email, ip), 1, DUREE_ADRESSE_CONNUE)


def debloquer(email, ip):
    """Après une réinitialisation par email : lève tous les blocages du compte."""
    # Les anciennes clés expirent d'elles-mêmes avant que la génération ne revienne à 0.
    cache.set(f'login_generation:{empreinte(email)}', time.time(), FENETRE + DUREE_BLOCAGE)
    cache.set(_cle_adresse_connue(email, ip), 1, DUREE_ADRESSE_CONNUE)


def message_attente(secondes):
    minutes = max(1, round(secondes / 60))
    return (f"Trop de tentatives de connexion. Réessayez dans {minutes} minute(s), "
            "ou utilisez « Mot de passe oublié ».")
