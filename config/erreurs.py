"""Traduit les erreurs de l'API en réponses que les applications comprennent."""
from django_ratelimit.exceptions import Ratelimited
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler

MSG_QUOTA = "Vous avez atteint la limite pour cette heure. Réessayez un peu plus tard."


def gerer_erreur(exc, context):
    # Pour Django, Ratelimited est une sorte de « permission refusée » (403) : l'utilisateur
    # croyait avoir perdu ses droits. Le bon code est 429, « trop de demandes ».
    if isinstance(exc, Ratelimited):
        message = getattr(exc, 'message', MSG_QUOTA)  # par jour, ou pour tout le site
        return Response({'erreur': message, 'detail': message},
                        status=status.HTTP_429_TOO_MANY_REQUESTS)
    return exception_handler(exc, context)
