"""FX-07 : un quota atteint répond 429, un vrai refus reste à 403."""
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.test import SimpleTestCase
from django.utils.decorators import method_decorator
from django_ratelimit.decorators import ratelimit
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory, force_authenticate
from rest_framework.views import APIView
from types import SimpleNamespace

from .outils_tests import tests_rapides


class VueLimitee(APIView):
    """Même décorateur et même limite que /api/ask/."""
    @method_decorator(ratelimit(key='user', rate='30/h', block=True))
    def post(self, request):
        return Response({'ok': True})


class VueInterdite(APIView):
    throttle_classes = []

    def post(self, request):
        raise PermissionDenied


@tests_rapides
class CodesErreurTests(SimpleTestCase):
    def appeler(self, vue):
        requete = APIRequestFactory().post('/')
        force_authenticate(requete, SimpleNamespace(pk=1, is_authenticated=True, is_active=True))
        return vue.as_view()(requete)

    def test_31e_question_donne_429_en_francais(self):
        cache.clear()
        for _ in range(30):
            self.assertEqual(self.appeler(VueLimitee).status_code, 200)
        r = self.appeler(VueLimitee)
        self.assertEqual(r.status_code, 429)
        self.assertIn('limite', r.data['erreur'])
        self.assertEqual(r.data['detail'], r.data['erreur'])  # « detail » : lu par l'appli mobile

    def test_vrai_refus_reste_403(self):
        self.assertEqual(self.appeler(VueInterdite).status_code, 403)
