from .models import Conversation
from .tests_questions import QuestionTestCase, lire_flux

# 403 aujourd'hui, 429 avec config/erreurs.py (ticket FX-07).
REFUS = (403, 429)


class QuotaQuestionsTests(QuestionTestCase):
    def test_trente_questions_au_total_sur_les_deux_adresses(self):
        self.create.side_effect = RuntimeError('panne')  # réponse immédiate
        for i in range(15):
            self.assertEqual(self.ask(f'Question {i} ?').status_code, 503)
            reponse = self.flux(f'Question {i} ?')
            self.assertEqual(reponse.status_code, 200)
            lire_flux(reponse)
        conversations = Conversation.objects.count()
        self.assertIn(self.ask('Une de trop ?').status_code, REFUS)
        self.assertIn(self.flux('Une de trop ?').status_code, REFUS)
        self.assertEqual(Conversation.objects.count(), conversations)

    def test_question_invalide_non_decomptee(self):
        for _ in range(20):
            self.assertEqual(self.ask('').status_code, 400)
            self.assertEqual(self.flux('a' * 2001).status_code, 400)
        self.assertEqual(self.ask().status_code, 200)
