from rest_framework import exceptions, serializers
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import update_last_login
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from rest_framework_simplejwt.exceptions import InvalidToken
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer, TokenRefreshSerializer

from .antibruteforce import demander_essai, essai_reussi, message_attente

from . import code_connexion
from .jetables import domaine_jetable

User = get_user_model()
MSG_EMAIL_JETABLE = "Les adresses email jetables ne sont pas acceptées. Utilisez votre adresse habituelle."


def chercher_par_email(email, **filtres):
    """Trouve le compte d'une adresse sans tenir compte des majuscules, ou None.

    D'anciens comptes peuvent ne différer que par la casse : l'adresse exacte passe d'abord,
    puis un compte vérifié, puis le plus ancien (le choix est toujours le même).
    """
    email = (email or '').strip()
    # PostgreSQL confond « ı » et « i », ou « ſ » et « s », en majuscules. On revérifie avec la même
    # règle que le verrou anti-force brute, sinon ces lettres donneraient des essais illimités.
    comptes = [u for u in User.objects.filter(email__iexact=email, **filtres).order_by('-email_verifie', 'pk')
               if u.email.lower() == email.lower()]
    return next((u for u in comptes if u.email == email), comptes[0] if comptes else None)


def mot_de_passe_correct(user, saisi):
    """Compare le mot de passe exact, puis sans les espaces du début et de la fin.

    Tout nouveau mot de passe est enregistré sans ces espaces. L'essai exact reste nécessaire
    pour les comptes dont l'ancien formulaire de réinitialisation les avait gardés.
    """
    essais = dict.fromkeys([saisi, saisi.strip()])  # une seule valeur s'il n'y a pas d'espace
    if user is None:
        # Compte inconnu : on fait quand même le calcul, volontairement lent. Sinon la réponse,
        # bien plus rapide, dirait quelles adresses ont un compte.
        for essai in essais:
            make_password(essai)
        return False
    return any(user.check_password(essai) for essai in essais)


class EmailSerializer(serializers.Serializer):
    """Adresse envoyée à « Mot de passe oublié » et « Renvoyer l'email » : un texte, rien d'autre."""
    email = serializers.CharField(required=False, allow_blank=True, allow_null=True)


class InscriptionSerializer(serializers.ModelSerializer):
    # Champ déclaré à la main : sinon DRF ajoute son propre contrôle d'unicité, sensible à la
    # casse et au message technique (« Un objet utilisateur avec ce champ… »).
    # 150 : l'adresse sert aussi de nom d'utilisateur, limité à cette taille par Django.
    email = serializers.EmailField(max_length=150)
    password = serializers.CharField(write_only=True, min_length=8)

    class Meta:
        model = User
        fields = ['email', 'password']

    # Compte qui avait déjà cette adresse, ou None. On ne le dit pas au visiteur : la réponse
    # est la même que pour un nouveau compte, et c'est le propriétaire qui reçoit un email.
    # Sinon, un robot qui change d'adresse IP à chaque essai pouvait tester des milliers
    # d'emails, puis n'attaquer que les comptes qui existent.
    compte_existant = None

    def validate_email(self, value):
        # On vérifie exactement la valeur qui sera enregistrée.
        value = value.lower()
        if domaine_jetable(value):
            raise serializers.ValidationError(MSG_EMAIL_JETABLE)
        self.compte_existant = chercher_par_email(value)
        return value

    def validate(self, attrs):
        # Mêmes règles que le changement et la réinitialisation (settings.AUTH_PASSWORD_VALIDATORS).
        try:
            validate_password(attrs['password'], User(email=attrs['email']))
        except DjangoValidationError as e:
            raise serializers.ValidationError({'password': list(e.messages)})
        return attrs

    def create(self, validated_data):
        """Nouveau compte, ou le compte qui existait déjà (voir compte_existant)."""
        if self.compte_existant:
            # Même calcul, volontairement lent, que pour un vrai compte : le temps de réponse
            # ne doit pas trahir l'adresse.
            make_password(validated_data['password'])
            return self.compte_existant
        try:
            with transaction.atomic():
                return User.objects.create_user(
                    username=validated_data['email'],
                    email=validated_data['email'],
                    password=validated_data['password']
                )
        except IntegrityError:
            # Double appui sur « S'inscrire » : les deux demandes ont passé la vérification,
            # et c'est la base qui refuse la seconde.
            self.compte_existant = chercher_par_email(validated_data['email'])
            if not self.compte_existant:
                raise
            return self.compte_existant


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ['id', 'email', 'created_at', 'email_verifie']


