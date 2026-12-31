"""SEC-11 : double authentification de l'administration (/admin/ et /gestion/)."""
import os
import re
from unittest import mock

from django.core import mail
from django.core.management import call_command
from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from config.outils_tests import tests_rapides

from . import deux_facteurs as df, totp
from .models import DeuxFacteurs, User

MDP = 'Motdepasse!2026'


class TotpNormeTests(TestCase):
    """Valeurs de l'annexe B de la RFC 6238 (SHA-1), ramenées à 6 chiffres comme les applis."""
    SECRET = 'GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ'  # « 12345678901234567890 » en base32

    def test_valeurs_de_la_norme(self):
        for instant, attendu in ((59, '287082'), (1111111109, '081804'), (1234567890, '005924'),
                                 (2000000000, '279037')):
            self.assertEqual(totp.code(self.SECRET, totp.pas_actuel(instant)), attendu, instant)

    def test_trente_secondes_d_ecart_toleres_pas_plus(self):
        maintenant = 1111111109
        pas = totp.pas_actuel(maintenant)
        for decalage, ok in ((-1, True), (0, True), (1, True), (-2, False), (2, False)):
            saisi = totp.code(self.SECRET, pas + decalage)
            self.assertEqual(totp.pas_valide(self.SECRET, saisi, maintenant) is not None, ok, decalage)

    def test_saisie_invalide(self):
        for saisi in ('', None, '12345', 'abcdef', '1234567'):
            self.assertIsNone(totp.pas_valide(self.SECRET, saisi))

    def test_qr_code_sans_image_externe(self):
        svg = totp.qr_svg(totp.adresse_appli(totp.nouveau_secret(), 'chef@example.com'))
        self.assertTrue(svg.startswith('<svg'))
        self.assertNotIn('http://www.w3.org/1999/xlink', svg.replace('xmlns', ''))


