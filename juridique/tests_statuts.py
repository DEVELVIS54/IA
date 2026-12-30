import gzip
import json
import tempfile
from io import StringIO
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core.management import call_command
from django.db import DatabaseError
from django.test import SimpleTestCase, TestCase

from .management.commands import charger_corpus, construire_corpus
from .models import ChunkDocument, Conversation, DocumentJuridique
from .outils_tests import IATestCase, morceau, reponse_ia, vecteur
from .services.rag_service import SYSTEM_PROMPT
from .services.statuts_textes import FICHIERS_RETIRES, STATUTS, appliquer_statuts, titre_origine
from .services.texte import normaliser

PENAL_1996 = 'documents_juridiques/Code_Penal.pdf'
PENAL = 'corpus/textes/penal-2018.txt'
CONSTITUTION = 'corpus/textes/constitution-2024.txt'
EXTRAIT_2004 = 'documents_juridiques/Code_du_Travail_2008.pdf'
QUESTION = 'Quelle est la peine prévue pour un vol simple ?'


class ChargerCorpusTests(TestCase):
    """Le site en ligne a déjà des textes : la commande ajoute les nouveaux et retire les remplacés."""

    def setUp(self):
        self.ancien = DocumentJuridique.objects.create(
            titre='Code Pénal du Burkina Faso', categorie='code_penal', fichier=PENAL_1996, indexe=True)
        ChunkDocument.objects.create(document=self.ancien, contenu='Article 450', embedding=vecteur())
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        self.chemin = Path(dossier.name) / 'corpus.json.gz'
        with gzip.open(self.chemin, 'wt', encoding='utf-8') as f:
            json.dump({
                'documents': [{'id': 7, 'titre': 'Code pénal', 'categorie': 'code_penal', 'fichier': PENAL}],
                'chunks': [
                    {'document_id': 7, 'contenu': 'Article 611-2', 'numero_page': 0,
                     'embedding': construire_corpus.compacter(vecteur(0.6))},
                    {'document_id': 7, 'contenu': 'ancien format', 'numero_page': 1, 'embedding': vecteur()}],
            }, f)

    def charger(self):
        call_command('charger_corpus', stdout=StringIO(), fichier=str(self.chemin))
        return list(DocumentJuridique.objects.order_by('id').values_list('titre', 'indexe'))

    def test_nouveau_texte_ajoute_et_ancien_retire_sans_rien_supprimer(self):
        (ancien, ancien_indexe), (nouveau, nouveau_indexe) = self.charger()
        self.assertEqual(ancien, 'Code Pénal du Burkina Faso (version de 1996, abrogé par la loi 025-2018/AN)')
        self.assertFalse(ancien_indexe)
        self.assertIn('20 octobre 2026', nouveau)
        self.assertTrue(nouveau_indexe)
        self.assertEqual(self.ancien.chunks.count(), 1)

    def test_relance_sans_effet(self):
        premiere = self.charger()
        self.assertEqual(self.charger(), premiere)
        self.assertEqual(ChunkDocument.objects.count(), 3)

    def test_vecteur_compact_relu_a_l_identique(self):
        self.charger()
        lu = ChunkDocument.objects.get(contenu='Article 611-2').embedding
        self.assertAlmostEqual(float(lu[0]), 0.6, places=3)
        self.assertAlmostEqual(float(lu[1]), 0.8, places=3)

    def test_panne_ne_laisse_pas_le_site_sans_code_penal(self):
        with mock.patch.object(charger_corpus, 'appliquer_statuts', side_effect=DatabaseError), \
                self.assertRaises(DatabaseError):
            self.charger()
        self.ancien.refresh_from_db()
        self.assertTrue(self.ancien.indexe)
        self.assertFalse(DocumentJuridique.objects.filter(fichier=PENAL).exists())

    def test_titre_origine_retrouvable(self):
        self.charger()
        self.ancien.refresh_from_db()
        self.assertEqual(titre_origine(self.ancien), 'Code Pénal du Burkina Faso')


