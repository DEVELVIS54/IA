"""SEC-09 : un JSON piégé reçoit un refus propre (400), jamais une erreur 500."""
import logging

from django.test import TestCase

from .outils_tests import tests_rapides


@tests_rapides
class JsonPiegeTests(TestCase):
    def poster(self, corps):
        return self.client.post('/api/auth/connexion/', corps, content_type='application/json',
                                REMOTE_ADDR='41.0.0.1')

    def test_json_imbrique_a_l_infini(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        r = self.poster('[' * 200000 + ']' * 200000)
        self.assertEqual(r.status_code, 400)

    def test_nombre_geant(self):
        self.assertEqual(self.poster('{"email": ' + '9' * 100000 + '}').status_code, 400)

    def test_json_normal_toujours_lu(self):
        self.assertEqual(self.poster('{"email": "a@example.com", "password": "x"}').status_code, 400)
