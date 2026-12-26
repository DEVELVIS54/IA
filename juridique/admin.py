import logging

from django.contrib import admin, messages
from .models import DocumentJuridique, ChunkDocument, Conversation, Message

logger = logging.getLogger(__name__)

@admin.register(DocumentJuridique)
class DocumentJuridiqueAdmin(admin.ModelAdmin):
    list_display = ['titre', 'categorie', 'indexe', 'created_at']
    list_filter = ['categorie', 'indexe']
    search_fields = ['titre']
    actions = ['indexer_documents']

    def indexer_documents(self, request, queryset):
        from .services.embedding_service import EmbeddingService, raison_echec
        indexes = 0
        for doc in queryset:
            try:
                EmbeddingService().indexer_document(doc)
                indexes += 1
            except Exception as exc:
                # Un document en échec n'empêche pas d'indexer les suivants.
                logger.exception("Échec de l'indexation du document %s", doc.pk)
                self.message_user(request, f"« {doc.titre} » non indexé : {raison_echec(exc)}",
                                  level=messages.ERROR)
        if indexes:
            self.message_user(request, f"{indexes} document(s) indexé(s).")
    indexer_documents.short_description = "Indexer les documents sélectionnés"

@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
    list_display = ['utilisateur', 'titre', 'created_at']
    search_fields = ['titre']

@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    list_display = ['conversation', 'role', 'created_at']
    list_filter = ['role']