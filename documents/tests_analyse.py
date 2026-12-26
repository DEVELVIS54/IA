import io
import logging
import shutil
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from rest_framework.test import APIClient

from juridique.outils_tests import IATestCase

from .models import DocumentUtilisateur

MEDIA_TEMP = tempfile.mkdtemp()
REFUS = (403, 429)  # 429 avec config/erreurs.py (ticket FX-07)


def pdf(*pages):
    """PDF lisible contenant le texte donné sur chaque page."""
    ecrivain = PdfWriter()
    for texte in pages:
        page = ecrivain.add_blank_page(width=600, height=800)
        police = DictionaryObject({
            NameObject('/Type'): NameObject('/Font'), NameObject('/Subtype'): NameObject('/Type1'),
            NameObject('/BaseFont'): NameObject('/Helvetica'),
            NameObject('/Encoding'): NameObject('/WinAnsiEncoding')})
        page[NameObject('/Resources')] = DictionaryObject(
            {NameObject('/Font'): DictionaryObject({NameObject('/F1'): police})})
        flux = DecodedStreamObject()
        flux.set_data(b'BT /F1 12 Tf 10 700 Td (' + texte.encode('cp1252') + b') Tj ET')
        page[NameObject('/Contents')] = ecrivain._add_object(flux)
    tampon = io.BytesIO()
    ecrivain.write(tampon)
    return tampon.getvalue()


@override_settings(MEDIA_ROOT=MEDIA_TEMP)
class AnalyseTestCase(IATestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA_TEMP, ignore_errors=True)

    def setUp(self):
        super().setUp()
        logging.disable(logging.CRITICAL)  # les pannes simulées écrivent de longues traces
        self.addCleanup(logging.disable, logging.NOTSET)
        self.api = APIClient()
        self.api.force_authenticate(self.user)

    def envoyer(self, contenu=None, nom='bail.pdf'):
        contenu = pdf('Bail du logement') if contenu is None else contenu
        return self.api.post('/api/documents/upload/',
                             {'fichier': SimpleUploadedFile(nom, contenu)}, format='multipart')


class QuotaAnalysesTests(AnalyseTestCase):
    def test_dix_analyses_par_heure(self):
        for _ in range(10):
            self.assertEqual(self.envoyer().status_code, 200)
        self.assertIn(self.envoyer().status_code, REFUS)
        self.assertEqual(self.create.call_count, 10)
        self.assertEqual(DocumentUtilisateur.objects.count(), 10)

    def test_fichiers_refuses_non_decomptes_mais_limites(self):
        for _ in range(12):
            self.assertEqual(self.envoyer(b'texte', 'lettre.txt').status_code, 400)
        self.assertEqual(self.envoyer().status_code, 200)
        for _ in range(27):
            self.assertEqual(self.envoyer(b'texte', 'lettre.txt').status_code, 400)
        self.assertIn(self.envoyer(b'texte', 'lettre.txt').status_code, REFUS)  # le 41e envoi
