"""SEC-01 à SEC-05 : attaques d'un robot qui change d'adresse IP à chaque demande.

Les limites par adresse IP ne l'arrêtent pas : chaque test envoie donc ses demandes depuis des
adresses toutes différentes, comme le ferait un réseau de « proxys résidentiels ».
"""
from unittest import mock

import requests
from django.core import mail
from django.test import RequestFactory, override_settings
from rest_framework.throttling import SimpleRateThrottle

from config.outils_tests import tests_rapides

from . import antibruteforce, validateurs
from .serializers import CustomTokenObtainPairSerializer
from .tests_limites import MDP, BaseAPITestCase, User


def adresse(i):
    """Une adresse différente à chaque essai, sur plusieurs opérateurs."""
    return f'{100 + i // 65025 % 100}.{i // 255 % 255}.{i % 255}.7'


def essai(email, ip, mdp):
    s = CustomTokenObtainPairSerializer(
        data={'email': email, 'password': mdp},
        context={'request': RequestFactory().post('/', REMOTE_ADDR=ip)})
    if s.is_valid():
        return 'ok'
    return 'bloqué' if 'Trop de tentatives' in str(s.errors) else 'refusé'


@tests_rapides
# Sujet : le mot de passe et les jetons ; le code email a ses tests (tests_code_connexion).
@override_settings(CODE_CONNEXION_ACTIF=False)
class PlafondJourParCompteTests(BaseAPITestCase):
    """SEC-01 : 50 essais toutes les 15 minutes faisaient 4 800 essais par jour sur un compte."""

    def setUp(self):
        super().setUp()
        self.creer()
        # Le seuil de 15 minutes et le mode défense sont écartés : on regarde ici celui de la journée seul.
        for nom in ('MAX_ECHECS_COMPTE', 'SEUIL_ATTAQUE'):
            patch = mock.patch.object(antibruteforce, nom, 10 ** 6)
            patch.start()
            self.addCleanup(patch.stop)

    def test_cent_echecs_dans_la_journee_bloquent_les_nouvelles_adresses(self):
        self.assertEqual(essai('awa@example.com', '41.0.0.1', MDP), 'ok')  # adresse habituelle
        for i in range(antibruteforce.MAX_ECHECS_JOUR_COMPTE):
            self.assertEqual(essai('awa@example.com', adresse(i), 'faux'), 'refusé')
        self.assertEqual(essai('awa@example.com', '160.0.0.1', MDP), 'bloqué')
        self.assertEqual(essai('awa@example.com', '41.0.0.1', MDP), 'ok')  # la victime garde son accès

    def test_un_succes_n_use_pas_le_plafond(self):
        for i in range(antibruteforce.MAX_ECHECS_JOUR_COMPTE + 20):
            self.assertEqual(essai('awa@example.com', adresse(i), MDP), 'ok')


