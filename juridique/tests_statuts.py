import gzip
import json
import tempfile
from io import StringIO
from pathlib import Path

from django.core.management import call_command
from django.test import TestCase

from .management.commands.indexer_nouveaux import NOUVEAUX
from .models import ChunkDocument, Conversation, DocumentJuridique
from .outils_tests import IATestCase, morceau, reponse_ia, vecteur
from .services.rag_service import SYSTEM_PROMPT
from .services.statuts_textes import titre_origine

PENAL = 'documents_juridiques/Code_Penal.pdf'
CONSTITUTION = 'documents_juridiques/Constitution_Burkina_Faso.pdf'
EXTRAIT_2004 = 'documents_juridiques/Code_du_Travail_2008.pdf'
QUESTION = 'Quelle est la peine prévue pour un vol simple ?'


class ChargerCorpusStatutsTests(TestCase):
    """Le site en ligne a déjà ses textes : la commande doit quand même corriger les titres."""

    def setUp(self):
        self.penal = DocumentJuridique.objects.create(
            titre='Code Pénal du Burkina Faso', categorie='code_penal', fichier=PENAL, indexe=True)
        self.extrait = DocumentJuridique.objects.create(
            titre='Code du Travail 2008', categorie='code_travail', fichier=EXTRAIT_2004, indexe=True)
        self.travail = DocumentJuridique.objects.create(
            titre='Code du Travail du Burkina Faso', categorie='code_travail', fichier='autre.pdf', indexe=True)
        for d in (self.penal, self.extrait, self.travail):
            ChunkDocument.objects.create(document=d, contenu='Article', embedding=vecteur())

    def charger(self, **options):
        call_command('charger_corpus', stdout=StringIO(), **options)
        return list(DocumentJuridique.objects.order_by('id').values_list('titre', 'indexe'))

    def test_base_deja_remplie_corrigee_une_seule_fois(self):
        premiere = self.charger()
        self.assertEqual(premiere[0], (
            'Code Pénal du Burkina Faso (version de 1996, abrogé par la loi 025-2018/AN)', True))
        self.assertEqual(premiere[2], ('Code du Travail du Burkina Faso', True))
        self.assertEqual(self.charger(), premiere)
        self.assertEqual(ChunkDocument.objects.count(), 3)

    def test_titre_origine_retrouvable(self):
        self.charger()
        self.penal.refresh_from_db()
        self.assertEqual(titre_origine(self.penal), 'Code Pénal du Burkina Faso')

    def test_extrait_de_2004_retire_sans_rien_supprimer(self):
        self.charger()
        self.extrait.refresh_from_db()
        self.assertFalse(self.extrait.indexe)
        self.assertIn('abrogée', self.extrait.titre)
        self.assertEqual(self.extrait.chunks.count(), 1)
        self.assertNotIn(EXTRAIT_2004, [chemin for chemin, _, _ in NOUVEAUX])

    def test_base_vide_chargee_avec_les_statuts(self):
        DocumentJuridique.objects.all().delete()
        with tempfile.TemporaryDirectory() as dossier:
            chemin = Path(dossier) / 'corpus.json.gz'
            with gzip.open(chemin, 'wt', encoding='utf-8') as f:
                json.dump({
                    'documents': [{'id': 1, 'titre': 'Code Pénal', 'categorie': 'code_penal', 'fichier': PENAL}],
                    'chunks': [{'document_id': 1, 'contenu': 'x', 'numero_page': 0, 'embedding': vecteur()}],
                }, f)
            self.assertIn('abrogé', self.charger(fichier=str(chemin))[0][0])


