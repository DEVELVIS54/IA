from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.shortcuts import render
from django.utils.encoding import force_str
from django.utils.http import urlsafe_base64_decode
from django.views.decorators.csrf import csrf_protect
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from .antibruteforce import compter, debloquer, empreinte, marquer_adresse_connue
from config.limites import LimiteAnonyme, LimiteSite

from . import code_connexion
from .emails import envoyer_reinitialisation, envoyer_verification
from .serializers import (ChangePasswordSerializer, CustomTokenObtainPairSerializer, EmailSerializer,
                          InscriptionSerializer, RenouvellementSerializer, UserSerializer,
                          chercher_par_email, jetons_pour)
from .tokens import reset_token, verification_token

from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

User = get_user_model()


def _revoquer_sessions(user):
    """Invalide tous les jetons de rafraîchissement de l'utilisateur (après changement de mot de passe).

    Sans cela, une session volée restait valable 30 jours malgré le changement de mot de passe.
    """
    for jeton in OutstandingToken.objects.filter(user=user):
        BlacklistedToken.objects.get_or_create(token=jeton)


# Réponse identique que l'adresse existe ou non : on ne révèle pas quels emails ont un compte.
MSG_ENVOI_GENERIQUE = "Si un compte existe avec cette adresse, un email vient d'être envoyé."


EMAILS_PAR_HEURE = 3  # par destinataire


def _envoi_autorise(user):
    """Au plus EMAILS_PAR_HEURE emails par heure vers une même personne, quelle que soit l'IP du demandeur.

    Appelé seulement quand un email va vraiment partir. Si un tiers épuise ces envois, la victime
    n'est pas privée de son compte : elle a reçu des liens valables.
    """
    return compter(f'emails_dest:{empreinte(user.email)}', 3600) <= EMAILS_PAR_HEURE


# Limites par adresse IP (valeurs dans settings.DEFAULT_THROTTLE_RATES). Chaque classe a son
# « scope », donc son propre compteur : sans lui, elles partageaient celui des visiteurs anonymes.
class InscriptionRateThrottle(LimiteAnonyme):
    scope = 'inscription'


class EssaisInscriptionThrottle(LimiteAnonyme):
    """Toutes les demandes d'inscription, même refusées : freine un robot qui chercherait quels
    emails ont déjà un compte."""
    scope = 'essais_inscription'


class EmailRateThrottle(LimiteAnonyme):
    scope = 'email'


class EmailsJourThrottle(LimiteAnonyme):
    """Plafond commun à toutes les pages qui envoient un email."""
    scope = 'emails_jour'


class RenouvellementRateThrottle(LimiteAnonyme):
    scope = 'renouvellement'


class InscriptionsSiteThrottle(LimiteSite):
    scope = 'inscriptions_site'


class EmailsVerificationSiteThrottle(LimiteSite):
    scope = 'emails_verification_site'


class EmailsReinitialisationSiteThrottle(LimiteSite):
    scope = 'emails_reinitialisation_site'


def _plafond_site_atteint(limite, request, view):
    """Compte un email pour tout le site ; vrai si le plafond du jour est dépassé.

    Le visiteur reçoit quand même la réponse habituelle : lui dire « plus d'emails aujourd'hui »
    apprendrait à un robot que son attaque a réussi.
    """
    return not limite.allow_request(request, view)


class LoginRateThrottle(LimiteAnonyme):
    """Par adresse IP ET par compte : deux voisins de réseau mobile ne se gênent pas."""
    scope = 'login'

    def get_ident(self, request):
        email = request.data.get('email') if isinstance(request.data, dict) else ''
        return empreinte(super().get_ident(request), email)


class LoginIPRateThrottle(LimiteAnonyme):
    """Par adresse IP seule : arrête un robot qui essaie beaucoup de comptes."""
    scope = 'login_ip'


