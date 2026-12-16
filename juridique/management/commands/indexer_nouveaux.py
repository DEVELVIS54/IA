"""Indexe les PDF de documents_juridiques/ absents du corpus existant.

Appelé après charger_corpus dans build.sh. Utilise l'encodeur configuré
(ONNX sur Render, sentence-transformers en local).
"""
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from juridique.models import DocumentJuridique, ChunkDocument
from juridique.services.embedding_service import EmbeddingService

NOUVEAUX = [
    ('documents_juridiques/Constitution_Burkina_Faso.pdf', 'Constitution du Burkina Faso', 'constitution'),
    ('documents_juridiques/Code_du_Travail_2008.pdf', 'Code du Travail 2008', 'code_travail'),
]


class Command(BaseCommand):
    help = "Indexe les nouveaux documents juridiques absents de la base."

    def handle(self, *args, **opts):
        service = EmbeddingService()
        total = 0

        for chemin_rel, titre, categorie in NOUVEAUX:
            if DocumentJuridique.objects.filter(titre=titre).exists():
                self.stdout.write(f"Déjà présent : {titre}")
                continue

            chemin = Path(settings.BASE_DIR) / chemin_rel
            if not chemin.exists():
                chemin = Path(settings.MEDIA_ROOT) / chemin_rel
            if not chemin.exists():
                self.stdout.write(self.style.WARNING(f"Introuvable : {chemin_rel}"))
                continue

            doc = DocumentJuridique.objects.create(
                titre=titre, categorie=categorie, fichier=chemin_rel, indexe=False
            )

            self.stdout.write(f"Indexation : {titre}")
            try:
                n = service.indexer_document(doc)
                total += n
                self.stdout.write(self.style.SUCCESS(f"  {n} passages indexés"))
            except Exception as e:
                self.stdout.write(self.style.ERROR(f"  Erreur : {e}"))

        self.stdout.write(self.style.SUCCESS(f"\nTotal nouveaux passages : {total}"))