@tests_rapides
# Sujet : le mot de passe et les jetons ; le code email a ses tests (tests_code_connexion).
@override_settings(CODE_CONNEXION_ACTIF=False)
class ModeDefenseTests(BaseAPITestCase):
    """SEC-02 : « credential stuffing », un essai par compte, chacun depuis une autre adresse."""

    def setUp(self):
        super().setUp()
        self.creer()

    def vague(self, debut=0, attendu='refusé'):
        for i in range(debut, debut + antibruteforce.SEUIL_ATTAQUE):
            self.assertEqual(essai(f'vole{i}@example.com', adresse(i), 'Azerty123'), attendu)

    def test_pendant_l_attaque_seules_les_adresses_connues_se_connectent(self):
        self.assertEqual(essai('awa@example.com', '41.0.0.1', MDP), 'ok')
        self.vague()
        self.assertTrue(antibruteforce.site_attaque())
        self.assertEqual(essai('awa@example.com', '41.0.0.1', MDP), 'ok')
        self.assertEqual(essai('awa@example.com', '160.0.0.1', MDP), 'bloqué')
        # Le robot ne fait plus aucun vrai essai : même avec le bon mot de passe, il est refusé.
        self.assertEqual(essai('awa@example.com', adresse(5000), MDP), 'bloqué')

    def test_sans_vague_rien_ne_change(self):
        for i in range(antibruteforce.SEUIL_ATTAQUE - 1):
            essai(f'vole{i}@example.com', adresse(i), 'Azerty123')
        self.assertFalse(antibruteforce.site_attaque())
        self.assertEqual(essai('awa@example.com', '160.0.0.1', MDP), 'ok')

    def test_les_connexions_reussies_ne_declenchent_pas_le_mode(self):
        for i in range(antibruteforce.SEUIL_ATTAQUE * 2):
            self.assertEqual(essai('awa@example.com', adresse(i), MDP), 'ok')
        self.assertFalse(antibruteforce.site_attaque())

    def test_le_mode_dure_tant_que_l_attaque_dure(self):
        self.vague()
        valeur = antibruteforce.securite().get(antibruteforce.CLE_SITE)
        self.vague(debut=1000, attendu='bloqué')  # refusés d'office, mais toujours comptés
        self.assertGreater(antibruteforce.securite().get(antibruteforce.CLE_SITE), valeur)

    def test_mot_de_passe_oublie_rend_l_acces_pendant_l_attaque(self):
        from django.utils.encoding import force_bytes
        from django.utils.http import urlsafe_base64_encode
        from .tokens import reset_token
        self.vague()
        compte = User.objects.get(email='awa@example.com')
        lien = (f'/api/auth/reinitialiser-mot-de-passe/?uid={urlsafe_base64_encode(force_bytes(compte.pk))}'
                f'&token={reset_token.make_token(compte)}')
        nouveau = 'Nouveau!2026x'
        self.client.post(lien, {'nouveau': nouveau, 'confirmation': nouveau}, REMOTE_ADDR='160.0.0.1')
        self.assertEqual(essai('awa@example.com', '160.0.0.1', nouveau), 'ok')

    def test_lien_d_activation_rend_l_adresse_connue(self):
        from django.utils.encoding import force_bytes
        from django.utils.http import urlsafe_base64_encode
        from .tokens import verification_token
        compte = self.creer('binta@example.com', email_verifie=False)
        self.vague()
        lien = (f'/api/auth/verifier-email/?uid={urlsafe_base64_encode(force_bytes(compte.pk))}'
                f'&token={verification_token.make_token(compte)}')
        self.assertEqual(self.client.get(lien, REMOTE_ADDR='160.0.0.9').status_code, 200)
        self.assertEqual(essai('binta@example.com', '160.0.0.9', MDP), 'ok')

    def test_l_administration_est_protegee_aussi(self):
        from django.contrib import admin
        self.creer('chef@example.com', is_staff=True, is_superuser=True)
        self.vague()
        form = admin.site.login_form(request=RequestFactory().post('/admin/login/', REMOTE_ADDR='160.0.0.1'),
                                     data={'username': 'chef@example.com', 'password': MDP})
        self.assertFalse(form.is_valid())
        self.assertIn('Trop de tentatives', str(form.errors))


@tests_rapides
class InscriptionSansFuiteTests(BaseAPITestCase):
    """SEC-03 : l'inscription ne dit plus quelles adresses ont un compte."""

    def test_adresse_deja_inscrite_meme_reponse(self):
        nouveau = self.poster('inscription', email='binta@example.com', password=MDP)
        self.creer('awa@example.com')
        mail.outbox.clear()
        existant = self.poster('inscription', email='Awa@Example.com', password=MDP, ip='160.0.0.1')
        self.assertEqual(existant.status_code, nouveau.status_code)
        self.assertEqual(set(existant.data), set(nouveau.data))
        self.assertEqual(existant.data['email'], 'awa@example.com')
        self.assertEqual(User.objects.filter(email__iexact='awa@example.com').count(), 1)
        # Le vrai propriétaire est prévenu, avec un lien pour choisir un mot de passe.
        self.assertEqual([m.to for m in mail.outbox], [['awa@example.com']])
        self.assertIn('reinitialiser-mot-de-passe', mail.outbox[0].body)

    def test_compte_pas_encore_active_recoit_un_nouveau_lien(self):
        self.creer('awa@example.com', email_verifie=False)
        mail.outbox.clear()
        self.assertEqual(self.poster('inscription', email='awa@example.com', password=MDP).status_code, 201)
        self.assertIn('verifier-email', mail.outbox[0].body)

    def test_le_mot_de_passe_existant_n_est_pas_change(self):
        self.creer('awa@example.com')
        self.poster('inscription', email='awa@example.com', password='Autre!Mot2026')
        self.assertTrue(User.objects.get(email='awa@example.com').check_password(MDP))

    def test_pas_de_bombardement_du_proprietaire(self):
        self.creer('awa@example.com')
        mail.outbox.clear()
        for i in range(10):
            self.poster('inscription', email='awa@example.com', password=MDP, ip=adresse(i))
        self.assertEqual(len(mail.outbox), 3)  # EMAILS_PAR_HEURE

    def test_adresses_jetables_refusees(self):
        for email in ('robot@yopmail.com', 'robot@mailinator.com', 'robot@eu.guerrillamail.com'):
            r = self.poster('inscription', email=email, password=MDP)
            self.assertEqual(r.status_code, 400, email)
            self.assertIn('jetables', str(r.data))
        self.assertEqual(self.poster('inscription', email='robot@gmail.com', password=MDP).status_code, 201)


