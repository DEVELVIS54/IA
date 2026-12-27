import json
import logging

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from .models import Conversation, FeedbackMessage, Message
from .outils_tests import IATestCase, User, morceau, reponse_ia
from .services.rag_service import REPONSE_INTERROMPUE

QUESTION = "Quel est le taux de la TVA au Burkina ?"


def lire_flux(reponse):
    """Liste des objets JSON reçus dans le flux, comme dans les applications."""
    texte = b''.join(reponse.streaming_content).decode()
    return [json.loads(bloc[6:]) for bloc in texte.split('\n\n') if bloc]


def fermer(reponse):
    """Ce que fait gunicorn quand l'utilisateur quitte la page.

    On ferme l'itérateur du client de test, qui appelle reponse.close() lui-même sans couper
    la connexion à la base du test.
    """
    reponse._iterator.close()


class QuestionTestCase(IATestCase):
    def setUp(self):
        super().setUp()
        logging.disable(logging.CRITICAL)  # les pannes simulées écrivent de longues traces
        self.addCleanup(logging.disable, logging.NOTSET)
        self.api = APIClient()
        self.api.force_authenticate(self.user)

    def ask(self, question=QUESTION, **corps):
        return self.api.post('/api/ask/', {'question': question, **corps}, format='json')

    def flux(self, question=QUESTION, **corps):
        return self.api.post('/api/ask/stream/', {'question': question, **corps}, format='json')

    def contenus(self):
        return list(Message.objects.order_by('id').values_list('role', 'contenu'))


class QuestionJamaisPerdueTests(QuestionTestCase):
    def test_flux_normal(self):
        self.create.return_value = [morceau('18'), morceau(' %')]
        evenements = lire_flux(self.flux())
        conversation = Conversation.objects.get()
        self.assertEqual(evenements, [
            {'ping': True}, {'text': '18'}, {'text': ' %'},
            {'done': True, 'conversation_id': conversation.id}])
        self.assertEqual(self.contenus(), [('user', QUESTION), ('assistant', '18 %')])

    def test_site_web_trois_essais_pendant_une_panne(self):
        """Le site retient la conversation donnée par « done » et réessaie dedans."""
        self.create.side_effect = RuntimeError('panne')
        numero = None
        for _ in range(3):
            evenements = lire_flux(self.flux(**({'conversation_id': numero} if numero else {})))
            self.assertIn('erreur', evenements[-1])
            numero = next(e for e in evenements if e.get('done'))['conversation_id']
        self.assertEqual(Conversation.objects.count(), 1)
        self.assertEqual(self.contenus(), [('user', QUESTION)])

    def test_mobile_flux_puis_ask_pendant_une_panne(self):
        """Le mobile ne retient rien : après le flux, il renvoie la question à /ask/."""
        self.create.side_effect = RuntimeError('panne')
        for _ in range(3):
            lire_flux(self.flux(conversation_id=None))
            reponse = self.ask(conversation_id=None)
            self.assertEqual(reponse.status_code, 503)
            self.assertEqual(reponse.data['conversation_id'], Conversation.objects.get().id)
        self.assertEqual(self.contenus(), [('user', QUESTION)])

    def test_reessai_reussi_ne_pose_la_question_qu_une_fois(self):
        self.create.side_effect = RuntimeError('panne')
        self.ask()
        self.create.side_effect = None
        self.assertEqual(self.ask().status_code, 200)
        self.assertEqual(self.envoye().count(QUESTION), 1)
        self.assertEqual([role for role, _ in self.contenus()], ['user', 'assistant'])

    def test_question_repondue_puis_reposee_ouvre_une_nouvelle_conversation(self):
        self.ask()
        self.ask()
        self.assertEqual(Conversation.objects.count(), 2)

    def test_question_en_attente_d_un_autre_utilisateur_non_reprise(self):
        autre = User.objects.create_user(username='b', email='b@example.com', password='x')
        privee = Conversation.objects.create(utilisateur=autre, titre=QUESTION)
        Message.objects.create(conversation=privee, role='user', contenu=QUESTION)
        self.assertNotEqual(self.ask().data['conversation_id'], privee.id)

    def test_utilisateur_parti_au_milieu(self):
        self.create.return_value = (morceau(t) for t in ('Le taux', ' est', ' de 18 %'))
        reponse = self.flux()
        lecture = iter(reponse.streaming_content)
        for _ in range(3):  # ping et deux morceaux
            next(lecture)
        fermer(reponse)
        self.assertEqual(self.contenus(), [
            ('user', QUESTION), ('assistant', 'Le taux est' + REPONSE_INTERROMPUE)])

    def test_panne_au_milieu_du_flux(self):
        def coupe():
            yield morceau('Le taux')
            raise RuntimeError('coupure')
        self.create.return_value = coupe()
        evenements = lire_flux(self.flux())
        self.assertEqual([list(e)[0] for e in evenements], ['ping', 'text', 'done', 'erreur'])
        self.assertEqual(self.contenus()[1], ('assistant', 'Le taux' + REPONSE_INTERROMPUE))

    def test_reponse_vide_traitee_comme_une_panne(self):
        for vide in (None, '', '  '):
            self.create.return_value = reponse_ia(vide)
            self.assertEqual(self.ask().status_code, 503)
            self.create.return_value = [morceau(vide)]
            self.assertIn('erreur', lire_flux(self.flux())[-1])
        self.assertEqual(self.contenus(), [('user', QUESTION)])
        # Et surtout : jamais mise en cache.
        self.create.return_value = reponse_ia('18 %')
        self.assertEqual(self.ask().data['reponse'], '18 %')

    def test_morceau_sans_choix_ignore(self):
        technique = morceau('')
        technique.choices = []
        self.create.return_value = [morceau('18 %'), technique]
        self.assertTrue(lire_flux(self.flux())[-1].get('done'))

    def test_conversation_active_remonte_en_tete(self):
        ancienne = Conversation.objects.create(utilisateur=self.user, titre='A')
        Conversation.objects.create(utilisateur=self.user, titre='B')
        Conversation.objects.update(updated_at=timezone.now() - timezone.timedelta(days=30))
        self.ask(conversation_id=ancienne.id)
        self.assertEqual(self.api.get('/api/conversations/').data[0]['id'], ancienne.id)

    def test_conversation_supprimee_pendant_la_reponse(self):
        def supprime():
            yield morceau('18')
            Conversation.objects.all().delete()
            yield morceau(' %')
        self.create.return_value = supprime()
        self.assertTrue(lire_flux(self.flux())[-1].get('done'))
        self.assertEqual(Message.objects.count(), 0)


