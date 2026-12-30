# juridique/services/statuts_textes.py
"""Statut des textes de loi chargés : abrogé, provisoire ou à vérifier.

Un texte remplacé est retiré de la recherche ; un texte utilisé avec une réserve doit le dire.
On reconnaît un texte par son champ `fichier`, car son titre change :
la mention est AJOUTÉE entre parenthèses à la fin du titre, qui reste donc lisible et peut
être retrouvé avec `titre_origine`.

N'écrire ici que des références vérifiées dans un texte officiel. En cas de doute : statut
neutre (« à vérifier »).
"""
from dataclasses import dataclass

from .texte import normaliser


@dataclass(frozen=True)
class Statut:
    mention: str                # ajoutée au titre : lue par l'IA et affichée dans l'administration
    avertissement: str = ''     # ajouté à la réponse si l'IA oublie de prévenir l'utilisateur
    noms: tuple = ()            # façons de citer ce texte (sans accents ni majuscules)
    deja_dit: tuple = ()        # l'IA a prévenu si TOUS ces mots sont dans la réponse
    retire: bool = False        # jamais envoyé à l'IA


STATUTS = {
    # ── Textes utilisés, avec une réserve ──
    'corpus/textes/penal-2018.txt': Statut(
        mention="à vérifier : un nouveau Code pénal a été voté le 20 octobre 2026",
        avertissement="Le Code pénal consulté est celui de 2018, modifié en 2019. Un nouveau Code pénal a été "
                      "voté le 20 octobre 2026 : vérifiez s'il est entré en vigueur, car les peines et les "
                      "numéros d'articles peuvent changer.",
        noms=('code penal',),
        deja_dit=('nouveau code penal', 'octobre 2026'),
    ),
    'corpus/textes/constitution-2024.txt': Statut(
        mention='à vérifier : révisée par la loi 004-2026/ALT du 20 janvier 2026, non incluse',
        avertissement="La Constitution consultée est la version d'octobre 2024. Elle a été révisée le "
                      "20 janvier 2026 (loi 004-2026/ALT) : vérifiez si l'article a changé.",
        noms=('constitution',),
        deja_dit=('janvier 2026',),
    ),
    'corpus/textes/impots-2026.txt': Statut(
        mention='à vérifier : la loi de finances change des règles chaque année',
        avertissement="Le Code des impôts consulté est l'édition 2026. La loi de finances change des taux et "
                      "des règles chaque année : vérifiez-les auprès de la Direction générale des impôts.",
        noms=('code general des impots', 'code des impots', 'cgi'),
        deja_dit=('edition 2026',),
    ),
    # ── Textes remplacés : gardés en base, jamais envoyés à l'IA ──
    'documents_juridiques/Code_Penal.pdf': Statut(
        mention='version de 1996, abrogé par la loi 025-2018/AN', retire=True),
    'documents_juridiques/CODE PROCEDURE PENALE.pdf': Statut(
        mention='ordonnance 68-7 de 1968, abrogé par la loi 040-2019/AN', retire=True),
    'documents_juridiques/Nouveau-Code-de-la-famille.pdf': Statut(
        mention="projet de loi d'août 2025, texte non définitif", retire=True),
    'documents_juridiques/CODE-GENERAL-DES-IMPOTS-2021.pdf': Statut(
        mention='édition 2021, à vérifier', retire=True),
    'documents_juridiques/Constitution_Burkina_Faso.pdf': Statut(
        mention='version de 2012, à vérifier', retire=True),
    'documents_juridiques/22-08-2021-C7-Loi_28-2008AN_du_13_mai_2008_portant_code_du_travail__XL9uNhB.pdf': Statut(
        mention='loi 028-2008/AN, abrogée par la loi 013-2026/ALP', retire=True),
    # Malgré son nom, ce fichier contient 2 pages d'extraits de la loi de 2004.
    'documents_juridiques/Code_du_Travail_2008.pdf': Statut(
        mention='extraits de la loi 033-2004/AN, abrogée par la loi 28-2008/AN', retire=True),
}

FICHIERS_RETIRES = [f for f, s in STATUTS.items() if s.retire]
TITRE_MAX = 300


def statut_de(document):
    return STATUTS.get(document.fichier.name) if document else None


def titre_avec_statut(titre: str, mention: str) -> str:
    """Ajoute la mention au titre. Sans effet si elle y est déjà (la commande est relancée souvent)."""
    suffixe = f' ({mention})'
    if titre.endswith(suffixe):
        return titre
    return titre[:TITRE_MAX - len(suffixe)] + suffixe


def titre_origine(document) -> str:
    """Titre sans la mention ajoutée."""
    statut = statut_de(document)
    return document.titre.removesuffix(f' ({statut.mention})') if statut else document.titre


def appliquer_statuts() -> list:
    """Met à jour les titres en base et retire les textes trompeurs. Renvoie les titres modifiés.

    Ne supprime rien : ni document, ni passage, ni titre d'origine.
    """
    from juridique.models import DocumentJuridique

    modifies = []
    for document in DocumentJuridique.objects.filter(fichier__in=STATUTS):
        statut = statut_de(document)
        titre = titre_avec_statut(document.titre, statut.mention)
        indexe = document.indexe and not statut.retire
        if (titre, indexe) != (document.titre, document.indexe):
            document.titre, document.indexe = titre, indexe
            document.save(update_fields=['titre', 'indexe'])
            modifies.append(titre)
    return modifies


def avertissement(chunks: list, reponse: str) -> str:
    """Phrase à ajouter quand la réponse s'appuie sur un texte périmé sans le dire.

    Les consignes demandent déjà à l'IA de prévenir, mais une IA peut oublier une consigne :
    ce filet de sécurité ne dépend pas d'elle. On prévient si la réponse nomme ce texte, ou si
    elle cite un article sans dire de quel code et que ce texte est le mieux classé.
    """
    texte = f' {normaliser(reponse)} '  # espaces : on compare des mots entiers
    article_sans_code = ' article' in texte and ' code ' not in texte
    phrases = []
    for rang, chunk in enumerate(chunks):
        statut = statut_de(chunk.document)
        if not statut or not statut.avertissement or statut.avertissement in phrases:
            continue
        cite = any(f' {nom} ' in texte for nom in statut.noms) or (rang == 0 and article_sans_code)
        if cite and not all(normaliser(mot) in texte for mot in statut.deja_dit):
            phrases.append(statut.avertissement)
    return '\n\n⚠️ **Texte à vérifier :** ' + ' '.join(phrases) if phrases else ''
