"""Double authentification des comptes staff : /admin/ et /gestion/.

Le mot de passe seul ne suffit plus. Après lui, il faut le code à 6 chiffres de l'appli du
téléphone (totp.py), ou un code de secours. Un pirate qui a volé, deviné ou acheté le mot de
passe de l'administrateur reste dehors.

Fonctionnement :
- Connexion par /admin/login/ comme avant (avec le verrou anti-force brute).
- DeuxFacteursMiddleware : tant que la session n'a pas donné de code, toute page de /admin/
  ou /gestion/ renvoie vers /admin/2fa/ (ou vers /admin/2fa/activer/ la première fois).
- Activation : QR code à scanner, plus un code envoyé par email. Sans ce code email, un pirate
  qui connaît le mot de passe pourrait activer la double authentification avec SON téléphone
  avant le vrai propriétaire.
- 5 codes faux dans une session : déconnexion, il faut redonner le mot de passe. 10 codes faux
  en 15 minutes pour un compte, toutes sessions confondues : plus aucun essai pendant 15 min.
- Téléphone perdu : un des 10 codes de secours donnés à l'activation. Codes de secours perdus
  aussi : voir creer_admin (DJANGO_SUPERUSER_2FA_REINITIALISER).
"""
import hashlib
import hmac
import secrets
import time
from urllib.parse import urlencode

from django.contrib.auth import logout
from django.db import transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect

from . import totp
from .antibruteforce import compter, securite
from .emails import _envoyer
from .models import DeuxFacteurs

CLE_OK = 'deux_facteurs_ok'               # pk du compte vérifié dans cette session
CLE_ECHECS = 'deux_facteurs_echecs'
CLE_SECRET = 'deux_facteurs_secret_provisoire'
CLE_CODE_EMAIL = 'deux_facteurs_code_email'  # (empreinte, expiration)
CLE_ENVOIS = 'deux_facteurs_envois'         # dates des emails envoyés

PROTEGES = ('/admin/', '/gestion/')
LIBRES = ('/admin/login/', '/admin/logout/', '/admin/2fa/', '/admin/jsi18n/')
ECHECS_SESSION = 5
ECHECS_COMPTE = 10
FENETRE = 15 * 60
VALIDITE_CODE_EMAIL = 10 * 60
ENVOIS_MAX = 3                             # emails par session et par FENETRE
NOMBRE_CODES_SECOURS = 10


def session_verifiee(request):
    """Vrai si cette session a donné le second facteur pour ce compte."""
    user = getattr(request, 'user', None)
    return bool(user and user.is_authenticated and request.session.get(CLE_OK) == user.pk)


class DeuxFacteursMiddleware:
    """À placer après AuthenticationMiddleware."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        chemin = request.path
        if (chemin.startswith(PROTEGES) and not chemin.startswith(LIBRES)
                and request.user.is_authenticated and request.user.is_staff
                and not session_verifiee(request)):
            page = 'deux-facteurs' if _active(request.user) else 'deux-facteurs-activer'
            return redirect(f'{reverse(page)}?{urlencode({"next": request.get_full_path()})}')
        return self.get_response(request)


def _active(user):
    return DeuxFacteurs.objects.filter(utilisateur=user).exists()


def _suite(request):
    suite = request.POST.get('next') or request.GET.get('next') or ''
    if suite and url_has_allowed_host_and_scheme(suite, {request.get_host()}, request.is_secure()):
        return suite
    return reverse('admin:index')


def _page(request, mode, code=200, **contexte):
    return render(request, 'authentification/deux_facteurs.html',
                  {'mode': mode, 'suite': _suite(request), **contexte}, status=code)


def _empreinte(texte, sel=None):
    sel = sel or secrets.token_hex(8)
    return f'{sel}${hashlib.sha256((sel + texte).encode()).hexdigest()}'


def _meme_empreinte(texte, empreinte):
    sel, _, _ = empreinte.partition('$')
    return hmac.compare_digest(_empreinte(texte, sel), empreinte)


def _normaliser_secours(texte):
    return ''.join(c for c in (texte or '').upper() if c.isalnum())


def nouveaux_codes_secours():
    """10 codes « XXXXX-XXXXX » (50 bits chacun) et leurs empreintes, seules gardées en base."""
    alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'  # sans 0/O ni 1/I : faciles à recopier
    codes = []
    for _ in range(NOMBRE_CODES_SECOURS):
        brut = ''.join(secrets.choice(alphabet) for _ in range(10))
        codes.append(f'{brut[:5]}-{brut[5:]}')
    return codes, [_empreinte(c.replace('-', '')) for c in codes]


def _cle_compte(user):
    return f'deux_facteurs_echecs:{user.pk}'


def _bloque(user):
    return (securite().get(_cle_compte(user)) or 0) >= ECHECS_COMPTE


def _echec(request, user):
    """Compte un code faux. Renvoie la réponse à donner si la session doit s'arrêter, sinon None."""
    compter(_cle_compte(user), FENETRE, securite())
    echecs = request.session.get(CLE_ECHECS, 0) + 1
    request.session[CLE_ECHECS] = echecs
    if echecs >= ECHECS_SESSION:
        logout(request)  # vide aussi la session : il faut redonner le mot de passe
        return redirect(f"{reverse('admin:login')}?trop_de_codes=1")
    return None


