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
