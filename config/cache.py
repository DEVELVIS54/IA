"""Cache en base avec des compteurs exacts.

Le `incr` d'origine de Django lit la valeur puis la réécrit, en deux temps :
- deux requêtes simultanées lisent « 12 » et écrivent toutes deux « 13 » : une est oubliée ;
- la réécriture remplace la date d'expiration par la durée par défaut (1 h).
Les limites de requêtes et le verrou anti-force brute reposent sur `incr` : il doit être juste.
"""
import base64
import pickle

from django.core.cache.backends.db import DatabaseCache
from django.db import connections, router, transaction


class CacheBaseCompteursExacts(DatabaseCache):
    def incr(self, key, delta=1, version=None):
        cle = self.make_and_validate_key(key, version=version)
        db = router.db_for_write(self.cache_model_class)
        table = connections[db].ops.quote_name(self._table)
        with transaction.atomic(using=db), connections[db].cursor() as c:
            # FOR UPDATE réserve la ligne : une autre requête attend son tour avant de la lire.
            c.execute(f'SELECT value FROM {table} WHERE cache_key = %s AND expires > now() FOR UPDATE', [cle])
            ligne = c.fetchone()
            if ligne is None:
                raise ValueError(f"Clé absente du cache : {key!r}")
            nouveau = pickle.loads(base64.b64decode(ligne[0])) + delta
            valeur = base64.b64encode(pickle.dumps(nouveau, self.pickle_protocol)).decode('latin1')
            # « expires » n'est pas modifié : le compteur garde sa durée de vie d'origine.
            c.execute(f'UPDATE {table} SET value = %s WHERE cache_key = %s', [valeur, cle])
        return nouveau
