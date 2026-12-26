"""FX-12 à FX-16 : les fichiers de mise en ligne gardent leurs protections."""
import re
import subprocess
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


class GitHubTests(SimpleTestCase):
    def test_l_ancien_deploiement_par_mot_de_passe_a_disparu(self):
        self.assertFalse((RACINE / '.github/workflows/deploy.yml').exists())

    def test_ci_sans_droit_d_ecriture_ni_action_modifiable(self):
        ci = lire('.github/workflows/ci.yml')
        self.assertRegex(ci, r'\npermissions:\n  contents: read\n')
        actions = re.findall(r'uses: (\S+)', ci)
        self.assertTrue(actions)
        for action in actions:  # une étiquette (@v7) peut être déplacée, pas une empreinte
            self.assertRegex(action, r'^[\w.-]+/[\w.-]+@[0-9a-f]{40}$')
        self.assertNotIn('secrets.', ci)

    def test_meme_python_en_ci_et_en_ligne(self):
        ci = re.search(r'PYTHON_VERSION: "([\d.]+)"', lire('.github/workflows/ci.yml')).group(1)
        self.assertIn(f'- key: PYTHON_VERSION\n        value: {ci}\n', lire('render.yaml'))


class DonneesPersonnellesTests(SimpleTestCase):
    def git(self, *args):
        try:
            return subprocess.run(['git', *args], cwd=RACINE, capture_output=True, text=True)
        except FileNotFoundError:
            self.skipTest('git absent')

    def test_les_fichiers_des_utilisateurs_ne_sont_pas_dans_git(self):
        r = self.git('ls-files', 'media/documents_utilisateurs')
        if r.returncode:
            self.skipTest('pas un dépôt git')
        self.assertEqual(r.stdout, '')
        # --no-index : juge seulement les règles de .gitignore. Code 0 = ignoré, 1 = suivi.
        def ignore(chemin):
            return self.git('check-ignore', '-q', '--no-index', chemin).returncode == 0
        self.assertTrue(ignore('media/documents_utilisateurs/nouveau.pdf'))
        self.assertTrue(ignore('.env'))
        self.assertFalse(ignore('media/documents_juridiques/nouvelle_loi.pdf'))
        self.assertFalse(ignore('.env.example'))
