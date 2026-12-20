from rest_framework import exceptions, serializers
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError

User = get_user_model()

class InscriptionSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, min_length=8)

    class Meta:
        model = User
        fields = ['email', 'password']

    def validate_email(self, value):
        if User.objects.filter(email=value).exists():
            raise serializers.ValidationError("Cet email est déjà utilisé.")
        return value

    def create(self, validated_data):
        user = User.objects.create_user(
            username=validated_data['email'],
            email=validated_data['email'],
            password=validated_data['password']
        )
        return user

class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ['id', 'email', 'created_at', 'email_verifie']
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from django.contrib.auth import authenticate

from .antibruteforce import secondes_restantes, enregistrer_echec, reinitialiser

class CustomTokenObtainPairSerializer(TokenObtainPairSerializer):
    username_field = 'email'

    def validate(self, attrs):
        email = attrs.get('email')
        password = attrs.get('password')

        # Verrou anti-force brute : si ce compte a déjà trop d'échecs récents,
        # on refuse sans même regarder le mot de passe (protège même face à
        # une attaque venant de plusieurs adresses IP).
        reste = secondes_restantes(email)
        if reste:
            minutes = max(1, round(reste / 60))
            raise serializers.ValidationError(
                f"Trop de tentatives de connexion. Réessayez dans {minutes} minute(s), "
                "ou utilisez « Mot de passe oublié »."
            )

        # Cherche l'utilisateur par email
        try:
            user = User.objects.get(email=email)
        except User.DoesNotExist:
            enregistrer_echec(email)
            raise serializers.ValidationError("Email ou mot de passe incorrect.")

        # Vérifie le mot de passe
        if not user.check_password(password):
            enregistrer_echec(email)
            raise serializers.ValidationError("Email ou mot de passe incorrect.")

        # Identifiants corrects : on remet le compteur d'échecs à zéro.
        reinitialiser(email)

        if not user.is_active:
            raise serializers.ValidationError("Compte inactif.")

        # Email pas encore confirmé : réponse 403 avec un code que les applis reconnaissent
        # pour proposer « Renvoyer l'email ».
        if not user.email_verifie:
            raise exceptions.PermissionDenied({
                'code': 'email_non_verifie',
                'detail': "Confirmez d'abord votre adresse email : ouvrez le lien que nous vous avons envoyé.",
            })

        refresh = self.get_token(user)
        return {
            'access': str(refresh.access_token),
            'refresh': str(refresh),
        }
        
class ChangePasswordSerializer(serializers.Serializer):
    old_password = serializers.CharField(required=True)
    new_password = serializers.CharField(required=True, min_length=8)

    def validate_old_password(self, value):
        user = self.context['request'].user
        if not user.check_password(value):
            raise serializers.ValidationError("Mot de passe actuel incorrect.")
        return value

    def validate_new_password(self, value):
        # Mêmes règles que l'inscription et la réinitialisation (validateurs Django).
        try:
            validate_password(value, self.context['request'].user)
        except DjangoValidationError as e:
            raise serializers.ValidationError(list(e.messages))
        return value