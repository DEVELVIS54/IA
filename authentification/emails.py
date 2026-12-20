"""Composition et envoi des emails d'authentification (vérification, réinitialisation)."""
import logging

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from .tokens import reset_token, verification_token

logger = logging.getLogger(__name__)


def _lien(request, nom_route, user, generateur):
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = generateur.make_token(user)
    return request.build_absolute_uri(f'{reverse(nom_route)}?uid={uid}&token={token}')


def _envoyer(user, sujet, gabarit, contexte):
    contexte = {
        **contexte,
        'app_url': settings.FRONTEND_URL,
        # PNG servi par GitHub Pages : toujours disponible, contrairement à l'API Render qui se met
        # en veille, et le SVG n'est pas affiché par Gmail.
        'logo_url': f"{settings.FRONTEND_URL.rstrip('/')}/icons/Icon-192.png",
    }
    html = render_to_string(f'authentification/emails/{gabarit}.html', contexte)
    texte = render_to_string(f'authentification/emails/{gabarit}.txt', contexte)
    msg = EmailMultiAlternatives(sujet, texte, settings.DEFAULT_FROM_EMAIL, [user.email])
    msg.attach_alternative(html, 'text/html')
    try:
        msg.send()
        return True
    except Exception:
        # L'inscription ne doit pas échouer si l'envoi rate : l'utilisateur peut redemander l'email.
        logger.exception('Envoi de l\'email "%s" impossible', sujet)
        return False


def envoyer_verification(request, user):
    lien = _lien(request, 'verifier-email', user, verification_token)
    return _envoyer(user, 'Confirmez votre adresse email · FasoX IA', 'verification', {'lien': lien})


def envoyer_reinitialisation(request, user):
    lien = _lien(request, 'reinitialiser-mot-de-passe', user, reset_token)
    return _envoyer(user, 'Réinitialisation de votre mot de passe · FasoX IA', 'reinitialisation', {'lien': lien})
