"""Charge le corpus juridique déjà indexé (corpus/corpus.json.gz) dans une base vide.

Le fichier contient les 6 codes et leurs 941 passages avec leurs vecteurs
(calculés par paraphrase-multilingual-mpnet-base-v2). Aucun calcul d'embedding
n'est donc fait à l'hébergement. Sans effet si des passages existent déjà.
Régénérer le fichier : voir DEPLOIEMENT.md.
"""
import gzip
import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from juridique.models import ChunkDocument, DocumentJuridique


class Command(BaseCommand):
    help = "Charge corpus/corpus.json.gz si la base ne contient encore aucun passage."

    def add_arguments(self, parser):
        parser.add_argument('--fichier', default=str(Path(settings.BASE_DIR) / 'corpus' / 'corpus.json.gz'))

    def handle(self, *args, **opts):
        if ChunkDocument.objects.exists():
            self.stdout.write(f"Corpus déjà présent ({ChunkDocument.objects.count()} passages) : rien à faire.")
            return
        with gzip.open(opts['fichier'], 'rt', encoding='utf-8') as f:
            data = json.load(f)
        with transaction.atomic():
            correspondance = {}
            for d in data['documents']:
                doc = DocumentJuridique.objects.create(
                    titre=d['titre'], categorie=d['categorie'], fichier=d['fichier'], indexe=True)
                correspondance[d['id']] = doc
            ChunkDocument.objects.bulk_create(
                [ChunkDocument(document=correspondance[c['document_id']], contenu=c['contenu'],
                               numero_page=c['numero_page'], embedding=c['embedding'])
                 for c in data['chunks']],
                batch_size=100)
        self.stdout.write(self.style.SUCCESS(
            f"Corpus chargé : {len(data['documents'])} documents, {len(data['chunks'])} passages."))
