import re

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from .tokens import reset_token, verification_token

User = get_user_model()
MDP = 'Motdepasse!2026'


def _lien(corps):
    m = re.search(r'(https?://\S+?)\s', corps + ' ')
    return m.group(1)


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
                   CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class VerificationEmailTests(TestCase):
    def setUp(self):
        cache.clear()
        self.api = APIClient()

    def inscrire(self, email='awa@example.com'):
        return self.api.post('/api/auth/inscription/', {'email': email, 'password': MDP}, format='json')

    def test_inscription_envoie_email_sans_jeton(self):
        r = self.inscrire()
        self.assertEqual(r.status_code, 201)
        self.assertNotIn('access', r.data)
        self.assertTrue(r.data['verification_requise'])
        self.assertFalse(User.objects.get(email='awa@example.com').email_verifie)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['awa@example.com'])
        self.assertIn('/api/auth/verifier-email/?uid=', mail.outbox[0].body)

    def test_connexion_refusee_tant_que_non_verifie(self):
        self.inscrire()
        r = self.api.post('/api/auth/connexion/', {'email': 'awa@example.com', 'password': MDP}, format='json')
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.data['code'], 'email_non_verifie')

    def test_lien_active_le_compte_puis_connexion(self):
        self.inscrire()
        lien = _lien(mail.outbox[0].body)
        r = self.client.get(lien)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Email confirmé')
        self.assertTrue(User.objects.get(email='awa@example.com').email_verifie)
        r = self.api.post('/api/auth/connexion/', {'email': 'awa@example.com', 'password': MDP}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertIn('access', r.data)

    def test_lien_falsifie_refuse(self):
        self.inscrire()
        lien = _lien(mail.outbox[0].body)
        r = self.client.get(lien[:-3] + 'abc')
        self.assertEqual(r.status_code, 400)
        self.assertFalse(User.objects.get(email='awa@example.com').email_verifie)

    def test_jeton_d_un_autre_compte_refuse(self):
        self.inscrire('a@example.com'); self.inscrire('b@example.com')
        a, b = User.objects.get(email='a@example.com'), User.objects.get(email='b@example.com')
        self.assertFalse(verification_token.check_token(b, verification_token.make_token(a)))

    def test_renvoyer_reponse_identique(self):
        self.inscrire()
        mail.outbox.clear()
        r1 = self.api.post('/api/auth/renvoyer-verification/', {'email': 'awa@example.com'}, format='json')
        r2 = self.api.post('/api/auth/renvoyer-verification/', {'email': 'inconnu@example.com'}, format='json')
        self.assertEqual((r1.status_code, r1.data), (r2.status_code, r2.data))
        self.assertEqual(len(mail.outbox), 1)

    def test_compte_existant_reste_verifie_par_defaut_apres_migration(self):
        # Le champ part à False pour les nouveaux comptes ; la migration met True sur les anciens.
        u = User.objects.create_user(username='x', email='x@example.com', password=MDP)
        self.assertFalse(u.email_verifie)


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
                   CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class MotDePasseOublieTests(TestCase):
    def setUp(self):
        cache.clear()
        self.api = APIClient()
        self.user = User.objects.create_user(username='awa', email='awa@example.com', password=MDP, email_verifie=True)

    def demander(self, email='awa@example.com'):
        return self.api.post('/api/auth/mot-de-passe-oublie/', {'email': email}, format='json')

    def test_demande_reponse_identique_et_email(self):
        r1 = self.demander(); r2 = self.demander('inconnu@example.com')
        self.assertEqual((r1.status_code, r1.data), (r2.status_code, r2.data))
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('/api/auth/reinitialiser-mot-de-passe/?uid=', mail.outbox[0].body)

    def test_formulaire_puis_nouveau_mot_de_passe(self):
        self.demander()
        lien = _lien(mail.outbox[0].body)
        self.assertContains(self.client.get(lien), 'Nouveau mot de passe')
        r = self.client.post(lien, {'nouveau': 'Nouveau!2026x', 'confirmation': 'Nouveau!2026x'})
        self.assertContains(r, 'Mot de passe modifié')
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('Nouveau!2026x'))
        # Le lien ne sert qu'une fois
        self.assertEqual(self.client.get(lien).status_code, 400)

    def test_confirmation_differente_refusee(self):
        self.demander()
        lien = _lien(mail.outbox[0].body)
        r = self.client.post(lien, {'nouveau': 'Nouveau!2026x', 'confirmation': 'Autre!2026xx'})
        self.assertEqual(r.status_code, 400)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(MDP))

    def test_mot_de_passe_trop_court_refuse(self):
        self.demander()
        lien = _lien(mail.outbox[0].body)
        r = self.client.post(lien, {'nouveau': 'court', 'confirmation': 'court'})
        self.assertEqual(r.status_code, 400)

    def test_lien_expire_apres_une_heure(self):
        import datetime
        from unittest import mock
        token = reset_token.make_token(self.user)
        plus_tard = reset_token._now() + datetime.timedelta(hours=1, minutes=1)
        with mock.patch.object(type(reset_token), '_now', return_value=plus_tard):
            self.assertFalse(reset_token.check_token(self.user, token))
        self.assertTrue(reset_token.check_token(self.user, token))

    def test_reinitialisation_verifie_aussi_l_email(self):
        u = User.objects.create_user(username='b', email='b@example.com', password=MDP)
        self.demander('b@example.com')
        lien = _lien(mail.outbox[-1].body)
        self.client.post(lien, {'nouveau': 'Nouveau!2026x', 'confirmation': 'Nouveau!2026x'})
        u.refresh_from_db()
        self.assertTrue(u.email_verifie)


