"""FX-03 : chaque action publique a son propre compteur."""
import re

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from config.outils_tests import tests_rapides

User = get_user_model()
MDP = 'Motdepasse!2026'


class BaseAPITestCase(TestCase):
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
class CompteursSeparesTests(BaseAPITestCase):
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

    def test_les_inscriptions_refusees_ne_bloquent_pas_les_autres(self):
        for i in range(25):
            self.assertEqual(self.poster('inscription', email=f'e{i}@example.com', password='12345678').status_code, 400)
        self.assertEqual(self.poster('inscription', email='awa@example.com', password=MDP).status_code, 201)
        # … mais un robot ne peut pas essayer sans fin. Une adresse déjà inscrite reçoit la même
        # réponse qu'une nouvelle (SEC-03) et compte comme une inscription : 19 places restent.
        codes = [self.poster('inscription', email='awa@example.com', password=MDP).status_code for _ in range(20)]
        self.assertEqual(codes, [201] * 19 + [429])
        codes = [self.poster('inscription', email='x', password=MDP).status_code for _ in range(15)]
        self.assertEqual(codes, [400] * 14 + [429])  # 60 essais au total, même refusés

    def test_l_attente_annoncee_est_juste(self):
        for _ in range(60):
            self.poster('inscription', email='x', password='x')
        r = self.poster('inscription', email='awa@example.com', password=MDP)
        self.assertEqual(r.status_code, 429)
        self.assertTrue(3500 < int(r['Retry-After']) <= 3600, r['Retry-After'])

    def test_limite_aussi_un_utilisateur_connecte(self):
        # Avec un jeton valide, l'ancienne limite « anonyme » ne s'appliquait plus du tout.
        jeton = str(RefreshToken.for_user(self.creer()).access_token)
        codes = [self.poster('inscription', email=f'robot{i}@example.com', password=MDP, jeton=jeton).status_code
                 for i in range(21)]
        self.assertEqual(codes[-1], 429)

    def test_emails_plafonnes_par_jour_et_par_adresse(self):
        # Trois portes envoient des emails : elles partagent un plafond, pour qu'une seule
        # adresse ne puisse pas vider le quota gratuit de Brevo (300 emails par jour).
        cache.set('throttle_emails_jour_41.0.0.1', 60, 86400)
        for route in ('inscription', 'mot-de-passe-oublie', 'renvoyer-verification'):
            self.assertEqual(self.poster(route, email='c@example.com', password=MDP).status_code, 429, route)
        self.assertEqual(self.poster('inscription', ip='41.0.0.2', email='c@example.com', password=MDP).status_code, 201)


@tests_rapides
class EmailsParDestinataireTests(BaseAPITestCase):
    """FX-04 : noyer la boîte de quelqu'un ne doit pas être possible, même avec beaucoup d'adresses."""
    def test_dix_demandes_depuis_dix_adresses_trois_emails(self):
        self.creer()
        reponses = [self.poster('mot-de-passe-oublie', ip=f'102.0.0.{i}', email=e)
                    for i, e in enumerate(['awa@example.com', 'AWA@example.com'] * 5)]
        self.assertEqual(len(mail.outbox), 3)
        temoin = self.poster('mot-de-passe-oublie', ip='102.0.0.99', email='inconnu@example.com')
        for r in reponses:
            self.assertEqual((r.status_code, r.data), (temoin.status_code, temoin.data))
        # Le plafond d'une personne n'empêche pas les autres de recevoir leur email.
        self.creer('binta@example.com')
        self.poster('mot-de-passe-oublie', email='binta@example.com')
        self.assertEqual(len(mail.outbox), 4)

    def test_les_deux_types_d_email_partagent_le_plafond(self):
        self.creer(email_verifie=False)
        for i in range(5):
            self.poster('renvoyer-verification', ip=f'102.0.0.{i}', email='awa@example.com')
            self.poster('mot-de-passe-oublie', ip=f'102.0.1.{i}', email='awa@example.com')
        self.assertEqual(len(mail.outbox), 3)

    def test_demander_sans_effet_ne_consomme_rien(self):
        # Un compte déjà vérifié ne reçoit pas de lien de vérification : demander ce lien à sa
        # place ne doit pas épuiser son droit à « Mot de passe oublié ».
        self.creer()
        for i in range(10):
            self.poster('renvoyer-verification', ip=f'102.0.0.{i}', email='awa@example.com')
        self.poster('mot-de-passe-oublie', email='awa@example.com')
        self.assertEqual(len(mail.outbox), 1)

    def test_les_liens_deja_recus_restent_valables(self):
        # L'attaquant épuise les 3 envois : la victime a donc un lien valable dans sa boîte.
        self.creer()
        for i in range(10):
            self.poster('mot-de-passe-oublie', ip=f'102.0.0.{i}', email='awa@example.com')
        lien = re.search(r'https?://\S+uid=\S+', mail.outbox[0].body).group(0)
        self.assertContains(self.client.get(lien), 'name="nouveau"')
