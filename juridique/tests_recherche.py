from types import SimpleNamespace

from django.db import connection
from django.test.utils import CaptureQueriesContext

from .models import Conversation, LogEchecRAG
from .outils_tests import IATestCase
from .services import rag_service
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


class ClassementDesPassagesTests(IATestCase):
    MARIAGE = 'Quelles sont les conditions pour se marier au Burkina Faso ?'

    def setUp(self):
        super().setUp()
        self.conversation = Conversation.objects.create(utilisateur=self.user)
        self.modele = rag_service.EmbeddingService.return_value.generer_embedding

    def corpus(self):
        """10 passages du Code pénal « du Burkina Faso », et le bon passage chargé en dernier."""
        for i in range(10):
            self.texte_de_loi('Code Pénal du Burkina Faso', f'Table des matières {i}', 'p.pdf', 0.1)
        self.texte_de_loi('Code de la Famille', 'Les futurs époux se marient devant le maire',
                          'f.pdf', 0.42)

    def test_bon_passage_garde_malgre_burkina_faso(self):
        self.corpus()
        self.rag().repondre(self.MARIAGE, self.conversation)
        self.assertIn('futurs époux', self.envoye())
        self.assertNotIn('Table des matières', self.envoye())

    def test_recherche_par_mots_en_francais_et_classee(self):
        self.corpus()
        self.texte_de_loi('Travail', 'Un licenciement. ' + 'Autre sujet sans rapport. ' * 30, 't.pdf', 0.0)
        self.texte_de_loi('Travail', 'Le salarié licencié reçoit une indemnité de licenciement', 't.pdf', 0.0)
        trouves = self.rag()._chercher_par_mots("J'ai été licencié, quelle indemnité ?")
        self.assertEqual(len(trouves), 2)
        self.assertIn('salarié licencié', trouves[0].contenu)

    def test_colonne_deja_calculee_reutilisee(self):
        with CaptureQueriesContext(connection) as requetes:
            self.rag()._chercher_par_mots(self.MARIAGE)
        self.assertNotIn('to_tsvector', requetes[-1]['sql'])

    def test_question_sans_mot_utile(self):
        self.corpus()
        for question in ('Quel cas ?', '???', "& | ! ( ) : * ' \\ <->", '👍'):
            with self.subTest(question):
                self.assertEqual(self.rag()._chercher_par_mots(question), [])
                self.rag()._chercher_contexte(question)

    def test_panne_des_vecteurs_journalisee_et_relayee_par_les_mots(self):
        self.corpus()
        self.modele.side_effect = RuntimeError('modèle cassé')
        with self.assertLogs('juridique.services.rag_service', 'ERROR') as journal:
            trouves = self.rag()._chercher_contexte('Que doivent faire les futurs époux ?')
        self.assertIn('Recherche vectorielle en échec', journal.output[0])
        self.assertIn('futurs époux', trouves[0].contenu)

    def test_fusion_par_le_rang(self):
        a, b, c = (SimpleNamespace(id=i) for i in 'abc')
        # b est 2e partout : il passe devant a et c, 1ers d'une seule liste.
        self.assertEqual(RAGService._fusionner([[a, b], [c, b]])[0], b)

    def test_score_max_mesure_et_question_faible_notee(self):
        self.texte_de_loi('Famille', 'Les époux se marient', 'f.pdf', 0.2)
        self.rag().repondre('Qui peut se marier ?', self.conversation)
        self.assertAlmostEqual(LogEchecRAG.objects.get().score_max, 0.2, places=3)

    def test_textes_retires_ne_cachent_pas_les_autres(self):
        # L'index HNSW ne propose que 40 passages, puis PostgreSQL enlève ceux des textes retirés.
        for i in range(60):
            self.texte_de_loi('Retiré', f'Vieux texte {i}', 'retire.pdf', 0.9 + i / 1000, indexe=False)
        en_vigueur = self.texte_de_loi('Famille', 'Texte en vigueur', 'f.pdf', 0.6)
        with connection.cursor() as c:  # une petite base de test n'utiliserait pas l'index
            c.execute('SET LOCAL enable_seqscan = off; SET LOCAL enable_sort = off')
        self.assertEqual(self.rag()._chercher_par_sens('question'), [en_vigueur])

    def test_bonne_question_non_notee(self):
        self.corpus()
        self.rag().repondre(self.MARIAGE, self.conversation)
        self.assertFalse(LogEchecRAG.objects.exists())
