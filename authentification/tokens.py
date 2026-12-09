"""Jetons signés pour les liens envoyés par email.

- verification_token : valable PASSWORD_RESET_TIMEOUT (3 jours) ; devient invalide
  dès que l'email est vérifié (l'état entre dans l'empreinte).
- reset_token : valable 1 heure ; devient invalide dès que le mot de passe change
  (le hachage du mot de passe entre dans l'empreinte, comme dans Django).
"""
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.utils.http import base36_to_int

DUREE_RESET = 60 * 60  # 1 heure


class VerificationTokenGenerator(PasswordResetTokenGenerator):
    key_salt = 'fasox.authentification.verification-email'

    def _make_hash_value(self, user, timestamp):
        return f'{user.pk}{user.email}{user.email_verifie}{timestamp}'


class ResetTokenGenerator(PasswordResetTokenGenerator):
    key_salt = 'fasox.authentification.reinitialisation'

    def check_token(self, user, token):
        if not super().check_token(user, token):
            return False
        try:
            ts = base36_to_int(token.split('-')[0])
        except (ValueError, IndexError):
            return False
        return self._num_seconds(self._now()) - ts <= DUREE_RESET


verification_token = VerificationTokenGenerator()
reset_token = ResetTokenGenerator()