@tests_rapides
class DeuxFacteursTests(TestCase):
    def setUp(self):
        self.chef = User.objects.create_user(username='chef@example.com', email='chef@example.com',
                                             password=MDP, is_staff=True, is_superuser=True, email_verifie=True)
        self.client.force_login(self.chef)  # = mot de passe correct sur /admin/login/

    # --- outils ---
    def activer(self):
        self.client.get('/admin/2fa/activer/')
        secret = self.client.session[df.CLE_SECRET]
        code_email = re.search(r'\b(\d{6})\b', mail.outbox[-1].body).group(1)
        r = self.client.post('/admin/2fa/activer/', {
            'code_appli': totp.code(secret, totp.pas_actuel()), 'code_email': code_email})
        return secret, r

    def nouvelle_session(self):
        self.client.logout()
        self.client.force_login(self.chef)

    def code_suivant(self, secret):
        return totp.code(secret, totp.pas_actuel() + 1)  # l'actuel a servi à l'activation

    # --- sans double authentification, rien n'est accessible ---
    def test_mot_de_passe_seul_ne_suffit_plus(self):
        for page in ('/admin/', '/admin/authentification/user/', '/gestion/'):
            r = self.client.get(page)
            self.assertEqual(r.status_code, 302, page)
            self.assertTrue(r['Location'].startswith('/admin/2fa/activer/'), r['Location'])

    def test_activation_complete(self):
        secret, r = self.activer()
        self.assertEqual(r.status_code, 200)
        codes = re.findall(r'\b[A-Z2-9]{5}-[A-Z2-9]{5}\b', r.content.decode())
        self.assertEqual(len(codes), 10)
        enregistre = DeuxFacteurs.objects.get(utilisateur=self.chef)
        self.assertEqual(enregistre.secret, secret)
        self.assertEqual(len(enregistre.codes_secours), 10)
        self.assertFalse(any(c.replace('-', '') in str(enregistre.codes_secours) for c in codes))
        self.assertEqual(self.client.get('/admin/').status_code, 200)
        self.assertEqual(self.client.get('/gestion/').status_code, 200)

    def test_activation_exige_le_code_email(self):
        """Sinon, un pirate qui a le mot de passe activerait la protection avec SON téléphone."""
        self.client.get('/admin/2fa/activer/')
        secret = self.client.session[df.CLE_SECRET]
        r = self.client.post('/admin/2fa/activer/', {
            'code_appli': totp.code(secret, totp.pas_actuel()), 'code_email': '000000'})
        self.assertEqual(r.status_code, 400)
        self.assertFalse(DeuxFacteurs.objects.exists())
        self.assertEqual(self.client.get('/admin/').status_code, 302)

    def test_activation_exige_le_code_de_l_appli(self):
        self.client.get('/admin/2fa/activer/')
        code_email = re.search(r'\b(\d{6})\b', mail.outbox[-1].body).group(1)
        r = self.client.post('/admin/2fa/activer/', {'code_appli': '123456', 'code_email': code_email})
        self.assertEqual(r.status_code, 400)
        self.assertFalse(DeuxFacteurs.objects.exists())

    def test_emails_d_activation_limites(self):
        self.client.get('/admin/2fa/activer/')
        for _ in range(5):
            self.client.post('/admin/2fa/activer/', {'action': 'envoyer'})
        self.assertEqual(len(mail.outbox), df.ENVOIS_MAX)

    # --- connexions suivantes ---
    def test_chaque_nouvelle_session_demande_le_code(self):
        secret, _ = self.activer()
        self.nouvelle_session()
        r = self.client.get('/gestion/')
        self.assertTrue(r['Location'].startswith('/admin/2fa/?'), r['Location'])
        r = self.client.post('/admin/2fa/', {'code': self.code_suivant(secret), 'next': '/gestion/'})
        self.assertEqual((r.status_code, r['Location']), (302, '/gestion/'))
        self.assertEqual(self.client.get('/gestion/').status_code, 200)

    def test_un_code_ne_sert_qu_une_fois(self):
        secret, _ = self.activer()
        code = self.code_suivant(secret)
        self.nouvelle_session()
        self.client.post('/admin/2fa/', {'code': code})
        self.nouvelle_session()  # le pirate qui a vu le code par-dessus l'épaule, 10 s plus tard
        self.assertEqual(self.client.post('/admin/2fa/', {'code': code}).status_code, 400)
        self.assertEqual(self.client.get('/admin/').status_code, 302)

    def test_code_de_secours_une_seule_fois(self):
        _, r = self.activer()
        secours = re.findall(r'\b[A-Z2-9]{5}-[A-Z2-9]{5}\b', r.content.decode())[0]
        self.nouvelle_session()
        self.assertEqual(self.client.post('/admin/2fa/', {'code': secours.lower()}).status_code, 302)
        self.assertEqual(len(DeuxFacteurs.objects.get().codes_secours), 9)
        self.nouvelle_session()
        self.assertEqual(self.client.post('/admin/2fa/', {'code': secours}).status_code, 400)

    def test_cinq_codes_faux_deconnectent(self):
        self.activer()
        self.nouvelle_session()
        for _ in range(df.ECHECS_SESSION - 1):
            self.assertEqual(self.client.post('/admin/2fa/', {'code': '000000'}).status_code, 400)
        r = self.client.post('/admin/2fa/', {'code': '000000'})
        self.assertTrue(r['Location'].startswith('/admin/login/'))
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_dix_codes_faux_bloquent_le_compte_meme_avec_le_bon(self):
        secret, _ = self.activer()
        for _ in range(2):  # le pirate change de session pour échapper à la limite de 5
            self.nouvelle_session()
            for _ in range(df.ECHECS_SESSION):
                self.client.post('/admin/2fa/', {'code': '000000'})
        self.nouvelle_session()
        r = self.client.post('/admin/2fa/', {'code': self.code_suivant(secret)})
        self.assertEqual(r.status_code, 429)
        self.assertEqual(self.client.get('/admin/').status_code, 302)

    def test_pas_de_redirection_vers_un_autre_site(self):
        secret, _ = self.activer()
        self.nouvelle_session()
        r = self.client.post('/admin/2fa/', {'code': self.code_suivant(secret), 'next': 'https://pirate.example/'})
        self.assertEqual(r['Location'], '/admin/')

    def test_les_utilisateurs_ordinaires_ne_sont_pas_concernes(self):
        client = self.client_class()
        client.force_login(User.objects.create_user(username='awa@example.com', email='awa@example.com', password=MDP))
        r = client.get('/admin/')
        self.assertNotIn('/admin/2fa/', r.get('Location', ''))
        self.assertEqual(client.get('/admin/2fa/')['Location'], '/admin/login/')

    def test_api_staff_exige_la_session_verifiee(self):
        api = APIClient()
        jeton = str(RefreshToken.for_user(self.chef).access_token)
        r = api.get('/api/logs/echecs/', HTTP_AUTHORIZATION=f'Bearer {jeton}')
        self.assertEqual(r.status_code, 403)  # jeton volé de l'appli : pas de données d'admin
        self.activer()
        r = self.client.get('/api/logs/echecs/', HTTP_AUTHORIZATION=f'Bearer {jeton}')
        self.assertEqual(r.status_code, 200)

    def test_secours_ultime_par_render(self):
        self.activer()
        with mock.patch.dict(os.environ, {'DJANGO_SUPERUSER_EMAIL': 'chef@example.com',
                                          'DJANGO_SUPERUSER_PASSWORD': MDP,
                                          'DJANGO_SUPERUSER_2FA_REINITIALISER': '1'}):
            call_command('creer_admin', stdout=open(os.devnull, 'w'))
        self.assertFalse(DeuxFacteurs.objects.exists())

    def test_build_normal_ne_touche_pas_la_double_authentification(self):
        self.activer()
        with mock.patch.dict(os.environ, {'DJANGO_SUPERUSER_EMAIL': 'chef@example.com',
                                          'DJANGO_SUPERUSER_PASSWORD': MDP}):
            os.environ.pop('DJANGO_SUPERUSER_2FA_REINITIALISER', None)
            call_command('creer_admin', stdout=open(os.devnull, 'w'))
        self.assertTrue(DeuxFacteurs.objects.exists())
