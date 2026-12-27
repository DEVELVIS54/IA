# juridique/gestion_views.py
# Page d'administration FasoX IA : tableau de bord pour l'équipe (staff uniquement).
# Lecture : staff. Actions destructives ou sensibles : superutilisateur uniquement.
# Chaque action est enregistrée dans le journal d'administration (LogEntry).
import logging
from datetime import timedelta

from django.contrib import messages
from django.contrib.admin.models import ADDITION, CHANGE, DELETION, LogEntry
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.contenttypes.models import ContentType
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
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
from .services.embedding_service import EmbeddingService, raison_echec

logger = logging.getLogger(__name__)

NB_LIGNES = 30


def _journaliser(request, objet, action, message=''):
    """Trace l'action dans le journal d'administration Django (visible dans la page)."""
    LogEntry.objects.log_action(
        user_id=request.user.pk,
        content_type_id=ContentType.objects.get_for_model(objet).pk,
        object_id=objet.pk,
        object_repr=str(objet)[:200],
        action_flag=action,
        change_message=message,
    )


@staff_member_required
def tableau_de_bord(request):
    depuis = timezone.now() - timedelta(days=7)
    documents = (
        DocumentJuridique.objects
        .annotate(nb_chunks=Count('chunks'))
        .order_by('categorie', 'titre')
    )
    stats = {
        'utilisateurs': User.objects.count(),
        'utilisateurs_verifies': User.objects.filter(email_verifie=True).count(),
        'nouveaux_comptes_7j': User.objects.filter(date_joined__gte=depuis).count(),
        'connexions_7j': User.objects.filter(last_login__gte=depuis).count(),
        'conversations': Conversation.objects.count(),
        'questions_7j': Message.objects.filter(role='user', created_at__gte=depuis).count(),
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
        'utilisateurs': User.objects.order_by('-date_joined')[:NB_LIGNES],
        'conversations_recentes': (
            Conversation.objects.select_related('utilisateur')
            .annotate(nb_messages=Count('messages'))
            .order_by('-updated_at')[:NB_LIGNES]
        ),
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
        'journal': (
            LogEntry.objects.select_related('user', 'content_type')
            .order_by('-action_time')[:NB_LIGNES]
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
        logger.exception("Échec de l'indexation du document %s", document.pk)
        messages.error(request, f"Échec de l'indexation de « {document.titre} » : {raison_echec(exc)}")
    else:
        document.indexe = True
        document.save(update_fields=['indexe'])
        _journaliser(request, document, CHANGE, f'Indexé ({nb_chunks} passages).')
        messages.success(request, f"« {document.titre} » indexé ({nb_chunks} passages).")
    return redirect('gestion-ia')


@staff_member_required
@require_POST
def basculer_utilisateur(request, pk):
    if not request.user.is_superuser:
        messages.error(request, "Seul un superutilisateur peut activer ou désactiver un compte.")
        return redirect('gestion-ia')
    cible = get_object_or_404(User, pk=pk)
    if cible.pk == request.user.pk:
        messages.error(request, "Vous ne pouvez pas désactiver votre propre compte.")
        return redirect('gestion-ia')
    cible.is_active = not cible.is_active
    cible.save(update_fields=['is_active'])
    etat = 'activé' if cible.is_active else 'désactivé'
    _journaliser(request, cible, CHANGE, f'Compte {etat}.')
    messages.success(request, f"Compte {cible.email} {etat}.")
    return redirect('gestion-ia')


@staff_member_required
@require_POST
def supprimer_conversation(request, pk):
    if not request.user.is_superuser:
        messages.error(request, "Seul un superutilisateur peut supprimer une conversation.")
        return redirect('gestion-ia')
    conversation = get_object_or_404(Conversation, pk=pk)
    libelle = str(conversation)
    _journaliser(request, conversation, DELETION, 'Conversation supprimée.')
    conversation.delete()
    messages.success(request, f"Conversation supprimée : {libelle}.")
    return redirect('gestion-ia')


@staff_member_required
@require_POST
def supprimer_document(request, pk):
    if not request.user.is_superuser:
        messages.error(request, "Seul un superutilisateur peut supprimer un document.")
        return redirect('gestion-ia')
    document = get_object_or_404(DocumentJuridique, pk=pk)
    titre = document.titre
    _journaliser(request, document, DELETION, 'Document supprimé avec ses passages.')
    document.fichier.delete(save=False)
    document.delete()
    messages.success(request, f"Document supprimé : « {titre} ».")
    return redirect('gestion-ia')