class InscriptionView(APIView):
    """Crée le compte (email non vérifié) et envoie le lien d'activation. Pas de jeton : il faut d'abord confirmer l'email."""
    permission_classes = [AllowAny]
    # Sans cette ligne, un visiteur connecté échappait à la limite (elle ne vise que les anonymes).
    authentication_classes = []
    throttle_classes = [EssaisInscriptionThrottle]

    def post(self, request):
        serializer = InscriptionSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        # Comptées ici, et non à l'entrée : un mot de passe refusé ne prend la place de personne.
        for limite in (InscriptionRateThrottle(), EmailsJourThrottle(), InscriptionsSiteThrottle()):
            if not limite.allow_request(request, self):
                self.throttled(request, limite.wait())
        user = serializer.save()
        envoi_ok = True
        if serializer.compte_existant:
            # Adresse déjà inscrite : même réponse que pour un nouveau compte. Le propriétaire
            # reçoit, selon le cas, un nouveau lien d'activation ou un lien pour choisir un
            # nouveau mot de passe (c'est souvent quelqu'un qui a oublié qu'il avait un compte).
            if user.is_active and _envoi_autorise(user):
                if user.email_verifie:
                    if not _plafond_site_atteint(EmailsReinitialisationSiteThrottle(), request, self):
                        envoyer_reinitialisation(request, user)
                elif not _plafond_site_atteint(EmailsVerificationSiteThrottle(), request, self):
                    envoyer_verification(request, user)
        elif not _plafond_site_atteint(EmailsVerificationSiteThrottle(), request, self):
            envoi_ok = envoyer_verification(request, user)
        return Response({
            'message': "Compte créé. Ouvrez l'email que nous venons d'envoyer pour l'activer.",
            # L'adresse telle qu'elle a été écrite, en minuscules : jamais celle du compte trouvé.
            'email': serializer.validated_data['email'],
            'email_envoye': envoi_ok,
            'verification_requise': True,
        }, status=status.HTTP_201_CREATED)


class RenvoyerVerificationView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [EmailRateThrottle, EmailsJourThrottle]

    def post(self, request):
        demande = EmailSerializer(data=request.data)
        demande.is_valid(raise_exception=True)
        email = demande.validated_data.get('email')
        user = chercher_par_email(email, is_active=True, email_verifie=False)
        if (user and _envoi_autorise(user)
                and not _plafond_site_atteint(EmailsVerificationSiteThrottle(), request, self)):
            envoyer_verification(request, user)
        return Response({'message': MSG_ENVOI_GENERIQUE})


class MotDePasseOublieView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [EmailRateThrottle, EmailsJourThrottle]

    def post(self, request):
        demande = EmailSerializer(data=request.data)
        demande.is_valid(raise_exception=True)
        email = demande.validated_data.get('email')
        user = chercher_par_email(email, is_active=True)
        if (user and _envoi_autorise(user)
                and not _plafond_site_atteint(EmailsReinitialisationSiteThrottle(), request, self)):
            envoyer_reinitialisation(request, user)
        return Response({'message': MSG_ENVOI_GENERIQUE})


def _utilisateur(uidb64):
    try:
        return User.objects.get(pk=force_str(urlsafe_base64_decode(uidb64 or '')))
    except (TypeError, ValueError, OverflowError, User.DoesNotExist):
        return None


def _page(request, titre, message, succes=False, formulaire=False, erreurs=None, code=200):
    return render(request, 'authentification/page.html', {
        'titre': titre, 'message': message, 'succes': succes, 'formulaire': formulaire,
        'erreurs': erreurs or [], 'app_url': settings.FRONTEND_URL,
    }, status=code)


def verifier_email(request):
    """Page ouverte depuis le lien de l'email : active le compte."""
    user = _utilisateur(request.GET.get('uid'))
    token = request.GET.get('token', '')
    if user and user.email_verifie:
        return _page(request, 'Email déjà confirmé', 'Votre compte est actif. Vous pouvez vous connecter.', succes=True)
    if not user or not verification_token.check_token(user, token):
        return _page(request, 'Lien invalide ou expiré',
                     "Ce lien ne fonctionne plus. Dans l'application, essayez de vous connecter puis choisissez « Renvoyer l'email ».",
                     code=400)
    user.email_verifie = True
    user.save(update_fields=['email_verifie'])
    # Celui qui a reçu le lien est le propriétaire : son adresse devient connue, il pourra se
    # connecter même si le site est en mode défense (voir antibruteforce.py).
    marquer_adresse_connue(user.email, request.META.get('REMOTE_ADDR', ''))
    return _page(request, 'Email confirmé', 'Votre compte est activé. Vous pouvez maintenant vous connecter à FasoX IA.', succes=True)


