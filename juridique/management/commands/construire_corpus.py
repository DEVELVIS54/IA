"""Construit corpus/corpus.json.gz à partir des textes relus (corpus/textes/*.txt).

À lancer sur un PC, jamais à l'hébergement (quelques minutes de calcul). Un passage = un article,
ou un morceau d'article s'il est long. Mettre à jour une loi : voir DEPLOIEMENT.md.
"""
import base64
import gzip
import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from django.conf import settings
from django.core.management.base import BaseCommand

from juridique.services.embedding_service import MODELE, get_model

CORPUS = Path(settings.BASE_DIR) / 'corpus'

# (fichier, titre lu par l'IA, catégorie). Le nom du fichier identifie le texte en base : pour une
# nouvelle version, créer un nouveau nom et retirer l'ancien dans services/statuts_textes.py.
TEXTES = [
    ('corpus/textes/constitution-2024.txt',
     'Constitution du 2 juin 1991, consolidée en octobre 2024', 'constitution'),
    ('corpus/textes/penal-2018.txt',
     'Code pénal, loi 025-2018/AN modifiée par la loi 044-2019/AN', 'code_penal'),
    ('corpus/textes/procedure-penale-2025.txt',
     'Code de procédure pénale, loi 009-2025/ALT du 12 juin 2025', 'code_penal'),
    ('corpus/textes/famille-2025.txt',
     'Code des personnes et de la famille, loi 012-2025/ALT du 1er septembre 2025', 'code_famille'),
    ('corpus/textes/travail-2026.txt',
     'Code du travail, loi 013-2026/ALP du 6 mai 2026', 'code_travail'),
    ('corpus/textes/impots-2026.txt', 'Code général des impôts, édition 2026', 'impots'),
]
CIVIL = 'documents_juridiques/CODE CIVIL DU BURKINA FASO.pdf'  # inchangé : repris de l'ancien fichier

MOTS_MAX = 250      # taille d'un passage
MOTS_FENETRE = 80   # le modèle ne lit que 128 tokens, soit environ 90 mots


def lire_articles(texte: str) -> list:
    """[(numéro, titre de la section, texte)]"""
    articles = []
    for bloc in re.split(r'^### Article ', texte, flags=re.M)[1:]:
        entete, _, corps = bloc.partition('\n')
        numero, _, section = entete.partition(' | ')
        articles.append((numero.strip(), section.strip(), corps.strip()))
    return articles


def decouper(texte: str, maximum: int) -> list:
    """Coupe entre deux lignes, sinon entre deux phrases, sinon entre deux mots."""
    unites = []
    for ligne in texte.split('\n'):
        for phrase in ([ligne] if len(ligne.split()) <= maximum else re.split(r'(?<=[.;:]) ', ligne)):
            mots = phrase.split()
            unites += [' '.join(mots[i:i + maximum]) for i in range(0, len(mots), maximum)]
    morceaux, courant, taille = [], [], 0
    for unite in unites:
        n = len(unite.split())
        if courant and taille + n > maximum:
            morceaux.append('\n'.join(courant))
            courant, taille = [], 0
        courant.append(unite)
        taille += n
    return morceaux + (['\n'.join(courant)] if courant else [])


def passages(texte: str) -> list:
    """[(contenu, fenêtres à encoder)] : chaque passage dit de quel article il vient."""
    resultat = []
    for numero, section, corps in lire_articles(texte):
        parties = decouper(corps, MOTS_MAX)
        for i, partie in enumerate(parties, 1):
            # Le numéro de partie vient en premier : la recherche écarte deux passages qui
            # commencent par les mêmes 100 caractères.
            suite = f' (partie {i} sur {len(parties)})' if len(parties) > 1 else ''
            contenu = f'Article {numero}{suite}' + (f' — {section}' if section else '') + f'\n{partie}'
            sujet = section.split(' > ')[-1][:120]
            fenetres = [f'{sujet}. {f}' if sujet else f for f in decouper(partie, MOTS_FENETRE)]
            resultat.append((contenu, fenetres))
    return resultat


def encoder(modele, listes: list) -> np.ndarray:
    """Un vecteur par passage : la moyenne de ses fenêtres. Sinon la fin d'un article long
    serait ignorée par le modèle."""
    toutes = [f for fenetres in listes for f in fenetres]
    ordre = sorted(range(len(toutes)), key=lambda i: len(toutes[i]))  # tailles proches = plus rapide
    lots = [[toutes[i] for i in ordre[k:k + 32]] for k in range(0, len(ordre), 32)]
    # Le modèle ONNX n'utilise qu'un cœur par appel (réglage de l'hébergement gratuit) : 6 appels à la fois.
    with ThreadPoolExecutor(6) as equipe:
        calcules = np.vstack(list(equipe.map(lambda lot: modele.encode(lot, normalize_embeddings=True), lots)))
    vecteurs = np.empty_like(calcules)
    vecteurs[ordre] = calcules
    resultat, debut = [], 0
    for fenetres in listes:
        v = vecteurs[debut:debut + len(fenetres)].mean(axis=0)
        resultat.append(v / np.linalg.norm(v))
        debut += len(fenetres)
    return np.array(resultat)


def compacter(vecteur) -> str:
    """768 nombres sur 2 octets : fichier cinq fois plus léger, écart négligeable."""
    return base64.b64encode(np.asarray(vecteur, dtype='<f2').tobytes()).decode()


class Command(BaseCommand):
    help = "Construit corpus/corpus.json.gz à partir de corpus/textes/*.txt."

    def handle(self, *args, **opts):
        sortie = CORPUS / 'corpus.json.gz'
        with gzip.open(sortie, 'rt', encoding='utf-8') as f:
            ancien = json.load(f)
        civil = next(d for d in ancien['documents'] if d['fichier'] == CIVIL)
        documents = [{**civil, 'id': 1}]
        chunks = [{**c, 'document_id': 1,
                   'embedding': c['embedding'] if isinstance(c['embedding'], str) else compacter(c['embedding'])}
                  for c in ancien['chunks'] if c['document_id'] == civil['id']]

        modele = get_model()
        for numero, (fichier, titre, categorie) in enumerate(TEXTES, 2):
            liste = passages((Path(settings.BASE_DIR) / fichier).read_text(encoding='utf-8'))
            vecteurs = encoder(modele, [fenetres for _, fenetres in liste])
            documents.append({'id': numero, 'titre': titre, 'categorie': categorie, 'fichier': fichier})
            chunks += [{'document_id': numero, 'contenu': contenu, 'numero_page': i, 'embedding': compacter(v)}
                       for i, ((contenu, _), v) in enumerate(zip(liste, vecteurs))]
            self.stdout.write(f'{titre} : {len(liste)} passages')

        with open(sortie, 'wb') as brut, gzip.GzipFile(fileobj=brut, mode='wb', mtime=0) as f:
            f.write(json.dumps({'modele': MODELE, 'documents': documents, 'chunks': chunks},
                               ensure_ascii=False).encode())
        self.stdout.write(self.style.SUCCESS(f'{len(chunks)} passages, {sortie.stat().st_size / 1e6:.1f} Mo'))
