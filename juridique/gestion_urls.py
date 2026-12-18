# juridique/gestion_urls.py
from django.urls import path

from . import gestion_views

urlpatterns = [
    path('', gestion_views.tableau_de_bord, name='gestion-ia'),
    path('documents/<int:pk>/indexer/', gestion_views.indexer_document, name='gestion-ia-indexer'),
    path('documents/<int:pk>/supprimer/', gestion_views.supprimer_document, name='gestion-ia-supprimer-document'),
    path('conversations/<int:pk>/supprimer/', gestion_views.supprimer_conversation, name='gestion-ia-supprimer-conversation'),
    path('utilisateurs/<int:pk>/basculer/', gestion_views.basculer_utilisateur, name='gestion-ia-basculer-utilisateur'),
]