class StatutDansLesReponsesTests(IATestCase):
    def setUp(self):
        super().setUp()
        self.texte_de_loi('Code Pénal du Burkina Faso', 'Article 450 : vol', PENAL)
        call_command('charger_corpus', stdout=StringIO())
        self.conversation = Conversation.objects.create(utilisateur=self.user)

    def test_statut_envoye_a_l_ia(self):
        self.rag().repondre(QUESTION, self.conversation)
        self.assertIn('1996', self.envoye())
        self.assertIn('abrogé par la loi 025-2018/AN', self.envoye())

    def test_consignes_obligent_a_prevenir(self):
        from documents.views import SYSTEME_ANALYSE
        for consignes in (SYSTEM_PROMPT, SYSTEME_ANALYSE):
            self.assertIn('abrogé par', consignes)
            self.assertIn("préviens l'utilisateur", consignes.lower())

    def test_utilisateur_prevenu_meme_si_l_ia_oublie(self):
        self.create.return_value = reponse_ia("L'article 450 du Code pénal prévoit 1 à 5 ans.")
        self.assertIn('abrogé par la loi 025-2018/AN', self.rag().repondre(QUESTION, self.conversation))

        self.create.return_value = [morceau("L'article 450 du Code"), morceau(' pénal prévoit 1 à 5 ans.')]
        flux = ''.join(self.rag().repondre_stream(QUESTION, self.conversation))
        self.assertIn('025-2018/AN', flux)
        self.assertIn('025-2018/AN', self.conversation.messages.last().contenu)

    def test_utilisateur_prevenu_meme_si_la_reponse_est_coupee(self):
        def coupe():
            yield morceau("L'article 450 du Code pénal prévoit")
            raise RuntimeError('coupure')

        # L'IA tombe en panne au milieu : l'avertissement est affiché et enregistré.
        self.create.return_value = coupe()
        recus = []
        with self.assertRaises(RuntimeError):
            for evenement in self.rag().repondre_stream(QUESTION, self.conversation):
                recus.append(evenement)
        self.assertIn('025-2018/AN', recus[-1])
        self.assertEqual(self.conversation.messages.last().contenu.count('025-2018/AN'), 1)

        # L'utilisateur ferme l'onglet : l'avertissement est dans la réponse gardée.
        self.create.return_value = coupe()
        flux = self.rag().repondre_stream(QUESTION, self.conversation)
        next(flux)
        flux.close()
        self.assertEqual(self.conversation.messages.last().contenu.count('025-2018/AN'), 1)

    def test_pas_de_doublon_si_l_ia_a_prevenu(self):
        texte = "Attention, le Code pénal de 1996 est abrogé par la loi 025-2018/AN. Article 450…"
        self.create.return_value = reponse_ia(texte)
        self.assertEqual(self.rag().repondre(QUESTION, self.conversation), texte)

    def test_prevenu_si_l_ia_attribue_l_article_a_la_nouvelle_loi(self):
        # Citer le numéro de la nouvelle loi n'est pas prévenir : l'article reste celui de 1996.
        self.create.return_value = reponse_ia("Selon l'article 449 du Code pénal (loi n° 025-2018/AN), le vol est puni.")
        self.assertIn('celui de 1996, abrogé', self.rag().repondre(QUESTION, self.conversation))

    def test_prevenu_pour_la_constitution_de_2012(self):
        self.texte_de_loi('Constitution du Burkina Faso', 'Article 35 : langue officielle', CONSTITUTION, 0.9)
        call_command('charger_corpus', stdout=StringIO())
        self.create.return_value = reponse_ia("Selon l'article 35 de la Constitution, c'est le français.")
        reponse = self.rag().repondre('Quelle est la langue officielle du Burkina Faso ?', self.conversation)
        self.assertIn('version de 2012, à vérifier', self.envoye())
        self.assertIn('version de 2012. Elle a pu être modifiée', reponse)

    def test_pas_d_avertissement_hors_sujet(self):
        # Le texte pénal a été envoyé, mais la réponse parle d'un autre code.
        self.create.return_value = reponse_ia("L'article 71 du Code du travail prévoit un préavis.")
        self.assertNotIn('025-2018', self.rag().repondre(QUESTION, self.conversation))

    def test_texte_retire_jamais_envoye_meme_reindexe(self):
        extrait = self.texte_de_loi('Code du Travail 2008', 'extrait de 2004 sur le vol', EXTRAIT_2004, 0.99)
        self.assertTrue(extrait.document.indexe)
        self.rag().repondre(QUESTION, self.conversation)
        self.assertNotIn('extrait de 2004', self.envoye())

    def test_texte_non_indexe_jamais_envoye(self):
        self.texte_de_loi('Brouillon', 'brouillon sur le vol', 'brouillon.pdf', 0.99, indexe=False)
        self.rag().repondre(QUESTION, self.conversation)
        self.assertNotIn('brouillon sur le vol', self.envoye())

    def test_anciennes_reponses_en_cache_ecartees(self):
        self.assertTrue(self.rag()._get_cache_key(QUESTION).startswith('fasox_v7_'))
