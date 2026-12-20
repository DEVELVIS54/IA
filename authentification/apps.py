from django.apps import AppConfig


class AuthentificationConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'authentification'

    def ready(self):
        # Verrou anti-force brute par compte sur la connexion à l'administration.
        from django.contrib import admin
        from .admin_login import AdminAuthenticationFormAvecVerrou
        admin.site.login_form = AdminAuthenticationFormAvecVerrou