class DemandeMalFormeeTests(QuestionTestCase):
    def poster(self, adresse, corps):
        return self.api.post(adresse, corps, format='json')

    def test_identifiant_ou_corps_invalide(self):
        for adresse in ('/api/ask/', '/api/ask/stream/'):
            for numero in ('abc', [1], {}, [], True, False, 1.5, '²', '-1'):
                with self.subTest(adresse=adresse, numero=numero):
                    r = self.poster(adresse, {'question': QUESTION, 'conversation_id': numero})
                    self.assertEqual(r.status_code, 400)
                    self.assertIn('erreur', r.data)
            for corps in ([], [{'question': QUESTION}], 'texte', 12):
                with self.subTest(adresse=adresse, corps=corps):
                    self.assertEqual(self.poster(adresse, corps).status_code, 400)
        self.assertFalse(Conversation.objects.exists())

    def test_identifiant_accepte_en_nombre_ou_en_texte(self):
        conversation = Conversation.objects.create(utilisateur=self.user)
        for numero in (conversation.id, str(conversation.id)):
            r = self.ask(f'Question {numero!r} ?', conversation_id=numero)
            self.assertEqual((r.status_code, r.data['conversation_id']), (200, conversation.id))

    def test_absence_d_identifiant_ouvre_une_conversation(self):
        # L'application mobile envoie null.
        self.assertEqual(self.ask(conversation_id=None).status_code, 200)

    def test_identifiant_inconnu_ou_enorme(self):
        for numero in (0, 999999, 10 ** 30):
            self.assertEqual(self.ask(conversation_id=numero).status_code, 404)

    def test_caracteres_non_enregistrables_retires(self):
        # json.dumps écrit \\u0000 et \\ud83d, comme le ferait un client.
        corps = json.dumps({'question': 'Quel\x00 est le \ud83d taux ?'})
        r = self.api.post('/api/ask/', corps, content_type='application/json')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Message.objects.first().contenu, 'Quel est le  taux ?')
        self.assertEqual(self.ask('\x00').status_code, 400)

    def test_avis_mal_forme(self):
        self.ask()
        adresse = f"/api/messages/{Message.objects.get(role='assistant').id}/feedback/"
        self.assertEqual(self.poster(adresse, [1]).status_code, 400)
        self.assertEqual(self.poster(adresse, {'vote': 'positif', 'commentaire': 'a\x00b'}).status_code, 200)


class OuvrirUneConversationTests(QuestionTestCase):
    def conversation(self, nombre):
        conversation = Conversation.objects.create(utilisateur=self.user)
        messages = Message.objects.bulk_create(
            Message(conversation=conversation, role=('user', 'assistant')[i % 2], contenu=f'm{i}')
            for i in range(nombre))
        FeedbackMessage.objects.create(message=messages[1], utilisateur=self.user, vote='positif')
        return conversation

    def requetes(self, nombre):
        adresse = f'/api/conversations/{self.conversation(nombre).id}/messages/'
        self.api.get(adresse)
        with CaptureQueriesContext(connection) as requetes:
            messages = self.api.get(adresse).data
        self.assertEqual([m['contenu'] for m in messages], [f'm{i}' for i in range(nombre)])
        self.assertEqual([m['feedback'] for m in messages[:3]], [None, 'positif', None])
        return len(requetes)

    def test_autant_de_requetes_pour_10_et_50_messages(self):
        self.assertEqual(self.requetes(10), self.requetes(50))