@csrf_protect
def reinitialiser_mot_de_passe(request):
    """Formulaire ouvert depuis le lien de l'email : choisit un nouveau mot de passe."""
    user = _utilisateur(request.GET.get('uid'))
    token = request.GET.get('token', '')
    if not user or not user.is_active or not reset_token.check_token(user, token):
        return _page(request, 'Lien invalide ou expiré',
                     "Ce lien a expiré (1 heure) ou a déjà servi. Refaites une demande depuis « Mot de passe oublié ».",
                     code=400)
    if request.method != 'POST':
        return _page(request, 'Nouveau mot de passe', 'Choisissez un mot de passe d\'au moins 8 caractères.', formulaire=True)

    # Sans les espaces du début et de la fin, comme à l'inscription (voir mot_de_passe_correct).
    nouveau = request.POST.get('nouveau', '').strip()
    erreurs = []
    if nouveau != request.POST.get('confirmation', '').strip():
        erreurs.append('Les deux mots de passe ne correspondent pas.')
    elif len(nouveau) < 8:
        erreurs.append('Le mot de passe doit contenir au moins 8 caractères.')
    else:
        try:
            validate_password(nouveau, user)
        except DjangoValidationError as e:
            erreurs.extend(e.messages)
    if erreurs:
        return _page(request, 'Nouveau mot de passe', 'Choisissez un mot de passe d\'au moins 8 caractères.',
                     formulaire=True, erreurs=erreurs, code=400)

    user.set_password(nouveau)
    user.email_verifie = True  # recevoir le lien prouve que l'adresse lui appartient
    user.save(update_fields=['password', 'email_verifie'])
    _revoquer_sessions(user)
    debloquer(user.email, request.META.get('REMOTE_ADDR', ''))
    return _page(request, 'Mot de passe modifié', 'Vous pouvez vous connecter avec votre nouveau mot de passe.', succes=True)


class CustomTokenObtainPairView(TokenObtainPairView):
    throttle_classes = [LoginRateThrottle, LoginIPRateThrottle]
    serializer_class = CustomTokenObtainPairSerializer


class CodeConnexionThrottle(LimiteAnonyme):
    scope = 'code_connexion'


class RenvoiCodeThrottle(LimiteAnonyme):
    scope = 'code_connexion_renvoi'


class CodeConnexionView(APIView):
    """Deuxième étape de la connexion : le code reçu par email (voir code_connexion.py)."""
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [CodeConnexionThrottle]

    def post(self, request):
        donnees = request.data if isinstance(request.data, dict) else {}
        try:
            user = code_connexion.valider(donnees.get('defi'), donnees.get('code'))
        except code_connexion.CodeRefuse as e:
            return Response({'detail': e.message}, status=e.code_http)
        reponse = jetons_pour(user)
        if donnees.get('se_souvenir', True) not in (False, 'false', '0', 0):
            reponse['appareil'] = code_connexion.jeton_appareil(user)
        return Response(reponse)


class RenvoyerCodeView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [RenvoiCodeThrottle]

    def post(self, request):
        donnees = request.data if isinstance(request.data, dict) else {}
        try:
            code_connexion.renvoyer(donnees.get('defi'))
        except code_connexion.EnvoiImpossible as e:
            return Response({'detail': str(e)}, status=status.HTTP_429_TOO_MANY_REQUESTS)
        return Response({'detail': "Un nouveau code vient d'être envoyé."})


class RenouvellementView(TokenRefreshView):
    throttle_classes = [RenouvellementRateThrottle]
    serializer_class = RenouvellementSerializer


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(UserSerializer(request.user).data)


class ChangePasswordView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = ChangePasswordSerializer(data=request.data, context={'request': request})
        if serializer.is_valid():
            request.user.set_password(serializer.validated_data['new_password'])
            request.user.save()
            _revoquer_sessions(request.user)
            # Toutes les sessions viennent d'être coupées : on en rouvre une pour la personne
            # qui vient de prouver son identité.
            refresh = RefreshToken.for_user(request.user)
            return Response({'message': 'Mot de passe modifié.',
                             'access': str(refresh.access_token), 'refresh': str(refresh)})
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
