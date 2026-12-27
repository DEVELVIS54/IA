"""FX-01 : rejoue les attaques permises par les anciennes bibliothèques."""
import subprocess
import sys
import tracemalloc
import bz2
from pathlib import Path

from django.conf import settings
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase

from .outils_tests import tests_rapides

RACINE = Path(settings.BASE_DIR)


def _pdf_piege():
    """PDF de 439 octets dont l'image intégrée n'a pas de fin (CVE-2026-59935)."""
    flux = b'BI /W 1 /H 1 /BPC 8 /CS /G /F /A85 ID abc d'
    objets = [
        b'<</Type/Catalog/Pages 2 0 R>>', b'<</Type/Pages/Kids[3 0 R]/Count 1>>',
        b'<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]/Contents 4 0 R/Resources<<>>>>',
        b'<</Length %d>>stream\n' % len(flux) + flux + b'\nendstream',
    ]
    s, positions = b'%PDF-1.4\n', []
    for i, objet in enumerate(objets, 1):
        positions.append(len(s))
        s += b'%d 0 obj' % i + objet + b'endobj\n'
    debut = len(s)
    s += b'xref\n0 5\n0000000000 65535 f \n' + b''.join(b'%010d 00000 n \n' % p for p in positions)
    return s + b'trailer<</Size 5/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF' % debut


class BibliothequesTests(SimpleTestCase):
    def test_pdf_piege_traite_rapidement(self):
        # Dans un processus à part : une boucle sans fin ne doit pas bloquer la suite de tests.
        # 2 s mesurées dans le processus (critère) ; 20 s pour laisser Python démarrer sur un PC chargé.
        code = ('import io,sys,time,pypdf\n'
                'b=sys.stdin.buffer.read(); t=time.time()\n'
                'try: pypdf.PdfReader(io.BytesIO(b)).pages[0].extract_text()\n'
                'except Exception: pass\n'
                'print(time.time()-t)')
        try:
            r = subprocess.run([sys.executable, '-c', code], input=_pdf_piege(),
                               capture_output=True, timeout=20, check=True)
        except subprocess.TimeoutExpired:
            self.fail('Le PDF piégé bloque encore pypdf.')
        self.assertLess(float(r.stdout), 2)

    def test_versions_toutes_fixees_et_fichiers_lisibles(self):
        for nom in ('requirements-render.txt', 'requirements.txt'):
            contenu = (RACINE / nom).read_bytes()
            self.assertFalse(contenu.startswith((b'\xff\xfe', b'\xef\xbb\xbf')), nom)
            for ligne in contenu.decode('utf-8').splitlines():
                ligne = ligne.split('#')[0].strip()
                if ligne and not ligne.startswith('-r '):
                    self.assertRegex(ligne, r'^[\w.-]+==[\w.]+$', nom)
        lignes = [l for l in (RACINE / 'requirements.txt').read_text(encoding='utf-8').splitlines()
                  if l and not l.startswith('#')]
        self.assertEqual(lignes[0], '-r requirements-render.txt')


@tests_rapides
class DockerfileTests(SimpleTestCase):
    def test_les_deux_listes_sont_copiees_avant_l_installation(self):
        # requirements.txt commence par « -r requirements-render.txt » : pip a besoin des deux.
        avant = (RACINE / 'Dockerfile').read_text(encoding='utf-8').split('pip install -r')[0]
        self.assertRegex(avant, r'COPY requirements\.txt requirements-render\.txt')


class BombeDecompressionTests(TestCase):
    def test_petite_requete_ne_gonfle_pas_en_memoire(self):
        cache.clear()
        # Moins de 100 octets qui en deviennent 20 millions si le serveur accepte ce « charset ».
        corps = bz2.compress(b'{"email":"a@b.c","password":"' + b'x' * 20_000_000 + b'"}')
        self.assertLess(len(corps), 200)
        tracemalloc.start()
        try:
            r = self.client.generic('POST', '/api/auth/connexion/', corps,
                                    content_type='application/json; charset=bz2_codec')
            pic = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertEqual(r.status_code, 400)
        self.assertLess(pic, 10_000_000)
