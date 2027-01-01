"""Double authentification des utilisateurs de l'appli : code envoyé par email à la connexion.

1. POST /api/auth/connexion/ {email, password, appareil?}
   - Mot de passe correct et appareil déjà reconnu (jeton « appareil » de moins de 30 jours) :
     jetons de connexion tout de suite, comme avant.
   - Sinon : un code à 6 chiffres part par email et la réponse est
     {code_requis: true, defi: "...", email: "aw•••@gmail.com"}, sans aucun jeton.
2. POST /api/auth/connexion/code/ {defi, code, se_souvenir?} -> jetons (+ jeton « appareil »).
3. POST /api/auth/connexion/code/renvoyer/ {defi} -> nouveau code.

Pourquoi « se souvenir de l'appareil » : le quota gratuit de Brevo (300 emails par jour) ne
suffirait pas si chaque connexion envoyait un email. Un pirate qui a le mot de passe n'a pas ce
jeton, il ne se trouve que sur les appareils où le vrai propriétaire a déjà donné un code. Il ne
vaut plus rien après un changement de mot de passe.

Défenses :
- Le défi est un identifiant aléatoire (192 bits) ; le code n'est gardé qu'en empreinte, 10 min.
- 5 codes faux par défi : le défi est effacé, il faut redonner le mot de passe.
- 10 codes faux par compte en 15 min, toutes adresses IP confondues : le compte n'accepte plus de
  code pendant 15 min (contre le pirate qui relance des défis depuis mille adresses).
- 3 envois par défi, 6 par compte et par heure, et un plafond pour tout le site.
"""
import hashlib
import hmac
import secrets

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import update_last_login
from django.core import signing

from .antibruteforce import compter, securite
from .emails import _envoyer

User = get_user_model()

VALIDITE_CODE = 10 * 60
DUREE_APPAREIL = 30 * 24 * 3600
ESSAIS_PAR_DEFI = 5
ECHECS_COMPTE = 10
FENETRE_ECHECS = 15 * 60
ENVOIS_PAR_DEFI = 3
ENVOIS_COMPTE_HEURE = 6
SEL_APPAREIL = 'fasox.connexion.appareil'


class EnvoiImpossible(Exception):
    """Aucun code n'a pu partir (limite atteinte ou service d'email en panne)."""


def actif():
    return getattr(settings, 'CODE_CONNEXION_ACTIF', True)


def _marque_mot_de_passe(user):
    # Change avec le mot de passe : les appareils reconnus avant un changement ne le sont plus.
    return hashlib.sha256(f'{user.pk}:{user.password}'.encode()).hexdigest()[:16]


def jeton_appareil(user):
    return signing.dumps({'u': user.pk, 'm': _marque_mot_de_passe(user)}, salt=SEL_APPAREIL, compress=True)


def appareil_reconnu(user, jeton):
    if not jeton or not isinstance(jeton, str) or len(jeton) > 500:
        return False
    try:
        donnees = signing.loads(jeton, salt=SEL_APPAREIL, max_age=DUREE_APPAREIL)
    except signing.BadSignature:  # comprend SignatureExpired
        return False
    return (isinstance(donnees, dict) and donnees.get('u') == user.pk
            and hmac.compare_digest(str(donnees.get('m', '')), _marque_mot_de_passe(user)))


def _empreinte(code, sel):
    return hashlib.sha256(f'{sel}:{code}'.encode()).hexdigest()


def masquer(email):
    nom, _, domaine = email.partition('@')
    return f'{nom[:2]}{"•" * max(len(nom) - 2, 1)}@{domaine}'


def _cle(defi):
    return f'code_connexion:{defi}'


def _bloque(user):
    return (securite().get(f'code_connexion_echecs:{user.pk}') or 0) >= ECHECS_COMPTE


