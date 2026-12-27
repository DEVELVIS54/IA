"""FX-17 : pages d'erreur en français, page de mot de passe lisible par tous."""
import re
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from django.views.defaults import permission_denied, server_error

from authentification.tokens import reset_token

from .outils_tests import tests_rapides

SITE = 'https://develvis54.github.io/fasox-ia-web/'


def luminance(couleur):
    v = [int(couleur[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    v = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in v]
    return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]


@tests_rapides
class PagesErreurTests(SimpleTestCase):  # SimpleTestCase : tout accès à la base ferait échouer le test
    def verifier(self, reponse, code):
        self.assertContains(reponse, '<html lang="fr">', status_code=code)
        self.assertContains(reponse, f'href="{SITE}"', status_code=code)

    def test_404(self):
        self.verifier(self.client.get('/api/auth/verifier-emial/'), 404)

    def test_403(self):
        self.verifier(permission_denied(RequestFactory().get('/'), PermissionDenied()), 403)

    def test_500_sans_base_ni_variable(self):
        self.verifier(server_error(RequestFactory().get('/')), 500)
        source = (Path(settings.BASE_DIR) / 'templates/500.html').read_text(encoding='utf-8')
        self.assertNotRegex(source, r'\{[{%]')


@tests_rapides
class PageMotDePasseTests(TestCase):
    def test_erreurs_annoncees_et_bordure_visible(self):
        u = get_user_model().objects.create_user(username='a', email='a@example.com', password='Motdepasse!2026')
        lien = (f'/api/auth/reinitialiser-mot-de-passe/?uid={urlsafe_base64_encode(force_bytes(u.pk))}'
                f'&token={reset_token.make_token(u)}')
        page = self.client.post(lien, {'nouveau': 'Nouveau!2026x', 'confirmation': 'autre'}).content.decode()
        self.assertRegex(page, r'role="alert"[^>]*>\s*<p[^>]*>Les deux mots de passe')
        bordure = re.search(r'input\{[^}]*border:[^;]*(#[0-9a-fA-F]{6})', page).group(1)
        contraste = (luminance(bordure) + 0.05) / (luminance('#262626') + 0.05)
        self.assertGreaterEqual(contraste, 3)
