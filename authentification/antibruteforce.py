"""Verrou anti-force brute sur la connexion (API et administration).

Force brute : essayer beaucoup de mots de passe jusqu'à trouver le bon. Deux seuils :

1. MAX_ECHECS (5) par COUPLE compte + adresse IP. L'attaquant est bloqué, mais pas la victime,
   qui se connecte depuis une autre adresse. Un seuil par compte seul permettait à n'importe
   qui de bloquer n'importe qui, administrateur compris, en se trompant exprès cinq fois.
2. MAX_ECHECS_COMPTE (50) par compte, toutes adresses confondues, contre une attaque répartie
   sur beaucoup d'adresses. Une adresse d'où le compte s'est déjà connecté y échappe : sans
   cela, un attaquant patient pourrait garder l'administrateur dehors.

3. MAX_ECHECS_JOUR_COMPTE (100) par compte sur 24 heures. Un attaquant qui change d'adresse IP
   à chaque essai obtenait 50 essais toutes les 15 minutes, soit 4 800 par jour sur un même
   compte ; il n'en a plus que 100. Une adresse connue y échappe aussi.
4. MODE DÉFENSE, pour tout le site : au-delà de SEUIL_ATTAQUE échecs en 10 minutes, tous comptes
   confondus, quelqu'un essaie des listes d'emails et de mots de passe volés ailleurs
   (« credential stuffing »), un ou deux essais par compte, depuis des milliers d'adresses.
   Aucun seuil par compte ni par adresse ne le voit. Pendant ce mode, seule une adresse d'où
   le compte s'est déjà connecté peut se connecter ; les autres passent par « Mot de passe
   oublié », qui marque leur adresse comme connue. Les essais refusés restent comptés : le
   mode dure tant que l'attaque dure.

Un essai est compté AVANT de vérifier le mot de passe : 40 essais envoyés en même temps
donnent 5 vérifications, pas 40. Un succès efface le compte. Un essai refusé n'est pas compté :
le blocage finit donc toujours DUREE_BLOCAGE secondes après avoir commencé.
Réinitialiser son mot de passe lève les deux blocages.

Tout passe par le cache Django. Emails et adresses IP n'y sont jamais en clair : les clés sont
des empreintes calculées avec SECRET_KEY.
"""
import time

from django.conf import settings
from django.core.cache import cache, caches
from django.utils.crypto import salted_hmac

MAX_ECHECS = 5                       # par compte et par adresse IP
MAX_ECHECS_COMPTE = 50               # par compte, toutes adresses confondues
DUREE_BLOCAGE = 15 * 60              # en secondes
FENETRE = 15 * 60                    # durée de vie d'un compteur
DUREE_ADRESSE_CONNUE = 30 * 24 * 3600
MAX_ECHECS_JOUR_COMPTE = 100         # par compte sur 24 heures, toutes adresses confondues
JOUR = 24 * 3600
SEUIL_ATTAQUE = 100                  # échecs sur tout le site en FENETRE_SITE secondes
FENETRE_SITE = 10 * 60
CLE_SITE = 'login_site:echecs'


def empreinte(*morceaux):
    texte = '|'.join(str(m or '').strip().lower() for m in morceaux)
    # 'replace' : une moitié d'emoji isolée ne doit pas faire planter la connexion.
    return salted_hmac('fasox.antibruteforce', texte.encode('utf-8', 'replace'), algorithm='sha256').hexdigest()


def securite():
    """Cache réservé aux verrous de connexion (alias « securite » de settings.CACHES).

    Un cache plein efface des entrées pour faire de la place. Un robot qui change d'adresse IP
    à chaque demande crée une entrée par adresse dans les compteurs ordinaires : il pouvait
    ainsi remplir le cache exprès, et faire effacer les blocages et les adresses connues.
    Ces clés vivent donc à part, là où ces compteurs ne vont jamais.
    """
    return caches['securite'] if 'securite' in settings.CACHES else cache


def compter(cle, duree, backend=None):
    """Ajoute 1 au compteur et renvoie sa valeur ; il disparaît `duree` secondes après sa création."""
    backend = backend or cache
    if backend.add(cle, 1, duree):
        return 1
    try:
        return backend.incr(cle)
    except ValueError:  # expiré entre les deux lignes
        backend.set(cle, 1, duree)
        return 1


