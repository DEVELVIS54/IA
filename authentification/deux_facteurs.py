"""Double authentification des comptes staff par code email : administration et /gestion/.

Le mot de passe seul ne suffit plus. Après lui, il faut le code à 6 chiffres envoyé à
l'adresse email du compte. Un pirate qui a volé, deviné ou acheté le mot de passe de
l'administrateur reste dehors, sauf s'il a aussi sa boîte mail.

Fonctionnement :
- Connexion par la page de connexion de l'administration comme avant (avec le verrou anti-force brute).
- DeuxFacteursMiddleware : tant que la session n'a pas donné le code, toute page de
  l'administration ou de /gestion/ renvoie vers <administration>/2fa/.
- La page envoie un code (valable 10 min, une seule fois, pour ce compte et cette session).
  Au plus 3 emails par session et 10 par compte en 15 min : le quota Brevo reste pour les
  utilisateurs.
- 5 codes faux dans une session : déconnexion, il faut redonner le mot de passe. 10 codes faux
  en 15 minutes pour un compte, toutes sessions confondues : plus aucun essai pendant 15 min.
  Deviner un code sur un million en 5 essais : une chance sur 200 000 par mot de passe donné.
"""
import hashlib
import hmac
import secrets
import time
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth import logout
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect

from .antibruteforce import compter, securite
from .emails import _envoyer

CLE_OK = 'deux_facteurs_ok'               # pk du compte vérifié dans cette session
CLE_ECHECS = 'deux_facteurs_echecs'
CLE_CODE = 'deux_facteurs_code'           # (pk du compte, empreinte, expiration)
CLE_ENVOIS = 'deux_facteurs_envois'       # dates des emails envoyés dans cette session

ECHECS_SESSION = 5
ECHECS_COMPTE = 10
FENETRE = 15 * 60
VALIDITE_CODE = 10 * 60
ENVOIS_SESSION = 3
ENVOIS_COMPTE = 10


def _prefixe_admin():
    return '/' + settings.ADMIN_CHEMIN


def session_verifiee(request):
    """Vrai si cette session a donné le second facteur pour ce compte."""
    user = getattr(request, 'user', None)
    return bool(user and user.is_authenticated and request.session.get(CLE_OK) == user.pk)


class DeuxFacteursMiddleware:
    """À placer après AuthenticationMiddleware."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        admin = _prefixe_admin()
        libres = tuple(admin + p for p in ('login/', 'logout/', '2fa/', 'jsi18n/'))
        chemin = request.path
        if (chemin.startswith((admin, '/gestion/')) and not chemin.startswith(libres)
                and request.user.is_authenticated and request.user.is_staff
                and not session_verifiee(request)):
            return redirect(f"{reverse('deux-facteurs')}?{urlencode({'next': request.get_full_path()})}")
        return self.get_response(request)


def _suite(request):
    suite = request.POST.get('next') or request.GET.get('next') or ''
    if suite and url_has_allowed_host_and_scheme(suite, {request.get_host()}, request.is_secure()):
        return suite
    return reverse('admin:index')


def _empreinte(texte, sel=None):
    sel = sel or secrets.token_hex(8)
    return f'{sel}${hashlib.sha256((sel + texte).encode()).hexdigest()}'


def _meme_empreinte(texte, empreinte):
    sel, _, _ = empreinte.partition('$')
    return hmac.compare_digest(_empreinte(texte, sel), empreinte)


def _cle_echecs_compte(user):
    return f'deux_facteurs_echecs:{user.pk}'


def _cle_envois_compte(user):
    return f'deux_facteurs_envois:{user.pk}'


def _bloque(user):
    return (securite().get(_cle_echecs_compte(user)) or 0) >= ECHECS_COMPTE


def _code_valable(request, user):
    pk, _, expiration = request.session.get(CLE_CODE) or (None, '', 0)
    return pk == user.pk and time.time() < expiration


def _envoyer_code(request, user):
    """Envoie un nouveau code à l'adresse du compte. Faux si une limite d'envois est atteinte."""
    maintenant = time.time()
    envois = [t for t in request.session.get(CLE_ENVOIS, []) if t > maintenant - FENETRE]
    if len(envois) >= ENVOIS_SESSION or (securite().get(_cle_envois_compte(user)) or 0) >= ENVOIS_COMPTE:
        return False
    compter(_cle_envois_compte(user), FENETRE, securite())
    code = ''.join(secrets.choice('0123456789') for _ in range(6))
    request.session[CLE_CODE] = (user.pk, _empreinte(code), maintenant + VALIDITE_CODE)
    request.session[CLE_ENVOIS] = envois + [maintenant]
    return _envoyer(user, 'Code de connexion à l\'administration · FasoX IA', 'code_2fa',
                    {'code': code, 'minutes': VALIDITE_CODE // 60})


def _code_correct(request, user, saisi):
    pk, empreinte, expiration = request.session.get(CLE_CODE) or (None, '', 0)
    saisi = ''.join(c for c in (saisi or '') if c.isdigit())
    return (pk == user.pk and bool(empreinte) and time.time() < expiration
            and len(saisi) == 6 and _meme_empreinte(saisi, empreinte))


def _echec(request, user):
    """Compte un code faux. Renvoie la réponse à donner si la session doit s'arrêter, sinon None."""
    compter(_cle_echecs_compte(user), FENETRE, securite())
    echecs = request.session.get(CLE_ECHECS, 0) + 1
    request.session[CLE_ECHECS] = echecs
    if echecs >= ECHECS_SESSION:
        logout(request)  # vide aussi la session : il faut redonner le mot de passe
        return redirect(f"{reverse('admin:login')}?trop_de_codes=1")
    return None


def _reussite(request, user):
    request.session.cycle_key()  # nouvel identifiant de session après la preuve d'identité
    request.session[CLE_OK] = user.pk
    for cle in (CLE_ECHECS, CLE_CODE, CLE_ENVOIS):
        request.session.pop(cle, None)  # le code ne peut pas resservir


def _masquer(email):
    nom, _, domaine = email.partition('@')
    return f'{nom[:2]}{"•" * max(len(nom) - 2, 1)}@{domaine}'


@never_cache
@csrf_protect
def verifier(request):
    user = request.user
    if not (user.is_authenticated and user.is_staff and user.is_active):
        return redirect('admin:login')
    if session_verifiee(request):
        return redirect(_suite(request))

    def page(code=200, **contexte):
        return render(request, 'authentification/deux_facteurs.html',
                      {'suite': _suite(request), 'email': _masquer(user.email), **contexte}, status=code)

    if request.method != 'POST' or request.POST.get('action') == 'envoyer':
        if _code_valable(request, user) and request.method != 'POST':
            return page(info="Le code vous a déjà été envoyé.")
        if not _envoyer_code(request, user):
            return page(429, erreur="Trop d'emails demandés. Réessayez dans 15 minutes.")
        return page(info="Un code vient de vous être envoyé.")

    if _bloque(user):
        return page(429, erreur="Trop de codes faux pour ce compte. Réessayez dans 15 minutes.")
    if _code_correct(request, user, request.POST.get('code')):
        _reussite(request, user)
        return redirect(_suite(request))
    return _echec(request, user) or page(400, erreur="Code incorrect ou expiré.")
