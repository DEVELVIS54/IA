"""Réglages communs aux tests de sécurité (aucun effet en ligne)."""
from django.core.cache import caches
from django.core.cache.backends.locmem import LocMemCache
from django.test import override_settings

def connecter_admin(client, user):
    """Connexion complète à l'administration : mot de passe ET code du téléphone (SEC-11)."""
    from authentification.deux_facteurs import CLE_OK
    client.force_login(user)
    session = client.session
    session[CLE_OK] = user.pk
    session.save()


class LocMemAvecSecurite(LocMemCache):
    """Cache des tests : le vider (cache.clear() au début d'un test) vide aussi celui des verrous,
    sinon les essais de connexion d'un test compteraient dans le suivant."""
    def clear(self):
        super().clear()
        caches['securite'].clear()


LOCMEM = {
    'default': {'BACKEND': 'config.outils_tests.LocMemAvecSecurite'},
    # Comme en ligne : les verrous de connexion à part (antibruteforce.securite()).
    'securite': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'securite',
                 'OPTIONS': {'MAX_ENTRIES': 200000}},
}

# DEBUG vaut toujours False pendant les tests, mais les réglages HTTPS dépendent de la
# variable d'environnement : on les neutralise pour obtenir le même résultat partout.
tests_rapides = override_settings(
    CACHES=LOCMEM,
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    # Le hachage de production est lent exprès (environ 0,3 s) : inutile quand ce n'est pas lui qu'on teste.
    PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'],
    SECURE_SSL_REDIRECT=False,
)