def _cles(email, ip):
    """Clés du couple et du compte. Changer la « génération » les rend toutes introuvables."""
    generation = securite().get(f'login_generation:{empreinte(email)}', 0)
    return (f'login_couple:{empreinte(email, ip, generation)}',
            f'login_compte:{empreinte(email, generation)}',
            f'login_jour:{empreinte(email, generation)}')


def site_attaque():
    """Vrai si le site subit en ce moment une vague d'échecs de connexion (mode défense)."""
    return (securite().get(CLE_SITE) or 0) >= SEUIL_ATTAQUE


def _cle_adresse_connue(email, ip):
    return f'login_connue:{empreinte(email, ip)}'


def _reste(cle):
    return max(0, int((securite().get(f'{cle}:blocage') or 0) - time.time()))


def _bloquer(cle):
    securite().set(f'{cle}:blocage', time.time() + DUREE_BLOCAGE, DUREE_BLOCAGE)


def demander_essai(email, ip):
    """À appeler avant de vérifier un mot de passe.

    Renvoie 0 si l'essai est permis (il est alors déjà compté), sinon les secondes d'attente.
    """
    couple, compte, jour = _cles(email, ip)
    connue = securite().get(_cle_adresse_connue(email, ip))
    reste = _reste(couple) or (0 if connue else (_reste(compte) or _reste(jour)))
    if reste:
        return reste

    if not connue and site_attaque():
        compter(CLE_SITE, FENETRE_SITE, securite())  # l'attaque continue : le mode défense aussi
        return FENETRE_SITE

    compter(CLE_SITE, FENETRE_SITE, securite())
    if compter(jour, JOUR, securite()) == MAX_ECHECS_JOUR_COMPTE:
        securite().set(f'{jour}:blocage', time.time() + JOUR, JOUR)

    nombre = compter(couple, FENETRE, securite())
    if nombre == MAX_ECHECS:
        _bloquer(couple)  # posé d'avance ; annulé si cet essai est le bon
    elif nombre > MAX_ECHECS:
        return DUREE_BLOCAGE

    total = compter(compte, FENETRE, securite())
    if total == MAX_ECHECS_COMPTE:
        _bloquer(compte)
    elif total > MAX_ECHECS_COMPTE and not connue:
        return DUREE_BLOCAGE
    return 0


def essai_reussi(email, ip):
    """Le mot de passe était bon : efface l'essai et retient l'adresse comme connue."""
    couple, compte, jour = _cles(email, ip)
    securite().delete_many([couple, f'{couple}:blocage'])
    # On ne retire que NOTRE essai : les échecs de l'attaquant restent comptés.
    for cle, maximum in ((compte, MAX_ECHECS_COMPTE), (jour, MAX_ECHECS_JOUR_COMPTE), (CLE_SITE, None)):
        try:
            if securite().decr(cle) == (maximum or 0) - 1:
                securite().delete(f'{cle}:blocage')
        except ValueError:
            pass
    securite().set(_cle_adresse_connue(email, ip), 1, DUREE_ADRESSE_CONNUE)


def marquer_adresse_connue(email, ip):
    """Le propriétaire du compte a prouvé son identité depuis cette adresse (lien reçu par email)."""
    securite().set(_cle_adresse_connue(email, ip), 1, DUREE_ADRESSE_CONNUE)


def debloquer(email, ip):
    """Après une réinitialisation par email : lève tous les blocages du compte."""
    # Les anciennes clés expirent d'elles-mêmes avant que la génération ne revienne à 0.
    securite().set(f'login_generation:{empreinte(email)}', time.time(), FENETRE + DUREE_BLOCAGE)
    securite().set(_cle_adresse_connue(email, ip), 1, DUREE_ADRESSE_CONNUE)


def message_attente(secondes):
    minutes = max(1, round(secondes / 60))
    return (f"Trop de tentatives de connexion. Réessayez dans {minutes} minute(s), "
            "ou utilisez « Mot de passe oublié ».")
