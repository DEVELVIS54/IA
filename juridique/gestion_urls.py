# juridique/gestion_urls.py
from django.urls import path

from . import gestion_views

urlpatterns = [
    path('', gestion_views.tableau_de_bord, name='gestion-ia'),
    path('documents/<int:pk>/indexer/', gestion_views.indexer_document, name='gestion-ia-indexer'),
]