class TextesDeLoiTests(SimpleTestCase):
    """Les fichiers livrés : corpus/textes/*.txt et corpus/corpus.json.gz."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        with gzip.open(settings.BASE_DIR / 'corpus' / 'corpus.json.gz', 'rt', encoding='utf-8') as f:
            cls.corpus = json.load(f)
        cls.articles = {
            fichier: {n: t for n, _, t in construire_corpus.lire_articles(
                (settings.BASE_DIR / fichier).read_text(encoding='utf-8'))}
            for fichier, _, _ in construire_corpus.TEXTES}

    def article(self, nom, numero):
        return self.articles[f'corpus/textes/{nom}.txt'][numero]

    def test_corpus_a_jour_avec_les_textes(self):
        """Échoue si quelqu'un modifie un texte sans relancer `construire_corpus`."""
        ids = {d['fichier']: d['id'] for d in self.corpus['documents']}
        for fichier, _, _ in construire_corpus.TEXTES:
            attendu = [c for c, _ in construire_corpus.passages(
                (settings.BASE_DIR / fichier).read_text(encoding='utf-8'))]
            livre = [c['contenu'] for c in self.corpus['chunks'] if c['document_id'] == ids[fichier]]
            self.assertEqual(livre, attendu, fichier)

    def test_aucun_texte_livre_n_est_retire(self):
        self.assertFalse({d['fichier'] for d in self.corpus['documents']} & set(FICHIERS_RETIRES))

    def test_articles_cles(self):
        self.assertIn('un an à cinq ans', self.article('penal-2018', '611-2'))
        self.assertIn('fausse information', self.article('penal-2018', '312-13'))  # loi de 2019
        self.assertIn('manque dans le PDF officiel', self.article('penal-2018', '524-6'))
        self.assertIn('040-2019/AN', self.article('procedure-penale-2025', '700-3'))
        self.assertIn('028-2008/AN', self.article('travail-2026', '440'))
        self.assertIn('AN VII-0013', self.article('famille-2025', '322-3'))

    def test_aucun_passage_trop_long_ni_vide(self):
        for c in self.corpus['chunks']:
            if c['document_id'] != 1:  # 1 : Code civil, gardé tel quel
                self.assertLess(len(c['contenu'].split()), 320)
                self.assertGreater(len(c['contenu']), 15)


