from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView

from .views import (ChangePasswordView, CustomTokenObtainPairView, InscriptionView, MeView,
                    MotDePasseOublieView, RenvoyerVerificationView, reinitialiser_mot_de_passe,
                    verifier_email)

urlpatterns = [
    path('inscription/', InscriptionView.as_view()),
    path('connexion/', CustomTokenObtainPairView.as_view()),
    path('refresh/', TokenRefreshView.as_view()),
    path('change-password/', ChangePasswordView.as_view()),
    path('me/', MeView.as_view()),
    # Vérification de l'email
    path('renvoyer-verification/', RenvoyerVerificationView.as_view()),
    path('verifier-email/', verifier_email, name='verifier-email'),
    # Mot de passe oublié
    path('mot-de-passe-oublie/', MotDePasseOublieView.as_view()),
    path('reinitialiser-mot-de-passe/', reinitialiser_mot_de_passe, name='reinitialiser-mot-de-passe'),
]
