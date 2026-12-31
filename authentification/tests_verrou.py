"""FX-05 : le verrou arrête l'attaquant sans enfermer la victime dehors."""
from concurrent.futures import ThreadPoolExecutor

from django.contrib import admin
from django.core.cache import cache
from django.db import connections
from django.test import RequestFactory, TransactionTestCase
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from config.outils_tests import tests_rapides

from . import antibruteforce
from .tests_limites import MDP, BaseAPITestCase
from .tokens import reset_token

VICTIME, ATTAQUANT, NOUVELLE = '41.0.0.1', '197.0.0.1', '160.0.0.1'


class ScenariosVerrou:
    """Mêmes scénarios pour l'API et pour l'administration."""
    def attaque_repartie(self):
        for i in range(10):
            for _ in range(5):
                self.assertNotEqual(self.essai(f'102.0.0.{i}', 'faux'), 'ok')

    def test_l_attaquant_est_bloque_mais_pas_la_victime(self):
        for _ in range(5):
            self.assertEqual(self.essai(ATTAQUANT, 'faux'), 'refusé')
        self.assertEqual(self.essai(ATTAQUANT, MDP), 'bloqué')
        self.assertEqual(self.essai(VICTIME, MDP), 'ok')
        self.assertEqual(self.essai(ATTAQUANT, MDP), 'bloqué')  # le succès de la victime ne l'aide pas

    def test_les_essais_refuses_ne_comptent_plus(self):
        for _ in range(100):
            self.essai(ATTAQUANT, 'faux')
        self.assertEqual(self.essai(NOUVELLE, MDP), 'ok')  # une seule adresse ne bloque jamais le compte

    def test_attaque_repartie_bloque_le_compte(self):
        self.attaque_repartie()
        self.assertEqual(self.essai(NOUVELLE, MDP), 'bloqué')

    def test_adresse_connue_epargnee_par_l_attaque_repartie(self):
        self.assertEqual(self.essai(VICTIME, MDP), 'ok')
        self.attaque_repartie()
        self.assertEqual(self.essai(VICTIME, MDP), 'ok')
        self.assertEqual(self.essai(NOUVELLE, MDP), 'bloqué')

    def test_reinitialiser_le_mot_de_passe_leve_les_deux_blocages(self):
        for _ in range(5):
            self.essai(VICTIME, 'faux')
        self.attaque_repartie()
        self.assertEqual(self.essai(VICTIME, MDP), 'bloqué')
        self.compte.refresh_from_db()
        lien = (f'/api/auth/reinitialiser-mot-de-passe/?uid={urlsafe_base64_encode(force_bytes(self.compte.pk))}'
                f'&token={reset_token.make_token(self.compte)}')
        nouveau = 'Nouveau!2026x'
        self.client.post(lien, {'nouveau': nouveau, 'confirmation': nouveau}, REMOTE_ADDR=VICTIME)
        self.assertEqual(self.essai(VICTIME, nouveau), 'ok')
        # L'attaque reprend aussitôt : la victime, elle, garde son accès.
        self.attaque_repartie()
        self.assertEqual(self.essai(VICTIME, nouveau), 'ok')

    def test_quatre_erreurs_puis_un_succes_repartent_de_zero(self):
        for _ in range(2):
            for _ in range(4):
                self.assertEqual(self.essai(VICTIME, 'faux'), 'refusé')
            self.assertEqual(self.essai(VICTIME, MDP), 'ok')


@tests_rapides
class VerrouAPITests(ScenariosVerrou, BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.compte = self.creer()

    def essai(self, ip, mdp):
        from .serializers import CustomTokenObtainPairSerializer
        s = CustomTokenObtainPairSerializer(
            data={'email': 'Awa@example.com', 'password': mdp},
            context={'request': RequestFactory().post('/', REMOTE_ADDR=ip)})
        if s.is_valid():
            return 'ok'
        return 'bloqué' if 'Trop de tentatives' in str(s.errors) else 'refusé'

    def test_plusieurs_comptes_derriere_la_meme_adresse(self):
        # Limite « 5 par minute » : par personne, et non pour tout un quartier.
        for i in range(8):
            self.creer(f'eleve{i}@example.com')
        for i in range(8):
            r = self.poster('connexion', email=f'eleve{i}@example.com', password=MDP)
            self.assertEqual(r.status_code, 200)
        # Un robot qui essaie beaucoup de comptes depuis une adresse est tout de même arrêté.
        codes = [self.poster('connexion', email=f'x{i}@example.com', password='faux').status_code for i in range(13)]
        self.assertEqual(codes, [400] * 12 + [429])


@tests_rapides
class VerrouAdminTests(ScenariosVerrou, BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.compte = self.creer(is_staff=True, is_superuser=True)

    def essai(self, ip, mdp):
        requete = RequestFactory().post('/admin/login/', REMOTE_ADDR=ip)
        form = admin.site.login_form(request=requete, data={'username': 'awa@example.com', 'password': mdp})
        if form.is_valid():
            return 'ok'
        return 'bloqué' if 'Trop de tentatives' in str(form.errors) else 'refusé'


class VerrouSimultaneTests(TransactionTestCase):
    def test_essais_simultanes_pas_plus_de_cinq_mots_de_passe_verifies(self):
        antibruteforce.securite().clear()

        def essai(_):
            try:
                return antibruteforce.demander_essai('awa@example.com', ATTAQUANT) == 0
            finally:
                connections.close_all()

        with ThreadPoolExecutor(8) as pool:
            self.assertEqual(sum(pool.map(essai, range(40))), 5)

    def test_cles_sans_adresse_en_clair(self):
        antibruteforce.securite().clear()
        antibruteforce.demander_essai('awa@example.com', ATTAQUANT)
        from django.db import connection
        with connection.cursor() as c:
            c.execute('SELECT cache_key FROM fasox_cache_securite')
            cles = ' '.join(l[0] for l in c.fetchall())
        self.assertIn('login_', cles)
        self.assertNotIn('awa', cles)
        self.assertNotIn(ATTAQUANT, cles)


class CacheSepareTests(TransactionTestCase):
    """SEC-08 : remplir le cache ordinaire n'efface plus les verrous de connexion."""

    def test_saturer_le_cache_ordinaire_ne_libere_pas_l_attaquant(self):
        from django.core.cache import caches
        securite = antibruteforce.securite()
        self.assertIsNot(securite, caches['default'])
        securite.clear()
        for _ in range(antibruteforce.MAX_ECHECS):
            antibruteforce.demander_essai('awa@example.com', ATTAQUANT)
        self.assertTrue(antibruteforce.demander_essai('awa@example.com', ATTAQUANT))
        # Le robot change d'adresse à chaque demande : une entrée de plus par adresse, jusqu'à
        # vider le cache ordinaire. On simule le pire : tout ce cache est effacé.
        caches['default'].clear()
        self.assertTrue(antibruteforce.demander_essai('awa@example.com', ATTAQUANT))
