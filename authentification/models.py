from django.db import models

# Create your models here.
from django.contrib.auth.models import AbstractUser
from django.db import models

class User(AbstractUser):
    telephone = models.CharField(max_length=20, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['username']

    email = models.EmailField(unique=True)
    # Passe à True quand l'utilisateur clique sur le lien reçu par email
    # (ou réinitialise son mot de passe, ce qui prouve aussi qu'il possède l'adresse).
    email_verifie = models.BooleanField(default=False)

    def __str__(self):
        return self.email


class DeuxFacteurs(models.Model):
    """Double authentification d'un compte staff (authentification/deux_facteurs.py)."""
    utilisateur = models.OneToOneField(User, on_delete=models.CASCADE, related_name='deux_facteurs')
    # Secret partagé avec l'appli du téléphone (base32). Sans lui, aucun code ne peut être calculé.
    secret = models.CharField(max_length=64)
    # Dernier pas de temps accepté : un code déjà utilisé est refusé, même dans ses 30 secondes.
    dernier_pas = models.BigIntegerField(default=0)
    # Empreintes des codes de secours encore valables (« sel$sha256 »), jamais les codes eux-mêmes.
    codes_secours = models.JSONField(default=list, blank=True)
    active_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'double authentification'
        verbose_name_plural = 'doubles authentifications'

    def __str__(self):
        return f'Double authentification de {self.utilisateur.email}'