"""FX-03 : chaque action publique a son propre compteur."""
import time

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from config.outils_tests import tests_rapides

User = get_user_model()
MDP = 'Motdepasse!2026'


class BaseAPI(TestCase):
    """Petit client : self.poster('connexion', email=..., ip='41.0.0.1')."""
    def setUp(self):
        cache.clear()
        self.api = APIClient()

    def poster(self, route, ip='41.0.0.1', jeton=None, **corps):
        entetes = {'HTTP_AUTHORIZATION': f'Bearer {jeton}'} if jeton else {}
        return self.api.post(f'/api/auth/{route}/', corps, format='json', REMOTE_ADDR=ip, **entetes)

    def creer(self, email='awa@example.com', mdp=MDP, **champs):
        champs = {'username': email, 'email_verifie': True, **champs}
        return User.objects.create_user(email=email, password=mdp, **champs)


@tests_rapides
class CompteursSeparesTests(BaseAPI):
    def test_renouvellements_ne_bloquent_ni_l_inscription_ni_le_suivant(self):
        refresh = str(RefreshToken.for_user(self.creer()))
        for _ in range(20):
            self.assertEqual(self.poster('refresh', refresh=refresh).status_code, 200)
        self.assertEqual(self.poster('inscription', email='binta@example.com', password=MDP).status_code, 201)
        self.assertEqual(self.poster('refresh', refresh=refresh).status_code, 200)

    def test_une_classe_entiere_peut_s_inscrire_depuis_la_meme_adresse(self):
        codes = [self.poster('inscription', email=f'eleve{i}@example.com', password=MDP).status_code
                 for i in range(21)]
        self.assertEqual(codes, [201] * 20 + [429])

    def test_limite_aussi_un_utilisateur_connecte(self):
        # Avec un jeton valide, l'ancienne limite « anonyme » ne s'appliquait plus du tout.
        jeton = str(RefreshToken.for_user(self.creer()).access_token)
        codes = [self.poster('inscription', email=f'robot{i}@example.com', password=MDP, jeton=jeton).status_code
                 for i in range(21)]
        self.assertEqual(codes[-1], 429)

    def test_emails_plafonnes_par_jour_et_par_adresse(self):
        # Trois portes envoient des emails : elles partagent un plafond, pour qu'une seule
        # adresse ne puisse pas vider le quota gratuit de Brevo (300 emails par jour).
        cache.set('throttle_emails_jour_41.0.0.1', [time.time()] * 60, 86400)
        for route in ('inscription', 'mot-de-passe-oublie', 'renvoyer-verification'):
            self.assertEqual(self.poster(route, email='c@example.com', password=MDP).status_code, 429, route)
        self.assertEqual(self.poster('inscription', ip='41.0.0.2', email='c@example.com', password=MDP).status_code, 201)
