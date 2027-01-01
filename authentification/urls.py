from django.urls import path

from .views import (ChangePasswordView, CodeConnexionView, CustomTokenObtainPairView, RenvoyerCodeView, InscriptionView, MeView,
                    MotDePasseOublieView, RenouvellementView, RenvoyerVerificationView,
                    reinitialiser_mot_de_passe, verifier_email)

urlpatterns = [
    path('inscription/', InscriptionView.as_view()),
    path('connexion/', CustomTokenObtainPairView.as_view()),
    # Double authentification : code reçu par email (voir code_connexion.py)
    path('connexion/code/', CodeConnexionView.as_view()),
    path('connexion/code/renvoyer/', RenvoyerCodeView.as_view()),
    path('refresh/', RenouvellementView.as_view()),
    path('change-password/', ChangePasswordView.as_view()),
    path('me/', MeView.as_view()),
    # Vérification de l'email
    path('renvoyer-verification/', RenvoyerVerificationView.as_view()),
    path('verifier-email/', verifier_email, name='verifier-email'),
    # Mot de passe oublié
    path('mot-de-passe-oublie/', MotDePasseOublieView.as_view()),
    path('reinitialiser-mot-de-passe/', reinitialiser_mot_de_passe, name='reinitialiser-mot-de-passe'),
]
