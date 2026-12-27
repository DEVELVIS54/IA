"""Indexe les PDF de documents_juridiques/ absents du corpus existant.

Appelé après charger_corpus dans build.sh. Utilise l'encodeur configuré
(ONNX sur Render, sentence-transformers en local).
"""
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q

from juridique.models import DocumentJuridique
from juridique.services.embedding_service import EmbeddingService
from juridique.services.statuts_textes import appliquer_statuts

NOUVEAUX = [
    ('documents_juridiques/Constitution_Burkina_Faso.pdf', 'Constitution du Burkina Faso', 'constitution'),
    # Code_du_Travail_2008.pdf n'est PAS le code de 2008 (déjà dans le corpus) mais 2 pages de la
    # loi de 2004, abrogée : ne pas le remettre. Voir services/statuts_textes.py.
]


class Command(BaseCommand):
    help = "Indexe les nouveaux documents juridiques absents de la base."

    def handle(self, *args, **opts):
        service = None
        total = 0
        echecs = []

        for chemin_rel, titre, categorie in NOUVEAUX:
            # Le fichier d'abord : le titre a pu recevoir un statut ou être corrigé à la main.
            existants = DocumentJuridique.objects.filter(Q(fichier=chemin_rel) | Q(titre=titre))
            # « Présent » = indexé ET avec des passages. Un essai raté ne compte pas : on réessaie.
            if existants.filter(indexe=True, chunks__isnull=False).exists():
                self.stdout.write(f"Déjà présent : {titre}")
                continue

            chemin = Path(settings.BASE_DIR) / chemin_rel
            if not chemin.exists():
                chemin = Path(settings.MEDIA_ROOT) / chemin_rel

            self.stdout.write(f"Indexation : {titre}")
            try:
                service = service or EmbeddingService()  # charge le modèle seulement si besoin
                doc = existants.first() or DocumentJuridique.objects.create(
                    titre=titre, categorie=categorie, fichier=chemin_rel, indexe=False)
                nombre = service.indexer_document(doc, chemin=str(chemin))
                total += nombre
                self.stdout.write(self.style.SUCCESS(f"  {nombre} passages indexés"))
            except Exception as e:
                echecs.append(f"{titre} : {e}")

        appliquer_statuts()  # un texte ajouté à l'instant reçoit aussi son statut
        self.stdout.write(f"Total nouveaux passages : {total}")
        if echecs:
            # Arrête le build : l'ancienne version reste en ligne et l'erreur se voit.
            raise CommandError('Indexation incomplète : ' + ' ; '.join(echecs))
