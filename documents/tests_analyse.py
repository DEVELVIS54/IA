import io
import logging
import os
import shutil
import tempfile
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from rest_framework.test import APIClient

from juridique.models import Conversation
from juridique.outils_tests import IATestCase, reponse_ia
from juridique.services.rag_service import ENVOI_MAX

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

    def test_panne_de_l_ia_non_decomptee(self):
        self.create.side_effect = RuntimeError('panne')
        for _ in range(12):
            self.assertEqual(self.envoyer().status_code, 503)
        self.create.side_effect = None
        self.assertEqual(self.envoyer().status_code, 200)

    def test_analyse_vide_decomptee(self):
        self.create.return_value = reponse_ia('')  # l'IA a travaillé : l'essai a coûté
        for _ in range(10):
            self.assertEqual(self.envoyer().status_code, 503)
        self.assertIn(self.envoyer().status_code, REFUS)

    def test_fichiers_refuses_non_decomptes_mais_limites(self):
        for _ in range(12):
            self.assertEqual(self.envoyer(b'texte', 'lettre.txt').status_code, 400)
        self.assertEqual(self.envoyer().status_code, 200)
        for _ in range(27):
            self.assertEqual(self.envoyer(b'texte', 'lettre.txt').status_code, 400)
        self.assertIn(self.envoyer(b'texte', 'lettre.txt').status_code, REFUS)  # le 41e envoi


class DireLaVeriteTests(AnalyseTestCase):
    def test_analyse_reussie(self):
        self.create.return_value = reponse_ia('Rapport.')
        reponse = self.envoyer()
        self.assertEqual(reponse.status_code, 200)
        self.assertEqual(reponse.data['resultat_analyse'], 'Rapport.')
        self.assertEqual((reponse.data['pages_total'], reponse.data['analyse_partielle']), (1, False))
        messages = Conversation.objects.get(id=reponse.data['conversation_id']).messages.order_by('id')
        self.assertIn('Bail du logement', messages[0].contenu)
        self.assertEqual(messages[1].contenu, 'Rapport.')

    def test_pdf_abime(self):
        for contenu in (pdf('Bail du logement')[:400], b'%PDF-1.4 n importe quoi'):
            reponse = self.envoyer(contenu)
            self.assertEqual(reponse.status_code, 422)
            self.assertIn('Ce PDF est abîmé ou illisible', reponse.data['erreur'])
        self.create.assert_not_called()

    def test_message_technique_jamais_affiche(self):
        with mock.patch('documents.views.PdfReader', side_effect=ValueError('invalid literal for int()')):
            reponse = self.envoyer()
        self.assertEqual(reponse.status_code, 422)
        self.assertNotIn('invalid literal', str(reponse.data))
        self.assertNotIn('invalid literal', DocumentUtilisateur.objects.get().resultat_analyse)

    def test_pdf_sans_texte(self):
        reponse = self.envoyer(pdf(''))
        self.assertEqual(reponse.status_code, 422)
        self.assertIn('scanné', reponse.data['erreur'])

    def test_caracteres_refuses_par_la_base_retires(self):
        with mock.patch('pypdf.PageObject.extract_text', return_value='Loyer\x00\ud83d 75000 F'):
            self.assertEqual(self.envoyer().status_code, 200)
        self.assertIn('Loyer 75000 F', DocumentUtilisateur.objects.get().texte_extrait)

    def test_panne_ou_reponse_vide_sans_conversation(self):
        for effet in (RuntimeError('panne'), [reponse_ia(None)], [reponse_ia('  ')]):
            self.create.side_effect = effet
            reponse = self.envoyer()
            self.assertEqual(reponse.status_code, 503)
            self.assertIn('Réessayez dans un instant', reponse.data['erreur'])
        self.assertFalse(Conversation.objects.exists())
        self.assertEqual(set(DocumentUtilisateur.objects.values_list('statut', flat=True)), {'erreur'})

    def test_coupure_pendant_l_enregistrement(self):
        """Conversation, messages et document : ensemble ou pas du tout."""
        with mock.patch('documents.views.Message.objects.create', side_effect=[None, RuntimeError('coupure')]):
            self.assertEqual(self.envoyer().status_code, 503)
        self.assertFalse(Conversation.objects.exists())
        self.assertEqual(DocumentUtilisateur.objects.get().statut, 'erreur')

    def test_soixante_pages_avertissement_en_tete(self):
        for i in range(8):
            self.texte_de_loi(contenu=f'Article {i} ' + 'mot ' * 1200)
        for pages in (['page courte'] * 60, ['clause ' * 300] * 60):
            reponse = self.envoyer(pdf(*pages))
            self.assertTrue(reponse.data['resultat_analyse'].startswith('⚠️ **Document long'))
            self.assertIn('Sur 60 page(s)', reponse.data['resultat_analyse'])
            self.assertEqual((reponse.data['pages_total'], reponse.data['analyse_partielle']), (60, True))
            self.assertIn('à 60 non fournies', self.envoye())
            self.assertLessEqual(len(self.envoye()), ENVOI_MAX)

    @override_settings(GROQ_MODEL='openai/gpt-oss-120b', GROQ_REASONING_EFFORT='low')
    def test_reflexion_reduite_comme_dans_le_chat(self):
        self.envoyer()
        self.assertEqual(self.create.call_args.kwargs.get('reasoning_effort'), 'low')


class DocumentsGardesTests(AnalyseTestCase):
    def test_aucun_fichier_garde(self):
        self.envoyer()
        self.envoyer(b'%PDF-1.4 abime')
        with self.settings(FILE_UPLOAD_MAX_MEMORY_SIZE=0):  # envoi écrit dans un fichier temporaire
            self.assertEqual(self.envoyer().status_code, 200)
        self.assertEqual([f for _, _, fichiers in os.walk(MEDIA_TEMP) for f in fichiers], [])
        self.assertEqual(DocumentUtilisateur.objects.filter(fichier='').count(), 3)

    def test_deux_fichiers_du_meme_nom_deux_conversations(self):
        numeros = [self.envoyer().data['conversation_id'] for _ in range(2)]
        liste = self.api.get('/api/documents/').data
        self.assertEqual([d['conversation_id'] for d in liste], numeros[::-1])
        self.assertEqual(len(set(numeros)), 2)

    def test_ancienne_ligne_avec_fichier_lisible(self):
        ancien = DocumentUtilisateur.objects.create(
            utilisateur=self.user, nom_original='vieux.pdf', fichier='documents_utilisateurs/vieux.pdf')
        self.assertIsNone(self.api.get('/api/documents/').data[0]['conversation_id'])
        ancien.refresh_from_db()
        self.assertEqual(ancien.fichier.name, 'documents_utilisateurs/vieux.pdf')