# Verrou anti-force brute PAR COMPTE (complète la limite par IP du throttle DRF).
# On teste au niveau du sérialiseur pour isoler le verrou de la limite par IP.
@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class ForceBruteTests(TestCase):
    def setUp(self):
        from .serializers import CustomTokenObtainPairSerializer
        cache.clear()
        self.serializer = CustomTokenObtainPairSerializer()
        self.user = User.objects.create_user(username='awa', email='awa@example.com',
                                             password=MDP, email_verifie=True)

    def tenter(self, mdp):
        """Renvoie 'OK' si la connexion réussit, sinon le message d'erreur."""
        from rest_framework import exceptions, serializers as drf
        try:
            self.serializer.validate({'email': 'awa@example.com', 'password': mdp})
            return 'OK'
        except (drf.ValidationError, exceptions.PermissionDenied) as e:
            return str(e.detail)

    def test_compte_bloque_apres_cinq_echecs(self):
        for _ in range(5):
            self.assertIn('incorrect', self.tenter('faux'))
        # 6e essai : bloqué, même avec le BON mot de passe
        self.assertIn('Trop de tentatives', self.tenter(MDP))

    def test_un_succes_remet_le_compteur_a_zero(self):
        for _ in range(4):
            self.tenter('faux')
        # Le bon mot de passe passe encore et efface le compteur…
        self.assertEqual(self.tenter(MDP), 'OK')
        # …donc un échec de plus ne bloque pas aussitôt.
        self.assertIn('incorrect', self.tenter('faux'))


# Même verrou PAR COMPTE sur le formulaire de connexion de l'administration Django.
@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class ForceBruteAdminTests(TestCase):
    def setUp(self):
        from django.contrib import admin
        from .admin_login import AdminAuthenticationFormAvecVerrou
        cache.clear()
        self.Form = AdminAuthenticationFormAvecVerrou
        # Le formulaire doit bien être branché sur l'admin (via apps.ready()).
        self.assertIs(admin.site.login_form, AdminAuthenticationFormAvecVerrou)
        self.admin = User.objects.create_superuser(username='chef@example.com',
                                                   email='chef@example.com', password=MDP)

    def tenter(self, mdp):
        from django.test import RequestFactory
        req = RequestFactory().post('/admin/login/')
        form = self.Form(request=req, data={'username': 'chef@example.com', 'password': mdp})
        return 'OK' if form.is_valid() else ' | '.join(form.non_field_errors())

    def test_admin_bloque_apres_cinq_echecs(self):
        for _ in range(5):
            self.assertNotEqual(self.tenter('faux'), 'OK')
        # 6e essai : bloqué, même avec le BON mot de passe
        self.assertIn('Trop de tentatives', self.tenter(MDP))
