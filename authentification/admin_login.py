"""Verrou anti-force brute sur la connexion à l'administration Django.

La page /admin/login/ est déjà limitée à 10 essais/minute par adresse IP (décorateur
ratelimit dans config/urls.py). On y ajoute le même verrou que l'API : voir antibruteforce.py.

Le formulaire est activé dans AuthentificationConfig.ready() (admin.site.login_form).
"""
from django import forms
from django.contrib.admin.forms import AdminAuthenticationForm

from .antibruteforce import demander_essai, essai_reussi, message_attente


class AdminAuthenticationFormAvecVerrou(AdminAuthenticationForm):
    def clean(self):
        identifiant = self.cleaned_data.get('username')
        if not identifiant or not self.cleaned_data.get('password'):
            return super().clean()  # champ vide : aucun mot de passe ne sera vérifié

        ip = self.request.META.get('REMOTE_ADDR', '') if self.request else ''
        reste = demander_essai(identifiant, ip)
        if reste:
            raise forms.ValidationError(message_attente(reste))

        cleaned = super().clean()  # lève une erreur si l'identifiant est refusé : l'essai reste compté
        essai_reussi(identifiant, ip)
        return cleaned