@tests_rapides
class PlafondsSiteTests(BaseAPITestCase):
    """SEC-04 : plafonds pour tout le site, qu'aucun changement d'adresse ne contourne."""

    def plafonds(self, **taux):
        patch = mock.patch.dict(SimpleRateThrottle.THROTTLE_RATES, taux)
        patch.start()
        self.addCleanup(patch.stop)

    def test_inscriptions_du_site(self):
        self.plafonds(inscriptions_site='3/hour')
        codes = [self.poster('inscription', email=f'e{i}@example.com', password=MDP, ip=adresse(i)).status_code
                 for i in range(4)]
        self.assertEqual(codes, [201, 201, 201, 429])

    def test_emails_de_verification_du_site(self):
        self.plafonds(emails_verification_site='2/day')
        for i in range(4):
            self.assertEqual(self.poster('inscription', email=f'e{i}@example.com', password=MDP,
                                         ip=adresse(i)).status_code, 201)
        self.assertEqual(len(mail.outbox), 2)

    def test_les_liens_mot_de_passe_oublie_ont_leur_propre_reserve(self):
        self.plafonds(emails_verification_site='2/day', emails_reinitialisation_site='2/day')
        for i in range(5):  # vague de fausses inscriptions : la part des activations est vide
            self.poster('inscription', email=f'e{i}@example.com', password=MDP, ip=adresse(i))
        self.creer('awa@example.com')
        self.creer('binta@example.com')
        self.creer('chloe@example.com')
        mail.outbox.clear()
        for i, email in enumerate(('awa@example.com', 'binta@example.com', 'chloe@example.com')):
            r = self.poster('mot-de-passe-oublie', email=email, ip=adresse(100 + i))
            self.assertEqual(r.status_code, 200)  # réponse habituelle, même au-delà du plafond
        self.assertEqual(len(mail.outbox), 2)


@tests_rapides
class MotDePasseFuiteTests(BaseAPITestCase):
    """SEC-05 : refuser les mots de passe déjà publiés dans une fuite (« credential stuffing »)."""

    def setUp(self):
        super().setUp()
        patch = override_settings(VERIFIER_MOTS_DE_PASSE_FUITES=True)
        patch.enable()
        self.addCleanup(patch.disable)

    def reponse(self, texte='', erreur=None):
        get = mock.patch.object(validateurs.requests, 'get').start()
        self.addCleanup(mock.patch.stopall)
        if erreur:
            get.side_effect = erreur
        else:
            get.return_value = mock.Mock(text=texte, raise_for_status=mock.Mock())
        return get

    def test_mot_de_passe_fuite_refuse_sans_jamais_l_envoyer(self):
        # SHA-1 de « Motdepasse!2026 » : 5 caractères envoyés, la suite comparée ici.
        import hashlib
        empreinte = hashlib.sha1(MDP.encode()).hexdigest().upper()
        get = self.reponse(f'0123456789ABCDEF0123456789ABCDEF012:3\r\n{empreinte[5:]}:42\r\n')
        r = self.poster('inscription', email='awa@example.com', password=MDP)
        self.assertEqual(r.status_code, 400)
        self.assertIn('fuite', str(r.data))
        url = get.call_args.args[0]
        self.assertTrue(url.endswith('/range/' + empreinte[:5]), url)
        self.assertNotIn(MDP, str(get.call_args))
        self.assertNotIn(empreinte[5:], str(get.call_args))

    def test_remplissage_a_zero_accepte(self):
        import hashlib
        empreinte = hashlib.sha1(MDP.encode()).hexdigest().upper()
        self.reponse(f'{empreinte[5:]}:0\r\n')  # ligne de remplissage (Add-Padding)
        self.assertEqual(self.poster('inscription', email='awa@example.com', password=MDP).status_code, 201)

    def test_service_en_panne_inscription_possible(self):
        self.reponse(erreur=requests.Timeout())
        with self.assertLogs('authentification.validateurs', 'WARNING'):
            self.assertEqual(self.poster('inscription', email='awa@example.com', password=MDP).status_code, 201)

    def test_changement_de_mot_de_passe_controle_aussi(self):
        import hashlib
        compte = self.creer('awa@example.com', 'Ancien!Mot2026')
        nouveau = 'Nouveau!Mot2026'
        self.reponse(f'{hashlib.sha1(nouveau.encode()).hexdigest().upper()[5:]}:7\r\n')
        self.api.force_authenticate(compte)
        r = self.api.post('/api/auth/change-password/',
                          {'old_password': 'Ancien!Mot2026', 'new_password': nouveau}, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertIn('fuite', str(r.data))
