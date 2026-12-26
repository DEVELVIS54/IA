"""FX-06 : les compteurs de sécurité rangés dans le cache en base doivent être exacts et durer."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

from django.conf import settings
from django.core.cache import cache
from django.db import connection, connections
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from django_ratelimit.core import is_ratelimited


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
    def test_120_requetes_simultanees_limite_30(self):
        cache.clear()
        requete = SimpleNamespace(method='POST', user=SimpleNamespace(pk=1))

        def essai(_):
            try:
                return is_ratelimited(requete, group='test', key='user', rate='30/h', increment=True)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(8) as pool:
            refus = list(pool.map(essai, range(120)))
        self.assertEqual(refus.count(False), 30)
