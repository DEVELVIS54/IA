"""FX-08 : règles de mot de passe appliquées partout, et espaces traités partout pareil."""
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from rest_framework_simplejwt.tokens import RefreshToken

from config.outils_tests import tests_rapides

from .tests_limites import MDP, BaseAPITestCase, User
from .tokens import reset_token


@tests_rapides
class ReglesMotDePasseTests(BaseAPITestCase):
    FAIBLES = {'12345678': 'courant', 'password': 'courant', '918273645546': 'numérique'}

    def connexion(self, mdp, email='awa@example.com'):
        return self.poster('connexion', email=email, password=mdp).status_code

    def reinitialiser(self, user, mdp):
        lien = (f'/api/auth/reinitialiser-mot-de-passe/?uid={urlsafe_base64_encode(force_bytes(user.pk))}'
                f'&token={reset_token.make_token(user)}')
        return self.client.post(lien, {'nouveau': mdp, 'confirmation': mdp})

    def test_inscription_refuse_les_mots_de_passe_faibles(self):
        for mdp, mot in self.FAIBLES.items():
            r = self.poster('inscription', email='awa@example.com', password=mdp)
            self.assertEqual(r.status_code, 400, mdp)
            self.assertIn(mot, ' '.join(r.data['password']))
        r = self.poster('inscription', email='ouedraogo@example.com', password='ouedraogo1')
        self.assertEqual(r.status_code, 400)  # trop proche de l'adresse
        self.assertEqual(User.objects.count(), 0)

    def test_changement_refuse_les_mots_de_passe_faibles(self):
        jeton = str(RefreshToken.for_user(self.creer()).access_token)
        for mdp, mot in self.FAIBLES.items():
            r = self.poster('change-password', jeton=jeton, old_password=MDP, new_password=mdp)
            self.assertEqual(r.status_code, 400, mdp)
            self.assertIn(mot, ' '.join(r.data['new_password']))

    def test_reinitialisation_refuse_les_mots_de_passe_faibles(self):
        user = self.creer()
        for mdp, mot in self.FAIBLES.items():
            self.assertContains(self.reinitialiser(user, mdp), mot, status_code=400)

    def test_un_compte_existant_au_mot_de_passe_faible_se_connecte_toujours(self):
        self.creer(mdp='12345678')
        self.assertEqual(self.connexion('12345678'), 200)

    def test_espace_final_apres_reinitialisation(self):
        self.assertEqual(self.reinitialiser(self.creer(), 'Fin espace!9 ').status_code, 200)
        self.assertEqual(self.connexion('Fin espace!9 '), 200)
        self.assertEqual(self.connexion('Fin espace!9'), 200)

    def test_anciens_comptes_avec_ou_sans_espace_enregistree(self):
        self.creer(mdp='Fin espace!9')                             # espace retirée par l'ancienne API
        self.assertEqual(self.connexion('Fin espace!9 '), 200)
        u = self.creer('b@example.com', mdp='Fin espace!9 ')       # gardée par l'ancien formulaire
        self.assertEqual(self.connexion('Fin espace!9 ', 'b@example.com'), 200)
        jeton = str(RefreshToken.for_user(u).access_token)
        r = self.poster('change-password', jeton=jeton, old_password='Fin espace!9 ', new_password=MDP + ' ')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.connexion(MDP, 'b@example.com'), 200)
