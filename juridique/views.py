# juridique/views.py
import json
import logging
from datetime import timedelta
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status, generics
from rest_framework.permissions import IsAuthenticated
from django.http import StreamingHttpResponse
from django.utils import timezone
from authentification.deux_facteurs import session_verifiee

from . import quotas
from .models import Conversation, Message, FeedbackMessage, LogEchecRAG
from .services.client_ia import IAOccupee
from .services.rag_service import RAGService, ReponseVide

logger = logging.getLogger(__name__)

# Bornes de saisie : une question trop longue coûte cher (tokens) et n'apporte rien.
QUESTION_MAX = 2000
COMMENTAIRE_MAX = 1000
# Délai pendant lequel une question restée sans réponse est reprise au lieu d'être recopiée.
REPRISE_MAX = timedelta(hours=1)
PANNE_IA = "Le service est momentanément indisponible. Réessayez dans un instant."


def _corps(request):
    """Corps JSON de la demande ; vide si ce n'est pas un objet ({...}), par exemple une liste."""
    return request.data if isinstance(request.data, dict) else {}


def _nettoyer(texte):
    """Retire ce que PostgreSQL ne sait pas enregistrer : le caractère NUL et les moitiés
    d'emoji isolées (« \\ud83d »), que JSON laisse passer."""
    return texte.replace('\x00', '').encode('utf-8', 'ignore').decode().strip()


def _question_valide(question):
    """Retourne (question nettoyée, erreur) : la question doit être une chaîne bornée."""
    if not isinstance(question, str):
        return None, 'La question est obligatoire.'
    question = _nettoyer(question)
    if not question:
        return None, 'La question est obligatoire.'
    if len(question) > QUESTION_MAX:
        return None, f'La question ne doit pas dépasser {QUESTION_MAX} caractères.'
    return question, None


def _identifiant_valide(valeur):
    """Retourne (identifiant ou None, erreur). Accepte 12, "12" et l'absence de valeur."""
    if valeur is None or valeur == '':
        return None, None
    if isinstance(valeur, str) and valeur.isascii() and valeur.isdigit() and len(valeur) < 19:
        return int(valeur), None
    # bool est un entier en Python : sans ce test, true ouvrirait la conversation n° 1.
    if isinstance(valeur, int) and not isinstance(valeur, bool):
        return valeur, None
    return None, 'Conversation invalide.'


def _lire_demande(request):
    """Retourne (question, conversation_id, erreur), pour /ask/ et /ask/stream/."""
    corps = _corps(request)
    question, erreur = _question_valide(corps.get('question'))
    if erreur:
        return None, None, erreur
    conversation_id, erreur = _identifiant_valide(corps.get('conversation_id'))
    return question, conversation_id, erreur


def _message_panne(exc, origine):
    """Message pour l'utilisateur. L'erreur réelle est journalisée côté serveur : on ne
    révèle jamais les détails techniques (clés, SDK...) au client."""
    if isinstance(exc, IAOccupee):
        logger.warning('IA occupée (%s) : toutes les places sont prises', origine)
        return exc.message
    logger.error('Erreur IA (%s)', origine, exc_info=exc)
    return PANNE_IA


def _conversation_pour(utilisateur, question, conversation_id):
    """Conversation demandée, ou nouvelle conversation (DoesNotExist si elle n'est pas à lui).

    Sans identifiant, on reprend la dernière conversation si elle n'attend que la réponse à
    cette même question. L'application mobile renvoie en effet la question à /ask/ quand le
    flux échoue, sans avoir retenu la conversation : chaque panne en créait une de plus.
    """
    if conversation_id is not None:
        return Conversation.objects.get(id=conversation_id, utilisateur=utilisateur)
    derniere = (
        Conversation.objects
        .filter(utilisateur=utilisateur, created_at__gte=timezone.now() - REPRISE_MAX)
        .order_by('-created_at', '-id').first()
    )
    if derniere:
        messages = list(derniere.messages.values_list('role', 'contenu')[:2])
        if messages == [('user', question)]:
            return derniere
    return Conversation.objects.create(utilisateur=utilisateur, titre=question[:100])


class ConversationListView(generics.ListAPIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        conversations = Conversation.objects.filter(
            utilisateur=request.user
        ).order_by('-updated_at')
        data = [{
            'id': c.id,
            'titre': c.titre,
            'created_at': c.created_at,
            'updated_at': c.updated_at
        } for c in conversations]
        return Response(data)


class ConversationDeleteView(APIView):
    permission_classes = [IsAuthenticated]

    def delete(self, request, pk):
        try:
            conversation = Conversation.objects.get(id=pk, utilisateur=request.user)
            conversation.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)
        except Conversation.DoesNotExist:
            return Response({'erreur': 'Conversation introuvable.'}, status=status.HTTP_404_NOT_FOUND)


class MessageListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        try:
            conversation = Conversation.objects.get(id=pk, utilisateur=request.user)
            # select_related : l'avis arrive avec le message, au lieu d'une requête par message.
            messages = conversation.messages.select_related('feedback').order_by('created_at', 'id')
            data = [{
                'id': m.id,
                'role': m.role,
                'contenu': m.contenu,
                'created_at': m.created_at,
                'feedback': m.feedback.vote if hasattr(m, 'feedback') else None
            } for m in messages]
            return Response(data)
        except Conversation.DoesNotExist:
            return Response({'erreur': 'Conversation introuvable.'}, status=status.HTTP_404_NOT_FOUND)


class AskQuestionView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        question, conversation_id, erreur = _lire_demande(request)
        if erreur:
            return Response({'erreur': erreur}, status=status.HTTP_400_BAD_REQUEST)

        essai = quotas.compter(request, quotas.QUESTIONS)
        try:
            conversation = _conversation_pour(request.user, question, conversation_id)
        except Conversation.DoesNotExist:
            return Response({'erreur': 'Conversation introuvable.'}, status=status.HTTP_404_NOT_FOUND)

        try:
            rag = RAGService()
            reponse = rag.repondre(question, conversation)
            return Response({
                'reponse': reponse,
                'conversation_id': conversation.id,
                'titre_conversation': conversation.titre
            })
        except Exception as exc:
            if not isinstance(exc, ReponseVide):  # réponse vide : l'IA a travaillé, l'essai a coûté
                quotas.rendre(essai)
            return Response(
                # La question est gardée : l'identifiant permet de réessayer au même endroit.
                {'erreur': _message_panne(exc, 'ask'), 'conversation_id': conversation.id},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )


class AskStreamView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        question, conversation_id, erreur = _lire_demande(request)
        if erreur:
            return Response({'erreur': erreur}, status=status.HTTP_400_BAD_REQUEST)

        essai = quotas.compter(request, quotas.QUESTIONS)
        try:
            conversation = _conversation_pour(request.user, question, conversation_id)
        except Conversation.DoesNotExist:
            return Response({'erreur': 'Conversation introuvable.'}, status=status.HTTP_404_NOT_FOUND)

        def generer():
            rag = None
            try:
                yield f"data: {json.dumps({'ping': True})}\n\n"
                rag = RAGService()
                # yield from : transmet la fermeture si l'utilisateur quitte la page.
                yield from rag.repondre_stream(question, conversation)
            except Exception as exc:
                message = _message_panne(exc, 'stream')
                if not isinstance(exc, ReponseVide) and not (rag and rag.reponse_commencee):
                    quotas.rendre(essai)
                # « done » donne la conversation où la question est gardée, pour réessayer dedans.
                # Il part AVANT « erreur » : l'application mobile arrête de lire à « erreur »,
                # et le site web lit les deux dans n'importe quel ordre.
                yield f"data: {json.dumps({'done': True, 'conversation_id': conversation.id})}\n\n"
                yield f"data: {json.dumps({'erreur': message})}\n\n"

        response = StreamingHttpResponse(generer(), content_type='text/event-stream; charset=utf-8')
        response['Cache-Control'] = 'no-cache, no-store, must-revalidate'
        response['X-Accel-Buffering'] = 'no'
        # Pas d'en-tête "Connection" : WSGI interdit les en-têtes hop-by-hop (500).
        return response


class FeedbackView(APIView):
    """Endpoint pour 👍/👎 sur un message."""
    permission_classes = [IsAuthenticated]

    def post(self, request, message_id):
        vote = _corps(request).get('vote')
        commentaire = _corps(request).get('commentaire', '')

        if vote not in ['positif', 'negatif']:
            return Response({'erreur': 'Vote invalide.'}, status=status.HTTP_400_BAD_REQUEST)
        if not isinstance(commentaire, str) or len(commentaire) > COMMENTAIRE_MAX:
            return Response(
                {'erreur': f'Le commentaire doit être un texte de {COMMENTAIRE_MAX} caractères au maximum.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            message = Message.objects.get(
                id=message_id,
                role='assistant',
                conversation__utilisateur=request.user
            )
        except Message.DoesNotExist:
            return Response({'erreur': 'Message introuvable.'}, status=status.HTTP_404_NOT_FOUND)

        feedback, created = FeedbackMessage.objects.update_or_create(
            message=message,
            defaults={
                'utilisateur': request.user,
                'vote': vote,
                'commentaire': _nettoyer(commentaire)
            }
        )
        return Response({'status': 'ok', 'vote': vote})


class LogEchecRAGView(APIView):
    """Stats des questions sans bonne réponse — admin only."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        # Un jeton de l'appli ne prouve pas la double authentification : il faut aussi la
        # session de l'administration où le code du téléphone a été donné.
        if not (request.user.is_staff and session_verifiee(request)):
            return Response({'erreur': 'Accès refusé.'}, status=status.HTTP_403_FORBIDDEN)
        logs = LogEchecRAG.objects.order_by('-created_at')[:50]
        data = [{
            'question': l.question,
            'score_max': l.score_max,
            'created_at': l.created_at
        } for l in logs]
        return Response(data)