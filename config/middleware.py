"""Adresse réelle du visiteur, puis en-têtes de sécurité ajoutés à chaque réponse.

- Adresse : voir AdresseReelleMiddleware.

- Content-Security-Policy : limite les sources de scripts, styles et cadres. Elle reste
  « 'unsafe-inline' » pour les scripts, car le tableau de bord utilise des
  confirmations en ligne (onsubmit="return confirm(...)"). Les protections
  frame-ancestors / object-src / base-uri / form-action restent pleinement actives.
- Permissions-Policy : désactive caméra, micro, géolocalisation, paiement, etc.
"""
import ipaddress
import logging

from django.conf import settings

logger = logging.getLogger(__name__)

CONTENT_SECURITY_POLICY = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: https:; "
    "font-src 'self' data:; "
    "connect-src 'self'; "
    "frame-ancestors 'none'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'"
)

PERMISSIONS_POLICY = (
    "camera=(), microphone=(), geolocation=(), payment=(), usb=(), "
    "interest-cohort=()"
)


def adresse_normalisee(valeur):
    """Adresse IP sous une seule forme, ou None si ce n'en est pas une.

    En IPv6, un abonné reçoit un réseau entier (/64), donc des milliards d'adresses : on garde
    le réseau, sinon il changerait d'adresse à chaque essai pour échapper aux limites.
    """
    try:
        ip = ipaddress.ip_address((valeur or '').strip())
    except ValueError:
        return None
    if ip.version == 6:
        if ip.ipv4_mapped:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network((int(ip), 64), strict=False).network_address)
    return str(ip)


class AdresseReelleMiddleware:
    """Range la vraie adresse du visiteur dans REMOTE_ADDR. À placer en PREMIER.

    Toutes les limites par adresse (API, administration, verrou de connexion) lisent ensuite
    cette seule valeur. En ligne, Render est derrière Cloudflare, qui écrit lui-même
    CF-Connecting-IP et remplace celui qu'un visiteur enverrait. On ne croit cet en-tête que
    sur Render : ailleurs, personne ne le contrôle. X-Forwarded-For, lui, commence par ce que
    le visiteur a écrit : on ne le lit jamais.
    """
    def __init__(self, get_response):
        self.get_response = get_response
        self.absence_signalee = False

    def __call__(self, request):
        meta = request.META
        ip = adresse_normalisee(meta.get('HTTP_CF_CONNECTING_IP')) if settings.SUR_RENDER else None
        if ip:
            meta['REMOTE_ADDR'] = meta['HTTP_X_FORWARDED_FOR'] = ip
        else:
            meta.pop('HTTP_X_FORWARDED_FOR', None)
            if settings.SUR_RENDER and not self.absence_signalee and request.path != '/healthz/':
                # Sans cet en-tête, tous les visiteurs partageraient les mêmes limites : à savoir.
                self.absence_signalee = True
                logger.warning('CF-Connecting-IP absent ou invalide : limites par adresse partagées.')
        return self.get_response(request)


class EnTetesSecuriteMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.setdefault('Content-Security-Policy', CONTENT_SECURITY_POLICY)
        response.setdefault('Permissions-Policy', PERMISSIONS_POLICY)
        return response
