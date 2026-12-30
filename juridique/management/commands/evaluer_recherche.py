"""Mesure la recherche : pour chaque question, le bon article fait-il partie des passages envoyés à l'IA ?

    python manage.py evaluer_recherche            (base chargée avec charger_corpus)

Aucun appel à l'IA. À lancer avant et après un changement de modèle, de découpage ou de réglage.
Les questions ont été écrites, et les articles attendus relevés dans les lois, avant toute mesure.
"""
from django.core.management.base import BaseCommand

from juridique.services.rag_service import RAGService

# (question, texte de loi, articles qui répondent)
QUESTIONS = [
    ("Quelle est la peine pour un vol simple ?", 'penal', '611-2'),
    ("On m'a arnaqué avec une fausse identité, que risque l'escroc ?", 'penal', '613-1 613-2'),
    ("Que dit la loi sur l'excision ?", 'penal', '513-7 513-8 513-9'),
    ("Quelle différence entre un meurtre et un assassinat ?", 'penal', '512-11'),
    ("Que risque un violeur ?", 'penal', '533-10 533-11 533-12'),
    ("Est-ce que j'ai le droit de me défendre si on m'attaque ?", 'penal', '132-2'),
    ("Mon mari a quitté la maison et ne donne plus d'argent pour les enfants", 'penal famille',
     '531-12 531-13 531-14'),
    ("Je risque quoi si je publie une fausse information sur une attaque terroriste ?", 'penal', '312-13 312-15'),
    ("Mon mari a épousé une autre femme alors que notre mariage est monogamique", 'penal famille', '531-5 221-7'),
    ("Combien de temps peut durer une garde à vue ?", 'procedure', '251-22 252-4'),
    ("Quelle est la durée maximale de la détention provisoire ?", 'procedure', '261-90 261-91'),
    ("Qu'est-ce que la médiation pénale ?", 'procedure', '242-16 242-19'),
    ("Comment obtenir mon casier judiciaire ?", 'procedure', '624-10 624-12'),
    ("Est-ce que le Burkina peut extrader quelqu'un ?", 'procedure', '519-1 519-2 519-3 518-1'),
    ("À quel âge peut-on se marier ?", 'famille', '221-1'),
    ("Comment divorcer si on est tous les deux d'accord ?", 'famille', '241-1 241-2 241-3 241-4 240-1'),
    ("Combien de temps j'ai pour déclarer la naissance de mon bébé ?", 'famille', '144-1'),
    ("Comment écrire un testament à la main ?", 'famille', '2103-2 2103-3'),
    ("Qui a l'autorité parentale après une séparation ?", 'famille', '263-8 263-9'),
    ("Mon enfant est né d'une mère burkinabè, a-t-il la nationalité ?", 'famille', '152-1'),
    ("Quel est le préavis en cas de licenciement ?", 'travail', '75 76'),
    ("Mon patron m'a viré sans raison", 'travail', '80 82 85 86'),
    ("Combien de jours de congé payé par mois de travail ?", 'travail', '180'),
    ("Quelle est la durée du congé de maternité ?", 'travail', '169'),
    ("Combien d'heures par semaine doit-on travailler ?", 'travail', '154'),
    ("Combien de fois peut-on renouveler un CDD ?", 'travail', '59'),
    ("À partir de quel âge un enfant peut-il travailler ?", 'travail', '175'),
    ("Peut-on me licencier parce que j'ai fait grève ?", 'travail', '401'),
    ("Mon employeur refuse de me donner un certificat de travail", 'travail', '123'),
    ("Mon chef me harcèle sexuellement au bureau", 'travail', '46 45'),
    ("Quel est le taux de la TVA ?", 'impots', '317'),
    ("Quel est le taux de l'impôt sur les sociétés ?", 'impots', '87'),
    ("Combien de mandats peut faire le Président du Faso ?", 'constitution', '37'),
    ("Quelle est la langue officielle du Burkina Faso ?", 'constitution', '35'),
]

