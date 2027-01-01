"""SEC-11 : double authentification de l'administration par code email (admin et /gestion/)."""
import re
import time
from unittest import mock

from django.core import mail
from django.test import Client, TestCase, override_settings
from django.urls import clear_url_caches
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from config.outils_tests import tests_rapides

from . import deux_facteurs as df
from .models import User

MDP = 'Motdepasse!2026'


def dernier_code():
    return re.search(r'\b(\d{6})\b', mail.outbox[-1].body).group(1)


@tests_rapides
class DeuxFacteursTests(TestCase):
    def setUp(self):
        self.chef = User.objects.create_user(username='chef@example.com', email='chef@example.com',
                                             password=MDP, is_staff=True, is_superuser=True, email_verifie=True)
        self.client.force_login(self.chef)  # = mot de passe correct sur /admin/login/

    def nouvelle_session(self):
        self.client.logout()
        self.client.force_login(self.chef)

    def test_mot_de_passe_seul_ne_suffit_plus(self):
        for page in ('/admin/', '/admin/authentification/user/', '/gestion/'):
            r = self.client.get(page)
            self.assertEqual(r.status_code, 302, page)
            self.assertTrue(r['Location'].startswith('/admin/2fa/?'), r['Location'])

    def test_connexion_complete_par_code_email(self):
        r = self.client.get('/admin/2fa/?next=/gestion/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['chef@example.com'])
        self.assertNotIn(dernier_code(), r.content.decode())  # le code n'est que dans l'email
        r = self.client.post('/admin/2fa/', {'code': dernier_code(), 'next': '/gestion/'})
        self.assertEqual((r.status_code, r['Location']), (302, '/gestion/'))
        self.assertEqual(self.client.get('/admin/').status_code, 200)
        self.assertEqual(self.client.get('/gestion/').status_code, 200)

    def test_recharger_la_page_n_envoie_pas_un_autre_email(self):
        self.client.get('/admin/2fa/')
        self.client.get('/admin/2fa/')
        self.assertEqual(len(mail.outbox), 1)

    def test_vrai_navigateur_avec_jeton_csrf(self):
        """Le bug du 31/12/2026 : la page refusait son propre formulaire (« Origin null »)."""
        navigateur = Client(enforce_csrf_checks=True)
        navigateur.force_login(self.chef)
        r = navigateur.get('/admin/2fa/')
        self.assertNotIn('no-referrer', r.content.decode())
        jeton = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', r.content.decode()).group(1)
        r = navigateur.post('/admin/2fa/', {'code': dernier_code(), 'csrfmiddlewaretoken': jeton},
                            HTTP_ORIGIN='http://testserver')
        self.assertEqual(r.status_code, 302)
        self.assertEqual(navigateur.get('/admin/').status_code, 200)

    def test_un_code_ne_sert_qu_une_fois(self):
        self.client.get('/admin/2fa/')
        code = dernier_code()
        self.client.post('/admin/2fa/', {'code': code})
        self.nouvelle_session()  # le pirate qui a vu le code, une minute plus tard
        self.client.get('/admin/2fa/')
        r = self.client.post('/admin/2fa/', {'code': code})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.client.get('/admin/').status_code, 302)

    def test_code_d_une_autre_session_refuse(self):
        self.client.get('/admin/2fa/')
        code = dernier_code()
        pirate = Client()
        pirate.force_login(self.chef)
        self.assertEqual(pirate.post('/admin/2fa/', {'code': code}).status_code, 400)

    def test_code_d_un_autre_compte_refuse(self):
        """Même session, autre administrateur : le code envoyé à A n'ouvre pas le compte B."""
        from types import SimpleNamespace
        autre = User.objects.create_user(username='b@example.com', email='b@example.com', password=MDP, is_staff=True)
        requete = SimpleNamespace(session={})
        df._envoyer_code(requete, self.chef)
        self.assertTrue(df._code_correct(requete, self.chef, dernier_code()))
        self.assertFalse(df._code_correct(requete, autre, dernier_code()))

    def test_code_expire(self):
        self.client.get('/admin/2fa/')
        code = dernier_code()
        with mock.patch.object(df.time, 'time', return_value=time.time() + df.VALIDITE_CODE + 1):
            self.assertEqual(self.client.post('/admin/2fa/', {'code': code}).status_code, 400)

    def test_emails_limites_par_session(self):
        self.client.get('/admin/2fa/')
        for _ in range(5):
            self.client.post('/admin/2fa/', {'action': 'envoyer'})
        self.assertEqual(len(mail.outbox), df.ENVOIS_SESSION)

    def test_emails_limites_par_compte_meme_en_changeant_de_session(self):
        for _ in range(6):
            self.nouvelle_session()
            for _ in range(df.ENVOIS_SESSION):
                self.client.post('/admin/2fa/', {'action': 'envoyer'})
        self.assertEqual(len(mail.outbox), df.ENVOIS_COMPTE)

    def test_cinq_codes_faux_deconnectent(self):
        self.client.get('/admin/2fa/')
        for _ in range(df.ECHECS_SESSION - 1):
            self.assertEqual(self.client.post('/admin/2fa/', {'code': '000000'}).status_code, 400)
        r = self.client.post('/admin/2fa/', {'code': '000000'})
        self.assertTrue(r['Location'].startswith('/admin/login/'))
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_dix_codes_faux_bloquent_le_compte_meme_avec_le_bon(self):
        for _ in range(2):  # le pirate change de session pour échapper à la limite de 5
            self.nouvelle_session()
            for _ in range(df.ECHECS_SESSION):
                self.client.post('/admin/2fa/', {'code': '000000'})
        self.nouvelle_session()
        self.client.get('/admin/2fa/')
        r = self.client.post('/admin/2fa/', {'code': dernier_code()})
        self.assertEqual(r.status_code, 429)
        self.assertEqual(self.client.get('/admin/').status_code, 302)

    def test_pas_de_redirection_vers_un_autre_site(self):
        self.client.get('/admin/2fa/')
        r = self.client.post('/admin/2fa/', {'code': dernier_code(), 'next': 'https://pirate.example/'})
        self.assertEqual(r['Location'], '/admin/')

    def test_les_utilisateurs_ordinaires_ne_sont_pas_concernes(self):
        client = self.client_class()
        client.force_login(User.objects.create_user(username='awa@example.com', email='awa@example.com', password=MDP))
        r = client.get('/admin/')
        self.assertNotIn('/admin/2fa/', r.get('Location', ''))
        self.assertEqual(client.get('/admin/2fa/')['Location'], '/admin/login/')
        self.assertEqual(len(mail.outbox), 0)

    def test_visiteur_anonyme_ne_declenche_aucun_email(self):
        self.assertEqual(Client().get('/admin/2fa/')['Location'], '/admin/login/')
        self.assertEqual(len(mail.outbox), 0)

    def test_api_staff_exige_la_session_verifiee(self):
        api = APIClient()
        jeton = str(RefreshToken.for_user(self.chef).access_token)
        r = api.get('/api/logs/echecs/', HTTP_AUTHORIZATION=f'Bearer {jeton}')
        self.assertEqual(r.status_code, 403)  # jeton volé de l'appli : pas de données d'admin
        self.client.get('/admin/2fa/')
        self.client.post('/admin/2fa/', {'code': dernier_code()})
        r = self.client.get('/api/logs/echecs/', HTTP_AUTHORIZATION=f'Bearer {jeton}')
        self.assertEqual(r.status_code, 200)


