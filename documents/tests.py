import io
import shutil
import tempfile

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from pypdf import PdfWriter
from rest_framework.test import APIClient

from .serializers import DocumentUploadSerializer

User = get_user_model()
MEDIA_TEMP = tempfile.mkdtemp()


def _pdf(chiffre=False):
    ecrivain = PdfWriter()
    ecrivain.add_blank_page(width=200, height=200)
    if chiffre:
        ecrivain.encrypt('secret')
    tampon = io.BytesIO()
    ecrivain.write(tampon)
    return tampon.getvalue()


@override_settings(MEDIA_ROOT=MEDIA_TEMP,
                   CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class EnvoiDocumentTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA_TEMP, ignore_errors=True)

    def setUp(self):
        cache.clear()
        self.api = APIClient()
        self.api.force_authenticate(User.objects.create_user(username='u', email='u@example.com', password='x'))

    def test_envoi_trop_gros_refuse_avant_reception(self):
        r = self.api.post('/api/documents/upload/', {}, CONTENT_LENGTH=str(50 * 1024 * 1024))
        self.assertEqual(r.status_code, 413)

    def test_extension_en_majuscules_acceptee(self):
        s = DocumentUploadSerializer(data={'fichier': SimpleUploadedFile('CONTRAT.PDF', _pdf())})
        self.assertTrue(s.is_valid(), s.errors)

    def test_faux_pdf_refuse(self):
        faux = SimpleUploadedFile('virus.pdf', b'MZ\x90\x00 pas un pdf')
        r = self.api.post('/api/documents/upload/', {'fichier': faux}, format='multipart')
        self.assertEqual(r.status_code, 400)

    def test_pdf_protege_par_mot_de_passe_refuse_proprement(self):
        r = self.api.post('/api/documents/upload/',
                          {'fichier': SimpleUploadedFile('protege.pdf', _pdf(chiffre=True))},
                          format='multipart')
        self.assertEqual(r.status_code, 422)
        self.assertIn('mot de passe', r.data['erreur'])
