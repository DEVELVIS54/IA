import logging
import re
from unittest import mock

from django.contrib.admin.models import LogEntry
from django.contrib.contenttypes.models import ContentType
from django.test import TestCase, override_settings

from config.outils_tests import connecter_admin

from .models import Conversation, DocumentJuridique, FeedbackMessage, LogEchecRAG, Message
from .outils_tests import LOCMEM, User
from .services import embedding_service

SECRET = 'Mon mari me frappe, que faire ?'
PAGE = '/gestion/'


# SECURE_SSL_REDIRECT : les pages doivent répondre 200 même avec les réglages de production.
@override_settings(CACHES=LOCMEM, SECURE_SSL_REDIRECT=False)
class TableauDeBordTests(TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.chef = User.objects.create_superuser(username='chef', email='chef@example.com', password='x')
        self.awa = User.objects.create_user(username='awa', email='awa@example.com', password='x')
        self.conversation = Conversation.objects.create(utilisateur=self.awa, titre=SECRET)
        Message.objects.create(conversation=self.conversation, role='user', contenu=SECRET)
        connecter_admin(self.client, self.chef)

    def test_sans_le_code_du_telephone_rien_n_est_visible(self):
        autre_navigateur = self.client_class()
        autre_navigateur.force_login(self.chef)  # mot de passe seul, sans le code
        r = autre_navigateur.get(PAGE)
        self.assertEqual(r.status_code, 302)
        self.assertNotIn(SECRET, r.content.decode())

    def page(self):
        return self.client.get(PAGE).content.decode()

    def test_question_absente_de_la_page(self):
        self.assertNotIn(SECRET, self.page())

    def test_suppression_ne_recopie_ni_le_titre_ni_l_email(self):
        r = self.client.post(f'{PAGE}conversations/{self.conversation.pk}/supprimer/', follow=True)
        self.assertFalse(Conversation.objects.exists())
        self.assertNotIn(SECRET, r.content.decode())
        entree = LogEntry.objects.get()
        self.assertNotIn('mari', entree.object_repr + entree.change_message)
        self.assertNotIn('awa@', entree.object_repr + entree.change_message)

    def test_suppression_dans_l_admin_django(self):
        self.client.post(f'/admin/juridique/conversation/{self.conversation.pk}/delete/', {'post': 'yes'})
        self.assertFalse(Conversation.objects.exists())
        self.assertNotIn('mari', LogEntry.objects.get().object_repr)

    def test_anciennes_entrees_du_journal_masquees(self):
        LogEntry.objects.create(
            user=self.chef, content_type=ContentType.objects.get_for_model(Conversation), object_id='7',
            object_repr=f'awa@example.com - {SECRET}', action_flag=3, change_message='Conversation supprimée.')
        self.assertNotIn(SECRET, self.page())
        self.assertIn('n° 7', self.page())

    def test_questions_sans_reponse_visibles_sans_email(self):
        LogEchecRAG.objects.create(question='Question sans loi ?', utilisateur=self.awa, score_max=0.2)
        reponse = Message.objects.create(conversation=self.conversation, role='assistant', contenu='Réponse ratée')
        FeedbackMessage.objects.create(message=reponse, utilisateur=self.awa, vote='negatif')
        User.objects.filter(pk=self.awa.pk).update(email='temoin@example.com')
        page = self.page()
        self.assertIn('Question sans loi ?', page)
        self.assertIn('Réponse ratée', page)
        apres = page[page.index('Questions sans bonne réponse (récentes)'):]
        self.assertNotIn('temoin@example.com', apres)
        self.assertIn("sans nom d'utilisateur", page)

    def test_indexer_un_fichier_absent(self):
        document = DocumentJuridique.objects.create(titre='Perdu', categorie='uemoa', fichier='perdu.pdf')
        mock.patch.object(embedding_service, 'get_model').start()  # pas de vrai modèle
        self.addCleanup(mock.patch.stopall)
        reponses = [
            self.client.post(f'{PAGE}documents/{document.pk}/indexer/', follow=True),
            self.client.post('/admin/juridique/documentjuridique/', {
                'action': 'indexer_documents', '_selected_action': [document.pk]}, follow=True),
        ]
        for r in reponses:
            texte = r.content.decode()
            self.assertEqual(r.status_code, 200)
            self.assertIn('Perdu', texte)
            self.assertIn('plus sur le serveur', texte)
            self.assertNotIn('Errno', texte)
            self.assertNotIn('media', texte.lower())

    def test_boutons_distincts_et_confirmation(self):
        page = self.page()
        self.assertIn('aria-label="Désactiver awa@example.com"', page)
        noms = re.findall(r'<button[^>]*aria-label="([^"]+)"', page)
        self.assertEqual(len(noms), page.count('<button'))
        self.assertEqual(len(set(noms)), len(noms))
        self.assertIn("confirm('Désactiver ce compte", page)