def _envoyer_code(user, defi, envois):
    """Nouveau code pour ce défi. Lève EnvoiImpossible si une limite est atteinte ou si l'email rate."""
    if envois > ENVOIS_PAR_DEFI:
        raise EnvoiImpossible("Trop de codes demandés. Reconnectez-vous dans quelques minutes.")
    if compter(f'code_connexion_envois:{user.pk}', 3600, securite()) > ENVOIS_COMPTE_HEURE:
        raise EnvoiImpossible("Trop de codes demandés pour ce compte. Réessayez dans une heure.")
    # Plafond de tout le site (robot qui change d'adresse IP et essaie des comptes volés) : garde
    # de la place dans le quota Brevo pour les liens d'inscription et de mot de passe oublié.
    if compter('code_connexion_site', 24 * 3600, securite()) > settings.CODE_CONNEXION_EMAILS_SITE_JOUR:
        raise EnvoiImpossible("Connexion momentanément impossible depuis un nouvel appareil. Réessayez demain.")
    code = ''.join(secrets.choice('0123456789') for _ in range(6))
    sel = secrets.token_hex(8)
    securite().set(_cle(defi), {'u': user.pk, 'sel': sel, 'h': _empreinte(code, sel), 'envois': envois},
                   VALIDITE_CODE)
    if not _envoyer(user, f'Votre code de connexion : {code} · FasoX IA', 'code_connexion',
                    {'code': code, 'minutes': VALIDITE_CODE // 60}):
        securite().delete(_cle(defi))
        raise EnvoiImpossible("L'email du code n'a pas pu partir. Réessayez dans quelques minutes.")


def lancer_defi(user):
    """Mot de passe correct, appareil inconnu : envoie un code et renvoie la réponse à donner."""
    defi = secrets.token_urlsafe(24)
    _envoyer_code(user, defi, 1)
    return {'code_requis': True, 'defi': defi, 'email': masquer(user.email),
            'detail': f"Un code de connexion vient d'être envoyé à {masquer(user.email)}."}


def renvoyer(defi):
    entree = securite().get(_cle(defi)) if isinstance(defi, str) and defi else None
    if not entree:
        raise EnvoiImpossible("Ce code a expiré. Reconnectez-vous.")
    user = User.objects.filter(pk=entree['u'], is_active=True).first()
    if not user:
        raise EnvoiImpossible("Ce code a expiré. Reconnectez-vous.")
    _envoyer_code(user, defi, entree['envois'] + 1)


class CodeRefuse(Exception):
    def __init__(self, message, code_http=400):
        super().__init__(message)
        self.message, self.code_http = message, code_http


def valider(defi, code):
    """Renvoie l'utilisateur si le code est bon (le défi est alors effacé), sinon lève CodeRefuse."""
    expire = CodeRefuse("Ce code a expiré. Reconnectez-vous pour en recevoir un nouveau.")
    entree = securite().get(_cle(defi)) if isinstance(defi, str) and defi else None
    if not entree:
        raise expire
    user = User.objects.filter(pk=entree['u'], is_active=True).first()
    if not user:
        raise expire
    if _bloque(user):
        raise CodeRefuse("Trop de codes faux pour ce compte. Réessayez dans 15 minutes.", 429)
    saisi = ''.join(c for c in str(code or '') if c.isdigit())
    if len(saisi) == 6 and hmac.compare_digest(_empreinte(saisi, entree['sel']), entree['h']):
        # Une seule utilisation : si deux envois arrivent ensemble, un seul efface vraiment le défi.
        if not securite().delete(_cle(defi)):
            raise expire
        update_last_login(None, user)
        return user
    compter(f'code_connexion_echecs:{user.pk}', FENETRE_ECHECS, securite())
    if compter(f'code_connexion_essais:{defi}', VALIDITE_CODE, securite()) >= ESSAIS_PAR_DEFI:
        securite().delete(_cle(defi))
        raise CodeRefuse("Trop de codes faux. Reconnectez-vous pour recevoir un nouveau code.")
    raise CodeRefuse("Code incorrect.")
