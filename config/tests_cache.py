"""FX-06 : les compteurs de sécurité rangés dans le cache en base doivent être exacts et durer."""
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

from django.conf import settings
from django.core.cache import cache
from django.db import connection, connections
from django.test import RequestFactory, TestCase, TransactionTestCase
from django.utils import timezone
from django_ratelimit.core import is_ratelimited

from authentification.views import InscriptionRateThrottle


def _expiration(cle):
    with connection.cursor() as c:
        c.execute('SELECT expires FROM fasox_cache WHERE cache_key = %s', [cache.make_key(cle)])
        return c.fetchone()[0]


class CacheEnBaseTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_un_verrou_survit_a_700_autres_entrees(self):
        self.assertGreaterEqual(settings.CACHES['default']['OPTIONS']['MAX_ENTRIES'], 10000)
        cache.set('a_verrou', 'pose', 900)  # « a » : première victime du ménage alphabétique de Django
        for i in range(700):
            cache.set(f'entree_{i}', i, 900)
        self.assertEqual(cache.get('a_verrou'), 'pose')

    def test_incr_conserve_l_expiration(self):
        cache.set('compteur', 1, 900)
        avant = _expiration('compteur')
        self.assertEqual(cache.incr('compteur'), 2)
        self.assertEqual(cache.decr('compteur'), 1)
        self.assertEqual(_expiration('compteur'), avant)
        self.assertLess((avant - timezone.now()).total_seconds(), 901)

    def test_incr_cle_absente_ou_expiree(self):
        with self.assertRaises(ValueError):
            cache.incr('absente')
        cache.set('perimee', 5, -10)
        with self.assertRaises(ValueError):
            cache.incr('perimee')


class ConcurrenceTests(TransactionTestCase):
    def en_meme_temps(self, action, tours=15, fils=8):
        """Les fils partent ensemble à chaque tour : sans cela, ils se croisent rarement et un
        compteur faux paraîtrait juste."""
        depart = threading.Barrier(fils, timeout=20)

        def travail(_):
            try:
                resultats = []
                for _ in range(tours):
                    depart.wait()
                    resultats.append(action())
                return resultats
            finally:
                connections.close_all()

        with ThreadPoolExecutor(fils) as pool:
            return [r for resultats in pool.map(travail, range(fils)) for r in resultats]

    def test_aucun_ajout_perdu(self):
        cache.clear()
        cache.set('compteur', 0, 900)
        self.en_meme_temps(lambda: cache.incr('compteur'))
        self.assertEqual(cache.get('compteur'), 120)

    def test_limites_de_l_api_exactes(self):
        # Même défaut, autre compteur : DRF laissait passer 38 inscriptions au lieu de 20.
        cache.clear()
        requete = RequestFactory().post('/', REMOTE_ADDR='41.0.0.1')
        requete.user = None
        accords = self.en_meme_temps(lambda: InscriptionRateThrottle().allow_request(requete, None), tours=5)
        self.assertEqual(accords.count(True), 20)

    def test_120_requetes_simultanees_limite_30(self):
        cache.clear()
        requete = SimpleNamespace(method='POST', user=SimpleNamespace(pk=1))
        refus = self.en_meme_temps(
            lambda: is_ratelimited(requete, group='test', key='user', rate='30/h', increment=True))
        self.assertEqual(refus.count(False), 30)
