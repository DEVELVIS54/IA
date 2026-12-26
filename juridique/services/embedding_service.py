# juridique/services/embedding_service.py
import os
import threading
import hashlib
from django.core.cache import cache
from django.db import transaction
from pypdf import PdfReader
from juridique.models import ChunkDocument, DocumentJuridique

# ── Singleton thread-safe ──────────────────────────────────────────────────
_model = None
_model_lock = threading.Lock()

MODELE = 'paraphrase-multilingual-mpnet-base-v2'
MOTEUR = os.environ.get('EMBEDDING_BACKEND') or 'torch'

def get_model():
    global _model
    if _model is None:
        with _model_lock:
            if _model is None:
                print("Chargement du modele d'embedding...")
                if MOTEUR == 'onnx':
                    # Hébergement gratuit (512 Mo) : même modèle en ONNX allégé
                    from .onnx_encoder import OnnxSentenceEncoder
                    _model = OnnxSentenceEncoder(
                        os.environ.get('EMBEDDING_MODEL_DIR', 'modele_onnx'))
                else:
                    from sentence_transformers import SentenceTransformer
                    _model = SentenceTransformer(
                        MODELE,
                        device='cpu'
                    )
                # Warm-up
                _model.encode("test", normalize_embeddings=True)
                print("Modele charge !")
    return _model


class IndexationImpossible(Exception):
    """Le document ne peut pas être indexé. Message écrit pour l'administrateur."""


def raison_echec(exc: Exception) -> str:
    """Raison affichable d'un échec d'indexation, sans chemin du serveur ni détail technique."""
    if isinstance(exc, IndexationImpossible):
        return str(exc)
    if isinstance(exc, FileNotFoundError):
        return "le fichier PDF n'est plus sur le serveur. Ajoutez-le de nouveau."
    return "erreur technique, voir les journaux du serveur."


class EmbeddingService:

    def __init__(self):
        self.model = get_model()

    # ── Extraction PDF optimisée ───────────────────────────────────────

    def extraire_texte_pdf(self, chemin_fichier: str) -> str:
        reader = PdfReader(chemin_fichier)
        pages = []
        for page in reader.pages:
            texte = page.extract_text()
            if texte and texte.strip():
                pages.append(texte.strip())
        return "\n".join(pages)

    # ── Découpage intelligent ──────────────────────────────────────────

    def decouper_en_chunks(self, texte: str, taille: int = 500, chevauchement: int = 50) -> list:
        mots = texte.split()
        chunks = []
        i = 0
        while i < len(mots):
            chunk = ' '.join(mots[i:i + taille])
            # Ignore les chunks trop courts (table des matières, etc.)
            if len(chunk.strip()) > 100:
                chunks.append(chunk)
            i += taille - chevauchement
        return chunks

    # ── Embedding unique avec cache Redis ─────────────────────────────

    def generer_embedding(self, texte: str) -> list:
        # Tout ce qui change le vecteur est dans la clé : le texte ENTIER (deux questions ou
        # deux PDF peuvent commencer pareil) et le modèle (l'ONNX diffère un peu de l'original).
        empreinte = hashlib.md5(f"{MODELE}|{MOTEUR}|{texte}".encode()).hexdigest()
        cache_key = f"emb_{empreinte}"
        cached = cache.get(cache_key)
        if cached:
            return cached

        vecteur = self.model.encode(
            texte,
            normalize_embeddings=True,
            show_progress_bar=False
        ).tolist()

        cache.set(cache_key, vecteur, timeout=86400)
        return vecteur

    # ── Embedding batch ultra-optimisé ────────────────────────────────

    def generer_embeddings_batch(self, textes: list, batch_size: int = 64) -> list:
        """Encode tous les chunks en une seule passe GPU/CPU optimisée."""
        import numpy as np

        tous_embeddings = []
        total = len(textes)

        for i in range(0, total, batch_size):
            batch = textes[i:i + batch_size]
            embeddings = self.model.encode(
                batch,
                normalize_embeddings=True,
                show_progress_bar=False,
                batch_size=batch_size,
                convert_to_numpy=True
            )
            tous_embeddings.extend(embeddings.tolist())
            print(f"  {min(i + batch_size, total)}/{total} embeddings générés")

        return tous_embeddings

    # ── Indexation complète optimisée ─────────────────────────────────

    def indexer_document(self, document_juridique, chemin: str = None) -> int:
        """Remplace les passages d'un document. Tout ou rien : en cas d'erreur, les anciens
        passages restent et le document garde son état."""
        print(f"\nIndexation : {document_juridique.titre}")

        # Extraction
        texte = self.extraire_texte_pdf(chemin or document_juridique.fichier.path)
        if not texte.strip():
            raise IndexationImpossible("PDF sans texte (PDF scanné ?)")
        print(f"  Texte : {len(texte)} caractères")

        # Découpage
        chunks = self.decouper_en_chunks(texte)
        if not chunks:
            raise IndexationImpossible("aucun passage extrait du document")
        print(f"  Chunks : {len(chunks)}")

        # Embeddings en batch (beaucoup plus rapide qu'un par un)
        print(f"  Génération des embeddings en batch...")
        embeddings = self.generer_embeddings_batch([c for c in chunks])

        # Tout le calcul (long) est fini : on ne touche à la base que maintenant.
        chunks_a_creer = [
            ChunkDocument(
                document=document_juridique,
                contenu=chunks[i],
                embedding=embeddings[i],
                numero_page=i
            )
            for i in range(len(chunks))
        ]
        with transaction.atomic():
            ChunkDocument.objects.filter(document=document_juridique).delete()
            # par lots de 100 pour éviter les timeouts PostgreSQL
            ChunkDocument.objects.bulk_create(chunks_a_creer, batch_size=100)
            DocumentJuridique.objects.filter(pk=document_juridique.pk).update(indexe=True)
        document_juridique.indexe = True

        print(f"  ✅ {len(chunks_a_creer)} chunks indexés")
        return len(chunks_a_creer)