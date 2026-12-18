"""En-têtes de sécurité ajoutés à chaque réponse (CSP et Permissions-Policy).

- Content-Security-Policy : limite les sources de scripts, styles et cadres. Elle reste
  « 'unsafe-inline' » pour les scripts, car le tableau de bord utilise des
  confirmations en ligne (onsubmit="return confirm(...)"). Les protections
  frame-ancestors / object-src / base-uri / form-action restent pleinement actives.
- Permissions-Policy : désactive caméra, micro, géolocalisation, paiement, etc.
"""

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


class EnTetesSecuriteMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.setdefault('Content-Security-Policy', CONTENT_SECURITY_POLICY)
        response.setdefault('Permissions-Policy', PERMISSIONS_POLICY)
        return response
