"""Charge les textes de loi déjà indexés (corpus/corpus.json.gz) qui manquent en base.

Les vecteurs sont calculés à l'avance par `construire_corpus` : aucun calcul d'IA à l'hébergement.
Lancé à chaque mise en ligne : un texte déjà présent n'est pas touché, un nouveau est ajouté, et les
textes remplacés sont retirés de la recherche (services/statuts_textes.py) sans être supprimés.
"""
import base64
import gzip
import json
from pathlib import Path

import numpy as np
from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from juridique.models import ChunkDocument, DocumentJuridique
from juridique.services.statuts_textes import appliquer_statuts


def lire_vecteur(valeur):
    if isinstance(valeur, str):
        return np.frombuffer(base64.b64decode(valeur), dtype='<f2').astype('float32')
    return valeur


class Command(BaseCommand):
    help = "Ajoute les textes de corpus/corpus.json.gz absents de la base et retire les textes remplacés."

    def add_arguments(self, parser):
        parser.add_argument('--fichier', default=str(Path(settings.BASE_DIR) / 'corpus' / 'corpus.json.gz'))

    def handle(self, *args, **opts):
        with gzip.open(opts['fichier'], 'rt', encoding='utf-8') as f:
            data = json.load(f)
        # Tout ou rien : l'ancienne version du site répond encore pendant ce temps. Elle ne doit
        # jamais voir les anciens textes retirés sans les nouveaux.
        with transaction.atomic():
            for d in data['documents']:
                self._ajouter(d, [c for c in data['chunks'] if c['document_id'] == d['id']])
            for titre in appliquer_statuts():
                self.stdout.write(f"Statut mis à jour : {titre}")

    def _ajouter(self, d, chunks):
        existants = DocumentJuridique.objects.filter(fichier=d['fichier'])
        if existants.filter(chunks__isnull=False).exists():
            self.stdout.write(f"Déjà présent : {d['titre']}")
            return
        document = existants.first() or DocumentJuridique(fichier=d['fichier'])
        document.titre, document.categorie, document.indexe = d['titre'], d['categorie'], True
        document.save()
        ChunkDocument.objects.bulk_create(
            [ChunkDocument(document=document, contenu=c['contenu'], numero_page=c['numero_page'],
                           embedding=lire_vecteur(c['embedding'])) for c in chunks],
            batch_size=100)
        self.stdout.write(self.style.SUCCESS(f"Chargé : {d['titre']} ({len(chunks)} passages)"))