@tests_rapides
class AdresseSecreteTests(TestCase):
    """ADMIN_CHEMIN : en ligne, /admin/ n'existe plus ; la protection suit la nouvelle adresse."""

    def setUp(self):
        import importlib
        from config import urls
        reglage = override_settings(ADMIN_CHEMIN='porte-k7q2/')
        reglage.enable()
        self.addCleanup(lambda: (reglage.disable(), importlib.reload(urls), clear_url_caches()))
        importlib.reload(urls)
        clear_url_caches()
        self.chef = User.objects.create_user(username='chef@example.com', email='chef@example.com',
                                             password=MDP, is_staff=True, is_superuser=True)

    def test_l_ancienne_adresse_n_existe_plus(self):
        self.assertEqual(self.client.get('/admin/').status_code, 404)
        self.assertEqual(self.client.get('/admin/login/').status_code, 404)
        self.assertEqual(self.client.get('/porte-k7q2/login/').status_code, 200)

    def test_la_double_authentification_suit_la_nouvelle_adresse(self):
        self.client.force_login(self.chef)
        r = self.client.get('/porte-k7q2/')
        self.assertTrue(r['Location'].startswith('/porte-k7q2/2fa/?'), r['Location'])
        self.client.get('/porte-k7q2/2fa/')
        self.client.post('/porte-k7q2/2fa/', {'code': dernier_code()})
        self.assertEqual(self.client.get('/porte-k7q2/').status_code, 200)
