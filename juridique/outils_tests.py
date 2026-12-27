"""Outils communs aux tests : ni réseau, ni vrai modèle d'embedding, ni vraie IA."""
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings

from .models import ChunkDocument, DocumentJuridique
from .services import rag_service
from .services.rag_service import RAGService

User = get_user_model()
LOCMEM = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}


def reponse_ia(texte):
    """Imite une réponse complète de l'API (choices[0].message.content)."""
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=texte))])


def morceau(texte):
    """Imite un morceau du flux de l'API (choices[0].delta.content)."""
    return SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=texte))])


def vecteur(similarite=1.0, axe=1):
    """Vecteur dont la similarité avec la question (toujours l'axe 0) est celle demandée."""
    v = [0.0] * 768
    v[0] = similarite
    v[axe] = (1 - similarite ** 2) ** 0.5
    return v


@override_settings(CACHES=LOCMEM)
class IATestCase(TestCase):
    """Fausse IA (`self.create`) et question dont le vecteur est toujours l'axe 0."""

    def setUp(self):
        cache.clear()
        modele = mock.patch.object(rag_service, 'EmbeddingService').start()
        modele.return_value.generer_embedding.return_value = vecteur()
        self.create = mock.patch.object(rag_service, 'get_client').start().return_value.chat.completions.create
        self.create.return_value = reponse_ia('Réponse.')
        self.addCleanup(mock.patch.stopall)
        self.user = User.objects.create_user(username='a', email='a@example.com', password='x')

    def rag(self):
        return RAGService()

    def texte_de_loi(self, titre='Code', contenu='Texte', fichier='x.pdf', similarite=0.6, indexe=True):
        document, _ = DocumentJuridique.objects.get_or_create(
            fichier=fichier, defaults={'titre': titre, 'categorie': 'code_penal', 'indexe': indexe})
        return ChunkDocument.objects.create(
            document=document, contenu=contenu, embedding=vecteur(similarite))

    def envoye(self):
        """Tout ce qui est parti à l'IA au dernier appel."""
        return '\n'.join(m['content'] for m in self.create.call_args.kwargs['messages'])
