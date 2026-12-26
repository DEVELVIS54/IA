"""FX-12 à FX-16 : les fichiers de mise en ligne gardent leurs protections."""
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core.mail import EmailMessage
from django.test import SimpleTestCase, override_settings

from authentification.brevo import BrevoBackend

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


class EmailsSansCleTests(SimpleTestCase):
    """Un lien de réinitialisation vaut un mot de passe : il ne doit pas finir dans les journaux."""
    def backend(self, **variables):
        env = {k: v for k, v in os.environ.items() if k != 'RENDER'}
        r = subprocess.run([sys.executable, '-c', 'from config import settings; print(settings.EMAIL_BACKEND)'],
                           cwd=RACINE, capture_output=True, text=True,
                           env={**env, 'BREVO_API_KEY': '', 'DEBUG': 'True', **variables})
        return r.stdout.strip()

    def test_console_sur_un_pc_mais_jamais_en_ligne(self):
        self.assertIn('console', self.backend())
        self.assertEqual(self.backend(RENDER='true'), 'authentification.brevo.BrevoBackend')

    @override_settings(BREVO_API_KEY='')
    def test_sans_cle_l_envoi_echoue_sans_rien_transmettre(self):
        with mock.patch('authentification.brevo.requests.post') as post, self.assertRaises(RuntimeError):
            BrevoBackend().send_messages([EmailMessage('Sujet', 'lien secret', to=['awa@example.com'])])
        post.assert_not_called()


class BuildTests(SimpleTestCase):
    """FX-13 : le modèle téléchargé est vérifié, la base n'est touchée qu'après les contrôles."""
    def test_ordre_du_build(self):
        build = lire('build.sh')
        etapes = ['requirements-render.txt', 'telecharger_modele.sh', 'check --deploy', 'CREATE EXTENSION',
                  'migrate', 'charger_corpus', 'flushexpiredtokens', 'clearsessions']
        positions = [build.find(e) for e in etapes]
        self.assertNotIn(-1, positions)
        self.assertEqual(positions, sorted(positions))
        self.assertIn('set -o errexit', build)

    def test_scripts_en_fins_de_ligne_linux(self):
        for nom in ('build.sh', 'telecharger_modele.sh'):
            self.assertNotIn(b'\r', (RACINE / nom).read_bytes(), nom)

    def test_modele_modifie_d_un_octet_arrete_le_build(self):
        bash = shutil.which('bash')
        if not bash or 'system32' in bash.lower() or 'windowsapps' in bash.lower():
            self.skipTest('bash absent (sous Windows, lancer les tests depuis Git Bash)')
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            source, modele = d / 'source', d / 'modele'
            source.mkdir()
            # Le vrai script, avec les empreintes de trois petits fichiers au lieu des 177 Mo.
            script = lire('telecharger_modele.sh')
            for nom in ('model_fr.onnx', 'vocab_map.npy', 'sentencepiece.bpe.model'):
                (source / nom).write_bytes(b'contenu de ' + nom.encode())
                script, n = re.subn(rf'\n[0-9a-f]{{64}} {re.escape(nom)}\n',
                                    f'\n{hashlib.sha256((source / nom).read_bytes()).hexdigest()} {nom}\n', script)
                self.assertEqual(n, 1)
            (d / 'script.sh').write_bytes(script.encode())

            def lancer():
                return subprocess.run([bash, 'script.sh'], cwd=d, capture_output=True, text=True, env={
                    **os.environ, 'EMBEDDING_MODEL_DIR': 'modele', 'MODELE_BASE_URL': source.as_uri()}).returncode

            self.assertEqual(lancer(), 0)
            self.assertEqual(len(list(modele.iterdir())), 3)
            # Fichier abîmé sur le disque : retéléchargé, donc réparé.
            (modele / 'model_fr.onnx').write_bytes(b'x')
            self.assertEqual(lancer(), 0)
            self.assertEqual((modele / 'model_fr.onnx').read_bytes(), b'contenu de model_fr.onnx')
            # Fichier remplacé à la source : build arrêté, rien n'est gardé.
            (modele / 'model_fr.onnx').unlink()
            (source / 'model_fr.onnx').write_bytes(b'contenu de model_fr.onnX')
            self.assertNotEqual(lancer(), 0)
            self.assertEqual([f.name for f in modele.glob('model_fr*')], [])


class ModeEmploiTests(SimpleTestCase):
    """FX-16 : .env.example cite toutes les variables lues, sans aucun secret."""
    def test_env_example_complet_et_sans_secret(self):
        brut = (RACINE / '.env.example').read_bytes()
        self.assertFalse(brut.startswith(b'\xef\xbb\xbf'), 'BOM : la première variable serait illisible')
        exemple = brut.decode('utf-8')
        lues = set()
        for dossier in ('config', 'authentification', 'juridique', 'documents'):
            for f in (RACINE / dossier).rglob('*.py'):
                if not f.name.startswith('tests'):
                    lues |= set(re.findall(r"(?:config|environ\.get|getenv)\(\s*'([A-Z_]+)'", f.read_text(encoding='utf-8')))
        self.assertIn('GROQ_API_KEY', lues)
        manquantes = [v for v in sorted(lues) if not re.search(rf'^#? ?{v}\b', exemple, re.M)]
        self.assertEqual(manquantes, [])
        for secret in ('SECRET_KEY', 'DB_PASSWORD', 'GROQ_API_KEY', 'BREVO_API_KEY', 'DJANGO_SUPERUSER_PASSWORD'):
            self.assertRegex(exemple, rf'(?m)^#? ?{secret}=\s*(#.*)?$')

    def test_mode_d_emploi_a_jour(self):
        texte = lire('DEPLOIEMENT.md')
        for mot in ('Neon', 'ci.yml', 'Rollback', '.env.example'):
            self.assertIn(mot, texte)
        self.assertNotIn('fasox-ia-db', texte)
