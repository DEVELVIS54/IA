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
    # Code_du_Travail_2008.pdf n'est PAS le code de 2008 (déjà dans le corpus) mais 2 pages de la
    # loi de 2004, abrogée : ne pas le remettre. Voir services/statuts_textes.py.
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
                texte = service.extraire_texte_pdf(str(chemin))
                if not texte.strip():
                    self.stdout.write(self.style.WARNING(f"  PDF sans texte"))
                    continue
                chunks = service.decouper_en_chunks(texte)
                embeddings = service.generer_embeddings_batch(chunks)
                ChunkDocument.objects.filter(document=doc).delete()
                ChunkDocument.objects.bulk_create([
                    ChunkDocument(document=doc, contenu=chunks[i],
                                  embedding=embeddings[i], numero_page=i)
                    for i in range(len(chunks))
                ], batch_size=100)
                doc.indexe = True
                doc.save()
                total += len(chunks)
                self.stdout.write(self.style.SUCCESS(f"  {len(chunks)} passages indexés"))
            except Exception as e:
                self.stdout.write(self.style.ERROR(f"  Erreur : {e}"))

        self.stdout.write(self.style.SUCCESS(f"\nTotal nouveaux passages : {total}"))