# Écrites avant les réglages de la recherche et jamais utilisées pour les choisir : si seule la
# première série progresse, le réglage est taillé pour elle et ne vaut rien.
CONTROLE = [
    ("Mes parents veulent me marier de force", 'penal', '531-4'),
    ("L'avortement est-il autorisé ?", 'penal', '513-10 513-11 513-12 513-13 513-14 513-15'),
    ("On accuse ma tante d'être une sorcière", 'penal', '513-6 514-1 514-2 514-3'),
    ("À partir de quel âge est-on responsable pénalement ?", 'penal', '131-1 132-7'),
    ("Quelqu'un m'a insulté en public", 'penal', '524-2 524-6'),
    ("À quelle heure la police peut-elle fouiller ma maison ?", 'procedure', '251-7'),
    ("Comment porter plainte devant le juge d'instruction ?", 'procedure', '261-10'),
    ("Comment effacer une condamnation après plusieurs années ?", 'procedure', '623-2 623-3'),
    ("Qu'est-ce qu'un mandat d'amener ?", 'procedure', '261-70'),
    ("Quel âge faut-il avoir pour adopter un enfant ?", 'famille', '262-2 262-4'),
    ("Comment changer de nom de famille ?", 'famille', '131-15'),
    ("Quelle part d'héritage revient au conjoint survivant ?", 'famille', '293-19 293-20 293-21'),
    ("Peut-on reconnaître un enfant après sa mort ?", 'famille', '261-13'),
    ("Qu'est-ce qu'un contrat d'apprentissage ?", 'travail', '14 15'),
    ("Le travail de nuit des enfants est-il interdit ?", 'travail', '177'),
    ("Pour combien de temps sont élus les délégués du personnel ?", 'travail', '324'),
    ("Combien de temps ai-je pour réclamer après une rupture irrégulière de mon contrat ?", 'travail', '89'),
    ("Puis-je démissionner de mon travail ?", 'travail', '75 80 83'),
    ("Comment est calculé l'impôt sur mon salaire ?", 'impots', '112 113'),
    ("Je loue une maison, quel impôt dois-je payer sur les loyers ?", 'impots', '120 121 125 126'),
    ("Qui doit payer la taxe sur les véhicules ?", 'impots', '295-1 295-2'),
    ("Quel âge faut-il pour être candidat à la présidence ?", 'constitution', '38'),
    ("La torture est-elle interdite ?", 'constitution', '2'),
    ("La propriété privée est-elle protégée ?", 'constitution', '15'),
    ("Les citoyens ont-ils le droit de faire grève ?", 'constitution travail', '22 400 401'),
]


class Command(BaseCommand):
    help = "Mesure si la recherche trouve les bons articles."

    def handle(self, *args, **opts):
        rag = RAGService()
        self.mesurer(rag, 'Questions de réglage', QUESTIONS)
        self.mesurer(rag, 'Questions de contrôle', CONTROLE)

    def mesurer(self, rag, nom, questions):
        trouves, inverses = 0, 0.0
        for question, textes, attendus in questions:
            envoyes = rag._reranker_chunks(rag._chercher_contexte(question))
            rang = next((i for i, c in enumerate(envoyes, 1)
                         if any(f'/{t}' in c.document.fichier.name for t in textes.split())
                         and c.contenu.split()[1] in attendus.split()), None)
            trouves += rang is not None
            inverses += 1 / rang if rang else 0
            if rang is None:
                vus = ', '.join(f"{c.document.fichier.name.split('/')[-1][:7]} {c.contenu.split()[1]}" for c in envoyes)
                self.stdout.write(f'ABSENT  {question}  → {vus}')
        n = len(questions)
        self.stdout.write(self.style.SUCCESS(
            f'{nom} : {trouves} sur {n} reçoivent le bon article (rang réciproque moyen {inverses / n:.2f})'))
