from .models import Conversation
from .outils_tests import morceau, reponse_ia
from .tests_questions import QuestionTestCase, lire_flux

# 403 aujourd'hui, 429 avec config/erreurs.py (ticket FX-07).
REFUS = (403, 429)


class QuotaQuestionsTests(QuestionTestCase):
    def test_trente_questions_au_total_sur_les_deux_adresses(self):
        self.create.side_effect = lambda **options: [morceau('Oui.')] if options.get('stream') else reponse_ia('Oui.')
        for i in range(15):
            self.assertEqual(self.ask(f'Question {i} ?').status_code, 200)
            reponse = self.flux(f'Question {i} ?')
            self.assertEqual(reponse.status_code, 200)
            lire_flux(reponse)
        conversations = Conversation.objects.count()
        self.assertIn(self.ask('Une de trop ?').status_code, REFUS)
        self.assertIn(self.flux('Une de trop ?').status_code, REFUS)
        self.assertEqual(Conversation.objects.count(), conversations)

    def test_panne_de_l_ia_non_decomptee(self):
        self.create.side_effect = RuntimeError('panne')
        for i in range(20):
            self.assertEqual(self.ask(f'Question {i} ?').status_code, 503)
            lire_flux(self.flux(f'Question {i} ?'))
        self.create.side_effect = None
        for i in range(30):  # le quota est resté entier, ni plus ni moins
            self.assertEqual(self.ask(f'Essai {i} ?').status_code, 200)
        self.assertIn(self.ask('Une de trop ?').status_code, REFUS)

    def test_reponse_commencee_ou_vide_decomptee(self):
        # L'IA a travaillé, donc l'essai a coûté : sinon, provoquer une coupure donnerait des essais sans fin.
        def coupe():
            yield morceau('Le début')
            raise RuntimeError('coupure')

        for i in range(15):
            self.create.side_effect = lambda **_: coupe()
            lire_flux(self.flux(f'Question {i} ?'))
            self.create.side_effect = lambda **_: reponse_ia('')
            self.assertEqual(self.ask(f'Question {i} ?').status_code, 503)
        self.assertIn(self.ask('Une de trop ?').status_code, REFUS)

    def test_question_invalide_non_decomptee(self):
        for _ in range(20):
            self.assertEqual(self.ask('').status_code, 400)
            self.assertEqual(self.flux('a' * 2001).status_code, 400)
        self.assertEqual(self.ask().status_code, 200)
