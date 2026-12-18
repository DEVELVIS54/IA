"""Crée ou met à jour le compte administrateur à partir des variables d'environnement.

Variables (à définir dans Render > Environment, jamais dans le code) :
  DJANGO_SUPERUSER_EMAIL     adresse de connexion
  DJANGO_SUPERUSER_PASSWORD  mot de passe

Sans ces variables, la commande ne fait rien. Lancée à chaque build : si le mot de passe
change dans Render, il est mis à jour au prochain déploiement. Le compte est toujours
staff, superutilisateur, actif et vérifié.
"""
import os

from django.core.management.base import BaseCommand

from authentification.models import User


class Command(BaseCommand):
    help = 'Crée ou met à jour le compte admin défini par DJANGO_SUPERUSER_EMAIL / _PASSWORD.'

    def handle(self, *args, **options):
        email = (os.environ.get('DJANGO_SUPERUSER_EMAIL') or '').strip().lower()
        mot_de_passe = os.environ.get('DJANGO_SUPERUSER_PASSWORD') or ''
        if not email or not mot_de_passe:
            self.stdout.write('Compte admin : variables DJANGO_SUPERUSER_* absentes, rien à faire.')
            return

        user, cree = User.objects.get_or_create(
            email=email,
            defaults={'username': email},
        )
        user.is_staff = True
        user.is_superuser = True
        user.is_active = True
        user.email_verifie = True
        user.set_password(mot_de_passe)
        user.save()
        action = 'créé' if cree else 'mis à jour'
        self.stdout.write(f'Compte admin {action} (mot de passe appliqué).')
