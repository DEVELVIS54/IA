"""FX-09 : un email, un seul compte, quelle que soit la casse."""
import json
from unittest import mock

from django.contrib.auth.hashers import MD5PasswordHasher
from django.core import mail
from django.core.cache import cache
from django.test import override_settings
from rest_framework_simplejwt.tokens import RefreshToken
from config.outils_tests import tests_rapides

from .tests_limites import MDP, BaseAPITestCase, User


@tests_rapides
class EmailUniqueTests(BaseAPITestCase):
    def test_inscription_enregistre_en_minuscules(self):
        r = self.poster('inscription', email=' Awa@Example.COM ', password=MDP)
        self.assertEqual((r.status_code, r.data['email']), (201, 'awa@example.com'))
        self.assertTrue(User.objects.filter(email='awa@example.com', username='awa@example.com').exists())

    def test_double_jamais_cree_quelle_que_soit_la_casse(self):
        # Réponse identique à une vraie inscription (SEC-03), mais aucun second compte.
        self.poster('inscription', email='awa@example.com', password=MDP)
        for doublon in ('awa@example.com', 'Awa@example.com', 'awa@EXAMPLE.COM'):
            r = self.poster('inscription', email=doublon, password=MDP)
            self.assertEqual((r.status_code, r.data['email']), (201, 'awa@example.com'), doublon)
        self.assertEqual(User.objects.count(), 1)

    def test_deux_inscriptions_simultanees(self):
        # La seconde passe la vérification avant que la première soit enregistrée : la base refuse.
        self.creer('awa@example.com')
        vraie_recherche = __import__('authentification.serializers', fromlist=['x']).chercher_par_email
        with mock.patch('authentification.serializers.chercher_par_email',
                        side_effect=[None, vraie_recherche('awa@example.com')]):
            r = self.poster('inscription', email='awa@example.com', password=MDP)
        self.assertEqual(r.status_code, 201)
        self.assertEqual(User.objects.count(), 1)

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

    def test_lettres_voisines_ne_contournent_pas_le_verrou(self):
        # Pour PostgreSQL, « ı » (i sans point) et « ſ » (s long) ont pour majuscules I et S : la
        # recherche sans casse trouvait donc le compte, alors que le verrou comptait une autre adresse.
        self.creer('issa@example.com')
        for email in ('ıssa@example.com', 'iſsa@example.com', 'ıſſa@example.com'):
            self.assertEqual(self.poster('connexion', email=email, password=MDP).status_code, 400, email)


@tests_rapides
class EntreesInvalidesTests(BaseAPITestCase):
    """FX-10 : une valeur inattendue donne un refus propre, jamais une erreur 500."""
    def test_jamais_500(self):
        self.api.raise_request_exception = False
        refresh = str(RefreshToken.for_user(self.creer()))
        valeurs = (['awa@example.com'], {'a': 1}, 12, 1.5, True, None, 'awa\x00@example.com', '\x00', '\ud83d@example.com', '\ud83d',
                   '', 'é' * 5000)
        for route in ('inscription', 'connexion', 'mot-de-passe-oublie', 'renvoyer-verification', 'refresh'):
            corps = [{'email': v, 'password': MDP, 'refresh': v} for v in valeurs]
            corps += [{'email': 'awa@example.com', 'password': v} for v in valeurs]
            corps += [[], ['x'], 'texte', 5, {}, None]
            for c in corps:
                cache.clear()
                # json.dumps écrit « \ud83d » (moitié d'emoji) tel quel ; format='json' ne sait pas l'envoyer.
                r = self.api.post(f'/api/auth/{route}/', json.dumps(c), content_type='application/json')
                self.assertLess(r.status_code, 500, f'{route} {str(c)[:80]}')
        for uid in ('\x00', 'abc', '9' * 400, 'OTk5OTk5OTk5OTk5OTk5OTk5OTk5OTk5'):
            r = self.client.get('/api/auth/verifier-email/', {'uid': uid, 'token': 'a-b\x00'})
            self.assertEqual(r.status_code, 400)
        self.assertEqual(self.poster('refresh', refresh=refresh).status_code, 200)

    def test_email_en_liste_refuse(self):
        for route in ('mot-de-passe-oublie', 'renvoyer-verification'):
            self.assertEqual(self.poster(route, email=['awa@example.com']).status_code, 400)

    def test_adresse_trop_longue(self):
        # Le nom d'utilisateur (150 caractères au plus) reçoit l'email : au-delà, la base refusait.
        r = self.poster('inscription', email=f"{'a' * 60}@{'b' * 60}.{'c' * 50}.com", password=MDP)
        self.assertEqual(r.status_code, 400)

    def test_renouvellement_d_un_compte_supprime(self):
        user = self.creer()
        refresh = str(RefreshToken.for_user(user))
        user.delete()
        self.assertEqual(self.poster('refresh', refresh=refresh).status_code, 401)

    def test_compte_inconnu_autant_de_calcul_que_compte_connu(self):
        # Le hachage est la partie lente : le même nombre de calculs donne le même temps.
        self.creer()
        for mdp in ('faux mot', ' faux mot '):
            calculs = []
            for email in ('awa@example.com', 'inconnu@example.com'):
                with mock.patch.object(MD5PasswordHasher, 'encode', autospec=True,
                                       side_effect=MD5PasswordHasher.encode) as encode:
                    self.poster('connexion', email=email, password=mdp)
                calculs.append(encode.call_count)
            self.assertEqual(calculs[0], calculs[1])
            self.assertGreater(calculs[0], 0)


@tests_rapides
# Sujet : le mot de passe et les jetons ; le code email a ses tests (tests_code_connexion).
@override_settings(CODE_CONNEXION_ACTIF=False)
class ConnexionEtJetonsTests(BaseAPITestCase):
    """FX-11 : dernière connexion exacte, et nouveaux jetons après un changement de mot de passe."""
    def test_derniere_connexion_remplie_par_l_api(self):
        user = self.creer()
        self.assertEqual(self.poster('connexion', email=user.email, password='faux').status_code, 400)
        user.refresh_from_db()
        self.assertIsNone(user.last_login)
        self.assertEqual(self.poster('connexion', email=user.email, password=MDP).status_code, 200)
        user.refresh_from_db()
        self.assertIsNotNone(user.last_login)

    def test_changement_de_mot_de_passe_garde_l_appareil_courant(self):
        user = self.creer()
        ici = self.poster('connexion', email=user.email, password=MDP).data
        ailleurs = self.poster('connexion', email=user.email, password=MDP).data
        r = self.poster('change-password', jeton=ici['access'], old_password=MDP, new_password='Nouveau!2026x')
        self.assertEqual((r.status_code, r.data['message']), (200, 'Mot de passe modifié.'))
        for ancien in (ici, ailleurs):
            self.assertEqual(self.poster('refresh', refresh=ancien['refresh']).status_code, 401)
        self.assertEqual(self.poster('refresh', refresh=r.data['refresh']).status_code, 200)
        moi = self.api.get('/api/auth/me/', HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")
        self.assertEqual(moi.data['email'], user.email)
