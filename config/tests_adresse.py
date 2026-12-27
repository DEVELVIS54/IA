"""FX-02 : l'adresse du visiteur vient de CF-Connecting-IP en ligne, jamais d'un en-tête falsifiable."""
from types import SimpleNamespace
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings

from .middleware import adresse_normalisee
from .outils_tests import tests_rapides


class NormalisationTests(SimpleTestCase):
    def test_adresses(self):
        self.assertEqual(adresse_normalisee(' 41.138.96.7 '), '41.138.96.7')
        self.assertEqual(adresse_normalisee('::ffff:41.138.96.7'), '41.138.96.7')
        # Un abonné IPv6 possède des milliards d'adresses : on retient son réseau (/64).
        self.assertEqual(adresse_normalisee('2a01:cb00:1:2:aaaa::1'), adresse_normalisee('2a01:cb00:1:2:bbbb::9'))
        self.assertNotEqual(adresse_normalisee('2a01:cb00:1:2::1'), adresse_normalisee('2a01:cb00:1:3::1'))
        for faux in ('', None, 'abc', '1.2.3.4, 5.6.7.8', '999.1.1.1', '1.2.3.4\x00', "' OR 1=1"):
            self.assertIsNone(adresse_normalisee(faux), faux)


@tests_rapides
class LimiteParAdresseTests(TestCase):
    def setUp(self):
        cache.clear()

    def connexion(self, **entetes):
        return self.client.post('/api/auth/connexion/', {'email': 'x@example.com', 'password': 'faux'},
                                content_type='application/json', headers=entetes).status_code

    @override_settings(SUR_RENDER=True)
    def test_x_forwarded_for_change_ne_contourne_plus(self):
        codes = [self.connexion(**{'CF-Connecting-IP': '41.138.96.7', 'X-Forwarded-For': f'10.0.0.{i}'})
                 for i in range(6)]
        self.assertEqual(codes, [400] * 5 + [429])

    @override_settings(SUR_RENDER=True)
    def test_deux_visiteurs_ont_deux_compteurs(self):
        for _ in range(6):
            self.connexion(**{'CF-Connecting-IP': '41.138.96.7'})
        self.assertEqual(self.connexion(**{'CF-Connecting-IP': '41.138.96.7'}), 429)
        self.assertEqual(self.connexion(**{'CF-Connecting-IP': '41.138.96.8'}), 400)

    def test_hors_render_les_deux_en_tetes_sont_ignores(self):
        codes = [self.connexion(**{'CF-Connecting-IP': f'41.0.0.{i}', 'X-Forwarded-For': f'10.0.0.{i}'})
                 for i in range(6)]
        self.assertEqual(codes, [400] * 5 + [429])

    @override_settings(SUR_RENDER=True)
    def test_valeur_invalide_sans_erreur_500(self):
        for valeur in ('abc', '1.2.3.4, 5.6.7.8', '', '::zz'):
            cache.clear()
            self.assertEqual(self.connexion(**{'CF-Connecting-IP': valeur}), 400)

    @override_settings(SUR_RENDER=True)
    def test_meme_protection_sur_la_connexion_admin(self):
        def essai(ip, xff):
            return self.client.post('/admin/login/', {'username': 'x@example.com', 'password': 'faux'},
                                    headers={'CF-Connecting-IP': ip, 'X-Forwarded-For': xff}).status_code
        # Horloge arrêtée : les 11 essais tombent forcément dans la même minute.
        with mock.patch('django_ratelimit.core.time', SimpleNamespace(time=lambda: 1_800_000_000)):
            codes = [essai('41.138.96.7', f'10.0.0.{i}') for i in range(11)]
            self.assertEqual(codes, [200] * 10 + [403])
            self.assertEqual(essai('41.138.96.8', '10.0.0.1'), 200)
