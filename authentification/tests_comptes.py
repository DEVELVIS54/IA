"""FX-09 : un email, un seul compte, quelle que soit la casse."""
from unittest import mock

from django.core import mail

from config.outils_tests import tests_rapides

from .tests_limites import MDP, BaseAPI, User


@tests_rapides
class EmailUniqueTests(BaseAPI):
    def test_inscription_enregistre_en_minuscules(self):
        r = self.poster('inscription', email=' Awa@Example.COM ', password=MDP)
        self.assertEqual((r.status_code, r.data['email']), (201, 'awa@example.com'))
        self.assertTrue(User.objects.filter(email='awa@example.com', username='awa@example.com').exists())

    def test_double_refuse_quelle_que_soit_la_casse(self):
        self.poster('inscription', email='awa@example.com', password=MDP)
        for doublon in ('awa@example.com', 'Awa@example.com', 'awa@EXAMPLE.COM'):
            r = self.poster('inscription', email=doublon, password=MDP)
            self.assertEqual(r.status_code, 400, doublon)
            self.assertEqual(r.data, {'email': ['Cet email est déjà utilisé.']})
        self.assertEqual(User.objects.count(), 1)

    def test_deux_inscriptions_simultanees(self):
        # La seconde passe la vérification avant que la première soit enregistrée : la base refuse.
        self.creer('awa@example.com')
        with mock.patch('authentification.serializers.chercher_par_email', return_value=None):
            r = self.poster('inscription', email='awa@example.com', password=MDP)
        self.assertEqual((r.status_code, r.data), (400, {'email': ['Cet email est déjà utilisé.']}))

    def test_connexion_quelle_que_soit_la_casse(self):
        self.creer('awa@example.com')
        self.creer('Binta@example.com')  # ancien compte, enregistré avec une majuscule
        for email in ('awa@example.com', 'AWA@Example.com', ' Awa@example.com', 'binta@example.com', 'Binta@example.com'):
            self.assertEqual(self.poster('connexion', email=email, password=MDP).status_code, 200, email)

    def test_anciens_doublons_la_correspondance_exacte_gagne(self):
        self.creer('awa@example.com', 'Premier!2026')
        self.creer('Awa@example.com', 'Second!2026')
        for email, mdp in (('awa@example.com', 'Premier!2026'), ('Awa@example.com', 'Second!2026')):
            self.assertEqual(self.poster('connexion', email=email, password=mdp).status_code, 200, email)
        self.assertIn(self.poster('connexion', email='AWA@example.com', password='Second!2026').status_code, (200, 400))
        self.poster('mot-de-passe-oublie', email='Awa@example.com')
        self.assertEqual(mail.outbox[-1].to, ['Awa@example.com'])
