"""Réglages communs aux tests de sécurité (aucun effet en ligne)."""
from django.test import override_settings

LOCMEM = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}

# DEBUG vaut toujours False pendant les tests, mais les réglages HTTPS dépendent de la
# variable d'environnement : on les neutralise pour obtenir le même résultat partout.
tests_rapides = override_settings(
    CACHES=LOCMEM,
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    # Le hachage de production est lent exprès (environ 0,3 s) : inutile quand ce n'est pas lui qu'on teste.
    PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'],
    SECURE_SSL_REDIRECT=False,
)