class StatutDansLesReponsesTests(IATestCase):
    def setUp(self):
        super().setUp()
        self.texte_de_loi('Code Pénal du Burkina Faso', 'Article 611-2 : vol', PENAL)
        appliquer_statuts()
        self.conversation = Conversation.objects.create(utilisateur=self.user)

    def test_statut_envoye_a_l_ia(self):
        self.rag().repondre(QUESTION, self.conversation)
        self.assertIn('nouveau Code pénal a été voté le 20 octobre 2026', self.envoye())

    def test_consignes_obligent_a_prevenir(self):
        from documents.views import SYSTEME_ANALYSE
        for consignes in (SYSTEM_PROMPT, SYSTEME_ANALYSE):
            self.assertIn('abrogé par', consignes)
            self.assertIn("préviens l'utilisateur", consignes.lower())

    def test_utilisateur_prevenu_meme_si_l_ia_oublie(self):
        self.create.return_value = reponse_ia("L'article 611-2 du Code pénal prévoit 1 à 5 ans.")
        self.assertIn('20 octobre 2026', self.rag().repondre(QUESTION, self.conversation))

        self.create.return_value = [morceau("L'article 611-2 du Code"), morceau(' pénal prévoit 1 à 5 ans.')]
        flux = ''.join(self.rag().repondre_stream(QUESTION, self.conversation))
        self.assertIn('20 octobre 2026', flux)
        self.assertIn('20 octobre 2026', self.conversation.messages.last().contenu)

    def test_utilisateur_prevenu_meme_si_la_reponse_est_coupee(self):
        def coupe():
            yield morceau("L'article 611-2 du Code pénal prévoit")
            raise RuntimeError('coupure')

        # L'IA tombe en panne au milieu : l'avertissement est affiché et enregistré.
        self.create.return_value = coupe()
        recus = []
        with self.assertRaises(RuntimeError):
            for evenement in self.rag().repondre_stream(QUESTION, self.conversation):
                recus.append(evenement)
        self.assertIn('20 octobre 2026', recus[-1])
        self.assertEqual(self.conversation.messages.last().contenu.count('20 octobre 2026'), 1)

        # L'utilisateur ferme l'onglet : l'avertissement est dans la réponse gardée.
        self.create.return_value = coupe()
        flux = self.rag().repondre_stream(QUESTION, self.conversation)
        next(flux)
        flux.close()
        self.assertEqual(self.conversation.messages.last().contenu.count('20 octobre 2026'), 1)

    def test_pas_de_doublon_si_l_ia_a_prevenu(self):
        texte = "Attention, un nouveau Code pénal a été voté le 20 octobre 2026. Article 611-2 du Code pénal…"
        self.create.return_value = reponse_ia(texte)
        self.assertEqual(self.rag().repondre(QUESTION, self.conversation), texte)

    def test_prevenu_pour_la_constitution(self):
        self.texte_de_loi('Constitution du Burkina Faso', 'Article 35 : langue officielle', CONSTITUTION, 0.9)
        appliquer_statuts()
        self.create.return_value = reponse_ia("Selon l'article 35 de la Constitution, ce sont les langues nationales.")
        reponse = self.rag().repondre('Quelle est la langue officielle du Burkina Faso ?', self.conversation)
        self.assertIn('révisée par la loi 004-2026/ALT', self.envoye())
        self.assertIn('Elle a été révisée le 20 janvier 2026', reponse)

    def test_chaque_avertissement_reconnait_quand_l_ia_a_prevenu(self):
        """`deja_dit` doit se trouver dans l'avertissement : sinon l'utilisateur le lirait deux fois."""
        for fichier, statut in STATUTS.items():
            for mot in statut.deja_dit:
                self.assertIn(normaliser(mot), normaliser(statut.avertissement), fichier)

    def test_pas_d_avertissement_hors_sujet(self):
        # Le texte pénal a été envoyé, mais la réponse parle d'un autre code.
        self.create.return_value = reponse_ia("L'article 71 du Code du travail prévoit un préavis.")
        self.assertNotIn('octobre 2026', self.rag().repondre(QUESTION, self.conversation))

    def test_texte_retire_jamais_envoye_meme_reindexe(self):
        extrait = self.texte_de_loi('Code du Travail 2008', 'extrait de 2004 sur le vol', EXTRAIT_2004, 0.99)
        self.assertTrue(extrait.document.indexe)
        self.rag().repondre(QUESTION, self.conversation)
        self.assertNotIn('extrait de 2004', self.envoye())

    def test_texte_non_indexe_jamais_envoye(self):
        self.texte_de_loi('Brouillon', 'brouillon sur le vol', 'brouillon.pdf', 0.99, indexe=False)
        self.rag().repondre(QUESTION, self.conversation)
        self.assertNotIn('brouillon sur le vol', self.envoye())

    def test_un_mot_rare_compte_plus_que_des_mots_courants(self):
        for i in range(12):
            self.texte_de_loi(f'Travail {i}', f"Article {i} : l'employeur paie le salaire",
                              f'travail{i}.pdf', 0.1)
        self.texte_de_loi('Procédure', 'Article 624 : le casier est tenu au greffe, avec les autres registres '
                          'prévus par le présent code', 'procedure.pdf', 0.1)
        premier = self.rag()._chercher_par_mots("Mon employeur veut voir mon casier")[0]
        self.assertIn('casier', premier.contenu)

    def test_anciennes_reponses_en_cache_ecartees(self):
        self.assertTrue(self.rag()._get_cache_key(QUESTION).startswith('fasox_v8_'))
