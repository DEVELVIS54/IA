"""Double authentification des utilisateurs de l'appli : code email à la connexion (code_connexion.py)."""
import re
import time
from unittest import mock

from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from config.outils_tests import tests_rapides

from . import code_connexion as cc
from .models import User

MDP = 'Motdepasse!2026'


def dernier_code():
    return re.search(r'\b(\d{6})\b', mail.outbox[-1].body).group(1)


@tests_rapides
class CodeConnexionTests(TestCase):
    def setUp(self):
        cache.clear()
        self.awa = User.objects.create_user(username='awa@example.com', email='awa@example.com',
                                            password=MDP, email_verifie=True)
        self.api = APIClient()

    def connexion(self, appareil=None, api=None, mdp=MDP):
        corps = {'email': 'awa@example.com', 'password': mdp}
        if appareil:
            corps['appareil'] = appareil
        return (api or self.api).post('/api/auth/connexion/', corps, format='json')

    def code(self, defi, code, api=None, **extra):
        return (api or self.api).post('/api/auth/connexion/code/', {'defi': defi, 'code': code, **extra},
                                      format='json')

    def connexion_complete(self):
        defi = self.connexion().data['defi']
        return self.code(defi, dernier_code())

    # --- le mot de passe seul ne suffit plus ---
    def test_mot_de_passe_seul_ne_donne_aucun_jeton(self):
        r = self.connexion()
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.data['code_requis'])
        self.assertNotIn('access', r.data)
        self.assertNotIn('refresh', r.data)
        self.assertEqual(r.data['email'], 'aw•@example.com')
        self.assertEqual(mail.outbox[-1].to, ['awa@example.com'])
        self.assertNotIn(dernier_code(), str(r.data))  # le code n'est que dans l'email

    def test_mauvais_mot_de_passe_n_envoie_aucun_email(self):
        r = self.connexion(mdp='faux-mot-de-passe')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(len(mail.outbox), 0)

    def test_bon_code_donne_les_jetons_et_reconnait_l_appareil(self):
        r = self.connexion_complete()
        self.assertEqual(r.status_code, 200)
        self.assertIn('access', r.data)
        moi = APIClient()
        moi.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")
        self.assertEqual(moi.get('/api/auth/me/').status_code, 200)
        # Même appareil : plus de code, plus d'email.
        mail.outbox.clear()
        r2 = self.connexion(appareil=r.data['appareil'])
        self.assertIn('access', r2.data)
        self.assertEqual(len(mail.outbox), 0)

    def test_sans_se_souvenir_pas_de_jeton_appareil(self):
        defi = self.connexion().data['defi']
        r = self.code(defi, dernier_code(), se_souvenir=False)
        self.assertIn('access', r.data)
        self.assertNotIn('appareil', r.data)

    def test_un_code_ne_sert_qu_une_fois(self):
        defi = self.connexion().data['defi']
        code = dernier_code()
        self.assertEqual(self.code(defi, code).status_code, 200)
        self.assertEqual(self.code(defi, code).status_code, 400)

    def test_code_expire(self):
        defi = self.connexion().data['defi']
        code = dernier_code()
        cache_securite = cc.securite()
        cache_securite.delete(cc._cle(defi))  # ce que fait le cache au bout de 10 minutes
        self.assertEqual(self.code(defi, code).status_code, 400)

    def test_defi_invente_refuse(self):
        for defi in ('', 'nimporte-quoi', None, 123, ['x']):
            self.assertEqual(self.code(defi, '123456').status_code, 400, defi)

    def test_cinq_codes_faux_effacent_le_defi(self):
        defi = self.connexion().data['defi']
        bon = dernier_code()
        faux = '000000' if bon != '000000' else '111111'
        for _ in range(cc.ESSAIS_PAR_DEFI):
            self.assertEqual(self.code(defi, faux).status_code, 400)
        self.assertEqual(self.code(defi, bon).status_code, 400)  # même le bon ne passe plus

    def test_dix_codes_faux_bloquent_le_compte_meme_avec_de_nouvelles_adresses(self):
        for i in range(2):
            api = APIClient(REMOTE_ADDR=f'41.0.0.{i}')
            defi = self.connexion(api=api).data['defi']
            for _ in range(cc.ESSAIS_PAR_DEFI):
                self.code(defi, '999999' if dernier_code() != '999999' else '888888', api=api)
        defi = self.connexion().data['defi']
        r = self.code(defi, dernier_code())
        self.assertEqual(r.status_code, 429)
        self.assertNotIn('access', r.data)

    def test_appareil_d_un_autre_compte_refuse(self):
        jeton = self.connexion_complete().data['appareil']
        User.objects.create_user(username='bob@example.com', email='bob@example.com', password=MDP, email_verifie=True)
        r = self.api.post('/api/auth/connexion/', {'email': 'bob@example.com', 'password': MDP, 'appareil': jeton},
                          format='json')
        self.assertTrue(r.data['code_requis'])

    def test_appareil_oublie_apres_changement_de_mot_de_passe(self):
        jeton = self.connexion_complete().data['appareil']
        self.awa.set_password('Nouveau!Motdepasse2027')
        self.awa.save()
        r = self.connexion(appareil=jeton, mdp='Nouveau!Motdepasse2027')
        self.assertTrue(r.data['code_requis'])

    def test_appareil_expire_apres_trente_jours(self):
        jeton = self.connexion_complete().data['appareil']
        with mock.patch('django.core.signing.time.time', return_value=time.time() + cc.DUREE_APPAREIL + 60):
            self.assertFalse(cc.appareil_reconnu(self.awa, jeton))

    def test_appareil_falsifie_refuse(self):
        for jeton in ('abc', 'x' * 600, '', None, 42):
            self.assertFalse(cc.appareil_reconnu(self.awa, jeton), jeton)

    def test_renvoyer_le_code(self):
        defi = self.connexion().data['defi']
        ancien = dernier_code()
        r = self.api.post('/api/auth/connexion/code/renvoyer/', {'defi': defi}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(mail.outbox), 2)
        nouveau = dernier_code()
        if nouveau != ancien:
            self.assertEqual(self.code(defi, ancien).status_code, 400)
        self.assertEqual(self.code(defi, nouveau).status_code, 200)

    def test_renvois_limites_par_defi(self):
        defi = self.connexion().data['defi']
        codes = [self.api.post('/api/auth/connexion/code/renvoyer/', {'defi': defi}, format='json').status_code
                 for _ in range(4)]
        self.assertEqual(codes, [200, 200, 429, 429])
        self.assertEqual(len(mail.outbox), cc.ENVOIS_PAR_DEFI)

    def test_emails_limites_par_compte(self):
        for i in range(cc.ENVOIS_COMPTE_HEURE + 2):
            self.connexion(api=APIClient(REMOTE_ADDR=f'41.0.1.{i}'))
        self.assertEqual(len(mail.outbox), cc.ENVOIS_COMPTE_HEURE)

    @override_settings(CODE_CONNEXION_EMAILS_SITE_JOUR=3)
    def test_plafond_du_site(self):
        for i in range(5):
            User.objects.create_user(username=f'u{i}@example.com', email=f'u{i}@example.com', password=MDP,
                                     email_verifie=True)
            APIClient(REMOTE_ADDR=f'41.0.2.{i}').post('/api/auth/connexion/', {
                'email': f'u{i}@example.com', 'password': MDP}, format='json')
        self.assertEqual(len(mail.outbox), 3)

    def test_email_en_panne_pas_de_connexion_sans_code(self):
        with mock.patch.object(cc, '_envoyer', return_value=False):
            r = self.connexion()
        self.assertEqual(r.status_code, 429)
        self.assertNotIn('access', r.data)

    @override_settings(CODE_CONNEXION_ACTIF=False)
    def test_interrupteur_de_secours(self):
        self.assertIn('access', self.connexion().data)
