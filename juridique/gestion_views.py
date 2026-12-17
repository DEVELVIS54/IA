# juridique/gestion_views.py
# Page d'administration FasoX IA : tableau de bord pour l'équipe (staff uniquement).
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from authentification.models import User
from .models import (
    ChunkDocument,
    Conversation,
    DocumentJuridique,
    FeedbackMessage,
    LogEchecRAG,
    Message,
)
from .services.embedding_service import EmbeddingService

NB_LIGNES = 20


@staff_member_required
def tableau_de_bord(request):
    documents = (
        DocumentJuridique.objects
        .annotate(nb_chunks=Count('chunks'))
        .order_by('categorie', 'titre')
    )
    stats = {
        'utilisateurs': User.objects.count(),
        'utilisateurs_verifies': User.objects.filter(email_verifie=True).count(),
        'conversations': Conversation.objects.count(),
        'messages': Message.objects.count(),
        'feedbacks_positifs': FeedbackMessage.objects.filter(vote='positif').count(),
        'feedbacks_negatifs': FeedbackMessage.objects.filter(vote='negatif').count(),
        'echecs': LogEchecRAG.objects.count(),
        'documents': documents.count(),
        'documents_indexes': DocumentJuridique.objects.filter(indexe=True).count(),
        'chunks': ChunkDocument.objects.count(),
    }
    context = {
        'stats': stats,
        'documents': documents,
        'echecs': (
            LogEchecRAG.objects.select_related('utilisateur')
            .order_by('-created_at')[:NB_LIGNES]
        ),
        'feedbacks_negatifs': (
            FeedbackMessage.objects.filter(vote='negatif')
            .select_related('message', 'utilisateur')
            .order_by('-created_at')[:NB_LIGNES]
        ),
    }
    return render(request, 'juridique/gestion/tableau_de_bord.html', context)


@staff_member_required
@require_POST
def indexer_document(request, pk):
    document = get_object_or_404(DocumentJuridique, pk=pk)
    try:
        nb_chunks = EmbeddingService().indexer_document(document)
    except Exception as exc:  # erreur d'extraction, de modèle ou de base
        messages.error(request, f"Échec de l'indexation de « {document.titre} » : {exc}")
    else:
        document.indexe = True
        document.save(update_fields=['indexe'])
        messages.success(request, f"« {document.titre} » indexé ({nb_chunks} passages).")
    return redirect('gestion-ia')