def _reussite(request, user):
    request.session.cycle_key()  # nouvel identifiant de session après la preuve d'identité
    request.session[CLE_OK] = user.pk
    for cle in (CLE_ECHECS, CLE_SECRET, CLE_CODE_EMAIL, CLE_ENVOIS):
        request.session.pop(cle, None)


def _accepter_code(deux_facteurs, saisi):
    """Code de l'appli (jamais deux fois le même) ou code de secours (effacé après usage)."""
    pas = totp.pas_valide(deux_facteurs.secret, saisi)
    if pas is not None:
        # Une seule requête : deux envois simultanés du même code ne passent pas tous les deux.
        return DeuxFacteurs.objects.filter(pk=deux_facteurs.pk, dernier_pas__lt=pas).update(dernier_pas=pas) == 1
    normal = _normaliser_secours(saisi)
    if len(normal) != 10:
        return False
    with transaction.atomic():
        df = DeuxFacteurs.objects.select_for_update().get(pk=deux_facteurs.pk)
        for empreinte in df.codes_secours:
            if _meme_empreinte(normal, empreinte):
                df.codes_secours = [e for e in df.codes_secours if e != empreinte]
                df.save(update_fields=['codes_secours'])
                return True
    return False


def _staff_connecte(vue):
    def enveloppe(request, *args, **kwargs):
        if not (request.user.is_authenticated and request.user.is_staff and request.user.is_active):
            return redirect('admin:login')
        return vue(request, *args, **kwargs)
    return enveloppe


@never_cache
@csrf_protect
@_staff_connecte
def verifier(request):
    user = request.user
    deux_facteurs = DeuxFacteurs.objects.filter(utilisateur=user).first()
    if not deux_facteurs:
        return redirect(f"{reverse('deux-facteurs-activer')}?{urlencode({'next': _suite(request)})}")
    if session_verifiee(request):
        return redirect(_suite(request))
    if request.method != 'POST':
        return _page(request, 'verifier', restants=len(deux_facteurs.codes_secours))
    if _bloque(user):
        return _page(request, 'verifier', 429, erreur="Trop de codes faux pour ce compte. Réessayez dans 15 minutes.")
    if _accepter_code(deux_facteurs, request.POST.get('code')):
        _reussite(request, user)
        return redirect(_suite(request))
    return _echec(request, user) or _page(
        request, 'verifier', 400, erreur="Code incorrect ou déjà utilisé.",
        restants=len(deux_facteurs.codes_secours))


def _envoyer_code_email(request, user):
    """Envoie un code à 6 chiffres à l'adresse du compte. Faux si la limite d'envois est atteinte."""
    maintenant = time.time()
    envois = [t for t in request.session.get(CLE_ENVOIS, []) if t > maintenant - FENETRE]
    if len(envois) >= ENVOIS_MAX:
        return False
    code = ''.join(secrets.choice('0123456789') for _ in range(6))
    request.session[CLE_CODE_EMAIL] = (_empreinte(code), maintenant + VALIDITE_CODE_EMAIL)
    request.session[CLE_ENVOIS] = envois + [maintenant]
    return _envoyer(user, 'Code d\'activation de la double authentification · FasoX IA', 'code_2fa',
                    {'code': code, 'minutes': VALIDITE_CODE_EMAIL // 60})


def _code_email_correct(request, saisi):
    empreinte, expiration = request.session.get(CLE_CODE_EMAIL) or ('', 0)
    saisi = ''.join(c for c in (saisi or '') if c.isdigit())
    return bool(empreinte) and time.time() < expiration and _meme_empreinte(saisi, empreinte)


@never_cache
@csrf_protect
@_staff_connecte
def activer(request):
    user = request.user
    if _active(user):
        return redirect(f"{reverse('deux-facteurs')}?{urlencode({'next': _suite(request)})}")
    secret = request.session.get(CLE_SECRET)
    if not secret:
        secret = request.session[CLE_SECRET] = totp.nouveau_secret()

    def page(code=200, **contexte):
        adresse = totp.adresse_appli(secret, user.email)
        groupes = ' '.join(secret[i:i + 4] for i in range(0, len(secret), 4))
        return _page(request, 'activer', code, qr=totp.qr_svg(adresse), secret=groupes,
                     email=user.email, **contexte)

    if request.method != 'POST' or request.POST.get('action') == 'envoyer':
        if CLE_CODE_EMAIL not in request.session or request.method == 'POST':
            if not _envoyer_code_email(request, user):
                return page(429, erreur="Trop d'emails demandés. Réessayez dans 15 minutes.")
        return page(info=f"Un code vient d'être envoyé à {user.email}.")

    if _bloque(user):
        return page(429, erreur="Trop de codes faux pour ce compte. Réessayez dans 15 minutes.")
    email_ok = _code_email_correct(request, request.POST.get('code_email'))
    pas = totp.pas_valide(secret, request.POST.get('code_appli'))
    if not (email_ok and pas is not None):
        message = ("Le code reçu par email est faux ou a expiré." if not email_ok
                   else "Le code de l'appli est faux : vérifiez l'heure du téléphone, puis réessayez.")
        return _echec(request, user) or page(400, erreur=message)

    codes, empreintes = nouveaux_codes_secours()
    # dernier_pas : le code qui vient de servir ne pourra pas servir une seconde fois.
    DeuxFacteurs.objects.create(utilisateur=user, secret=secret, dernier_pas=pas, codes_secours=empreintes)
    _reussite(request, user)
    return _page(request, 'codes_secours', codes=codes)
