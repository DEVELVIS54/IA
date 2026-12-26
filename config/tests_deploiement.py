"""FX-12 à FX-16 : les fichiers de mise en ligne gardent leurs protections."""
import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

RACINE = Path(settings.BASE_DIR)


def lire(nom):
    return (RACINE / nom).read_text(encoding='utf-8')


class RenderTests(SimpleTestCase):
    def test_assez_de_guichets_et_journal_sans_jetons(self):
        commande = re.search(r'startCommand: >-\n((?:      .*\n)+)', lire('render.yaml')).group(1)
        self.assertIn('--workers 1 --threads 20 ', commande)
        self.assertIn('--access-logfile -', commande)
        # %(r)s et %(q)s écriraient les liens des emails, donc leurs jetons, dans le journal.
        self.assertIn('%(U)s', commande)
        for interdit in ('%(r)s', '%(q)s', '%(f)s'):
            self.assertNotIn(interdit, commande)

    def test_deploiement_a_chaque_commit_tant_que_la_ci_n_est_pas_verte(self):
        self.assertIn('\n    autoDeployTrigger: commit\n', lire('render.yaml'))
