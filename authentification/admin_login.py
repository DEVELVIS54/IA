"""Verrou anti-force brute PAR COMPTE sur la connexion à l'administration Django.

La page /admin/login/ est déjà limitée à 10 essais/minute PAR ADRESSE IP
(décorateur ratelimit dans config/urls.py). On ajoute ici le verrou PAR COMPTE,
exactement comme pour l'API : après plusieurs mots de passe faux pour un même
identifiant, ce compte est bloqué quelques minutes, quelle que soit l'IP.

Le formulaire est activé dans AuthentificationConfig.ready()
(admin.site.login_form).
"""
from django import forms
from django.contrib.admin.forms import AdminAuthenticationForm

from .antibruteforce import secondes_restantes, enregistrer_echec, reinitialiser


class AdminAuthenticationFormAvecVerrou(AdminAuthenticationForm):
    def clean(self):
        identifiant = (self.data.get('username') or '').strip()

        # Compte déjà bloqué : on refuse sans vérifier le mot de passe.
        reste = secondes_restantes(identifiant)
        if reste:
            minutes = max(1, round(reste / 60))
            raise forms.ValidationError(
                f"Trop de tentatives de connexion. Réessayez dans {minutes} minute(s)."
            )

        try:
            cleaned = super().clean()
        except forms.ValidationError:
            # Identifiant ou mot de passe refusé (ou compte non autorisé) : on compte l'échec.
            enregistrer_echec(identifiant)
            raise

        # Connexion acceptée : on remet le compteur à zéro.
        reinitialiser(identifiant)
        return cleaned
