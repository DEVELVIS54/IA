"""Limites de requêtes de l'API, exactes même quand les demandes arrivent toutes ensemble.

Les classes d'origine de DRF lisent la liste des visites, puis la réécrivent : vingt demandes
simultanées lisent la même liste et passent toutes. Ici, on ajoute 1 à un compteur en une seule
opération (voir config/cache.py). Il disparaît `duration` secondes après la première demande.
"""
import time

from rest_framework.throttling import AnonRateThrottle, SimpleRateThrottle, UserRateThrottle

from authentification.antibruteforce import compter


class LimiteExacte:
    def allow_request(self, request, view):
        cle = self.get_cache_key(request, view)
        if self.rate is None or cle is None:
            return True
        self.cle_fin = f'{cle}:fin'
        nombre = compter(cle, self.duration)
        if nombre == 1:
            self.cache.set(self.cle_fin, time.time() + self.duration, self.duration)
        return nombre <= self.num_requests

    def wait(self):
        """Secondes à attendre, affichées à l'utilisateur."""
        return max(1, (self.cache.get(self.cle_fin) or time.time() + self.duration) - time.time())


class LimiteAnonyme(LimiteExacte, AnonRateThrottle):
    """Par adresse IP, pour les visiteurs non connectés."""


class LimiteUtilisateur(LimiteExacte, UserRateThrottle):
    """Par compte connecté."""


class LimiteSite(LimiteExacte, SimpleRateThrottle):
    """Un seul compteur pour tout le site, quelle que soit l'adresse IP.

    Les limites par adresse ne servent à rien contre un robot qui change d'adresse à chaque
    demande (réseaux de « proxys résidentiels », IPv6, téléphones…). Celle-ci plafonne ce que
    tout le site peut dépenser : emails de Brevo, comptes créés, appels à l'IA. À régler bien
    au-dessus d'une journée normale, sinon ce sont les vrais visiteurs qui seraient refusés.
    """
    def get_cache_key(self, request, view):
        return f'throttle_site_{self.scope}'
