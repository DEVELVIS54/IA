from .models import Conversation
from .outils_tests import IATestCase
from .services.rag_service import RAGService

QUESTIONS_JURIDIQUES = """Bonjour, quelle est la peine prévue pour un vol simple ?
Quelles peines pour vol?
Quelles sont les règles du bail commercial au Burkina ?
Quelles sont les règles du contrat de transport de marchandises ?
Quels sont les droits des jeunes travailleurs apprentis ?
Quelle est la superficie minimale pour construire une maison ?
Que risque un médecin en cas de faute grave ?
Mon employeur refuse mon congé de santé, que faire ?
Combien de jours de congé, y compris les jours fériés ?
Article 71 code travail
Droit de grève
Merci de m'expliquer la procédure de saisie sur salaire
Bonsoir, mon mari me frappe
Et pour un CDD ?""".splitlines()

POLITESSES = """Bonjour
Bonjour !
Salut, ça va ?
Bonsoir, comment vas-tu ?
Merci beaucoup
Merci, c'est très clair pour moi
D'accord, merci à toi
Qui es-tu ?
Qui t'a créé ?
Ok, compris
Au revoir et bonne journée à vous""".splitlines()


class QuestionOuPolitesseTests(IATestCase):
    def test_question_juridique_toujours_cherchee(self):
        for question in QUESTIONS_JURIDIQUES:
            with self.subTest(question):
                self.assertFalse(self.rag()._est_conversationnel(question))

    def test_politesse_sans_recherche(self):
        for question in POLITESSES:
            with self.subTest(question):
                self.assertTrue(self.rag()._est_conversationnel(question))

    def test_raccourci_hors_contexte_supprime(self):
        self.assertFalse(hasattr(RAGService, '_est_hors_contexte'))

    def test_loi_envoyee_pour_une_question_polie(self):
        self.texte_de_loi(contenu='Article 450 : le vol')
        conversation = Conversation.objects.create(utilisateur=self.user)
        self.rag().repondre(QUESTIONS_JURIDIQUES[0], conversation)
        self.assertIn('Article 450 : le vol', self.envoye())
