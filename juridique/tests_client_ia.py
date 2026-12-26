from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase

from .outils_tests import morceau, reponse_ia
from .services import client_ia
from .services.client_ia import APPELS_MAX, IAOccupee, place_ia
from .tests_questions import QuestionTestCase, fermer, lire_flux


class ClientPartageTests(SimpleTestCase):
    def setUp(self):
        client_ia.get_client.cache_clear()
        self.addCleanup(client_ia.get_client.cache_clear)

    def test_un_seul_client_avec_un_delai(self):
        with mock.patch.object(client_ia, 'OpenAI') as fabrique:
            self.assertIs(client_ia.get_client(), client_ia.get_client())
        fabrique.assert_called_once()
        options = fabrique.call_args.kwargs
        self.assertEqual((options['timeout'].read, options['timeout'].connect), (45, 5))
        self.assertEqual(options['max_retries'], 1)


class PlacesLimiteesTests(QuestionTestCase):
    def occuper(self, nombre):
        for _ in range(nombre):
            place = place_ia()
            place.__enter__()
            self.addCleanup(place.__exit__, None, None, None)

    def test_une_place_de_trop_refusee_tout_de_suite(self):
        self.occuper(APPELS_MAX - 1)
        self.assertEqual(self.ask().status_code, 200)  # la dernière place
        self.occuper(1)
        reponse = self.ask('Autre question de droit ?')
        self.assertEqual(reponse.status_code, 503)
        self.assertIn('Réessayez dans un instant', reponse.data['erreur'])
        self.assertIn('Réessayez dans un instant', lire_flux(self.flux('Encore une autre ?'))[-1]['erreur'])
        self.assertEqual(self.create.call_count, 1)

    def test_place_rendue_apres_vingt_departs_et_vingt_pannes(self):
        for _ in range(20):
            cache.clear()  # remet le quota horaire à zéro
            self.create.side_effect = None
            self.create.return_value = (morceau(t) for t in 'abc')
            reponse = self.flux()
            lecture = iter(reponse.streaming_content)
            next(lecture), next(lecture)
            fermer(reponse)
            self.create.side_effect = RuntimeError('panne')
            lire_flux(self.flux())
        cache.clear()
        self.create.side_effect = None
        self.create.return_value = reponse_ia('18 %')
        self.occuper(APPELS_MAX - 1)  # toutes les places étaient bien libres
        self.assertEqual(self.ask('Nouvelle question ?').data['reponse'], '18 %')

    def test_exception_dediee(self):
        self.occuper(APPELS_MAX)
        with self.assertRaises(IAOccupee), place_ia():
            pass