class CustomTokenObtainPairSerializer(TokenObtainPairSerializer):
    username_field = 'email'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Reçu tel quel : mot_de_passe_correct() s'occupe des espaces.
        self.fields['password'].trim_whitespace = False
        # Jeton donné après un code email réussi : cet appareil n'a plus besoin de code (30 jours).
        self.fields['appareil'] = serializers.CharField(required=False, allow_blank=True, write_only=True)

    def validate(self, attrs):
        email = attrs.get('email')
        password = attrs.get('password')

        # Verrou anti-force brute : après trop d'échecs, on refuse sans même regarder
        # le mot de passe (voir antibruteforce.py).
        requete = self.context.get('request')
        ip = requete.META.get('REMOTE_ADDR', '') if requete else ''
        reste = demander_essai(email, ip)
        if reste:
            raise serializers.ValidationError(message_attente(reste))

        # Même message et même temps de réponse pour un compte inconnu et un mauvais mot de passe.
        user = chercher_par_email(email)
        if not mot_de_passe_correct(user, password):
            raise serializers.ValidationError("Email ou mot de passe incorrect.")

        # Identifiants corrects : cet essai n'était pas un échec.
        essai_reussi(email, ip)

        if not user.is_active:
            raise serializers.ValidationError("Compte inactif.")

        # Email pas encore confirmé : réponse 403 avec un code que les applis reconnaissent
        # pour proposer « Renvoyer l'email ».
        if not user.email_verifie:
            raise exceptions.PermissionDenied({
                'code': 'email_non_verifie',
                'detail': "Confirmez d'abord votre adresse email : ouvrez le lien que nous vous avons envoyé.",
            })

        # Double authentification : appareil inconnu -> code par email, aucun jeton pour l'instant.
        if code_connexion.actif() and not code_connexion.appareil_reconnu(user, attrs.get('appareil')):
            try:
                return code_connexion.lancer_defi(user)
            except code_connexion.EnvoiImpossible as e:
                raise exceptions.Throttled(detail=str(e))

        # Date lue par le tableau de bord (« Comptes connectés »). Le réglage UPDATE_LAST_LOGIN
        # ne suffirait pas : cette méthode remplace celle qui l'utilise.
        update_last_login(None, user)
        return jetons_pour(user)


def jetons_pour(user):
    refresh = CustomTokenObtainPairSerializer.get_token(user)
    return {
        'access': str(refresh.access_token),
        'refresh': str(refresh),
    }


class RenouvellementSerializer(TokenRefreshSerializer):
    def validate(self, attrs):
        try:
            return super().validate(attrs)
        except User.DoesNotExist:  # compte supprimé depuis : 401, et non une erreur 500
            raise InvalidToken()


class ChangePasswordSerializer(serializers.Serializer):
    old_password = serializers.CharField(required=True, trim_whitespace=False)
    new_password = serializers.CharField(required=True, min_length=8)

    def validate_old_password(self, value):
        user = self.context['request'].user
        if not mot_de_passe_correct(user, value):
            raise serializers.ValidationError("Mot de passe actuel incorrect.")
        return value

    def validate_new_password(self, value):
        # Mêmes règles que l'inscription et la réinitialisation (validateurs Django).
        try:
            validate_password(value, self.context['request'].user)
        except DjangoValidationError as e:
            raise serializers.ValidationError(list(e.messages))
        return value
