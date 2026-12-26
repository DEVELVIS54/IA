from io import StringIO
from unittest import mock

import numpy as np
from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.db import DatabaseError
from django.db.models.query import QuerySet
from django.test import TestCase, override_settings

from .management.commands.indexer_nouveaux import NOUVEAUX
from .models import ChunkDocument, DocumentJuridique
from .outils_tests import LOCMEM, vecteur
from .services import embedding_service
from .services.embedding_service import EmbeddingService


class FauxModele:
    """Même interface que le vrai modèle, sans calcul."""

    def encode(self, textes, **_):
        return np.array(vecteur() if isinstance(textes, str) else [vecteur()] * len(textes))


@override_settings(CACHES=LOCMEM)
class IndexationTestCase(TestCase):
    def setUp(self):
        cache.clear()
        self.modele = FauxModele()
        self.get_model = mock.patch.object(embedding_service, 'get_model', return_value=self.modele).start()
        self.lire = mock.patch.object(EmbeddingService, 'extraire_texte_pdf').start()
        self.lire.return_value = ' '.join(f'mot{i}' for i in range(450 * 150))  # 150 passages, 2 lots
        self.addCleanup(mock.patch.stopall)


def coupure_au_deuxieme_lot():
    """La base coupe pendant l'insertion du 2e lot de 100 passages."""
    d_origine = QuerySet._batched_insert

    def lot(self, objs, fields, batch_size, **options):
        d_origine(self, objs[:100], fields, batch_size, **options)
        raise DatabaseError('connexion coupée')
    return mock.patch.object(QuerySet, '_batched_insert', lot)


class IndexerDocumentTests(IndexationTestCase):
    def setUp(self):
        super().setUp()
        self.document = DocumentJuridique.objects.create(titre='CGI', categorie='ohada', fichier='x.pdf', indexe=True)
        ChunkDocument.objects.create(document=self.document, contenu='ancien', embedding=vecteur())

    def test_coupure_garde_les_anciens_passages(self):
        with coupure_au_deuxieme_lot(), self.assertRaises(DatabaseError):
            EmbeddingService().indexer_document(self.document)
        self.assertEqual([c.contenu for c in self.document.chunks.all()], ['ancien'])

    def test_remplacement_complet(self):
        self.assertEqual(EmbeddingService().indexer_document(self.document), 150)
        self.assertEqual(self.document.chunks.count(), 150)


class IndexerNouveauxTests(IndexationTestCase):
    def lancer(self):
        call_command('indexer_nouveaux', stdout=StringIO())

    def test_panne_visible_puis_reessai(self):
        with coupure_au_deuxieme_lot(), self.assertRaisesMessage(CommandError, 'Indexation incomplète'):
            self.lancer()
        self.assertEqual(ChunkDocument.objects.count(), 0)
        self.lancer()
        self.assertEqual(DocumentJuridique.objects.filter(indexe=True).count(), len(NOUVEAUX))
        self.assertEqual(ChunkDocument.objects.count(), 150)

    def test_statut_applique_des_la_premiere_indexation(self):
        self.lancer()
        self.assertTrue(DocumentJuridique.objects.filter(titre__contains='version de 2012, à vérifier').exists())

    def test_modele_non_charge_si_tout_est_present(self):
        self.lancer()
        DocumentJuridique.objects.update(titre='Constitution (titre corrigé à la main)')
        self.get_model.reset_mock()
        self.lancer()
        self.get_model.assert_not_called()
        self.assertEqual(DocumentJuridique.objects.count(), len(NOUVEAUX))


class CleDesVecteursTests(IndexationTestCase):
    def setUp(self):
        super().setUp()
        self.modele.encode = mock.Mock(side_effect=self.modele.encode)
        self.service = EmbeddingService()

    def test_meme_debut_fin_differente_deux_calculs(self):
        debut = 'Mon employeur ' * 20  # 280 caractères identiques
        self.service.generer_embedding(debut + 'me licencie')
        self.service.generer_embedding(debut + 'est décédé, qui hérite ?')
        self.assertEqual(self.modele.encode.call_count, 2)
        self.service.generer_embedding(debut + 'me licencie')  # déjà calculé
        self.assertEqual(self.modele.encode.call_count, 2)

    def test_changement_de_modele(self):
        for reglage in ('MODELE', 'MOTEUR'):
            self.service.generer_embedding('question')
            avant = self.modele.encode.call_count
            with mock.patch.object(embedding_service, reglage, 'autre'):
                self.service.generer_embedding('question')
            self.assertEqual(self.modele.encode.call_count, avant + 1)
