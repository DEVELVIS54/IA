# juridique/services/statuts_textes.py
"""Statut des textes de loi chargés : abrogé, provisoire ou à vérifier.

Une partie du corpus n'est plus en vigueur. Tant que les textes actuels ne sont pas chargés,
le site doit le dire. On reconnaît un texte par son champ `fichier`, car son titre change :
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
    'documents_juridiques/Code_Penal.pdf': Statut(
        mention='version de 1996, abrogé par la loi 025-2018/AN',
        avertissement="Le Code pénal consulté est celui de 1996, abrogé par la loi 025-2018/AN. "
                      "Les numéros d'articles et les peines ont pu changer.",
        noms=('code penal',),
        deja_dit=('025-2018', 'abroge'),
    ),
    'documents_juridiques/CODE PROCEDURE PENALE.pdf': Statut(
        mention='ordonnance 68-7 de 1968, abrogé par la loi 040-2019/AN',
        avertissement="Le Code de procédure pénale consulté est celui de 1968, abrogé par la loi "
                      "040-2019/AN. Les règles et les délais ont pu changer.",
        noms=('code de procedure penale', 'procedure penale'),
        deja_dit=('040-2019', 'abroge'),
    ),
    'documents_juridiques/Nouveau-Code-de-la-famille.pdf': Statut(
        mention="projet de loi d'août 2025, texte non définitif",
        avertissement="Le Code de la famille consulté est un projet de loi d'août 2025, pas la loi "
                      "votée. Le texte définitif peut être différent.",
        noms=('code de la famille', 'code des personnes et de la famille'),
        deja_dit=('projet de loi', 'aout 2025'),
    ),
    'documents_juridiques/CODE-GENERAL-DES-IMPOTS-2021.pdf': Statut(
        mention='édition 2021, à vérifier',
        avertissement="Le Code des impôts consulté est l'édition 2021. "
                      "Les taux et les règles ont pu changer depuis.",
        noms=('code general des impots', 'code des impots', 'cgi'),
        deja_dit=('édition 2021',),
    ),
    'documents_juridiques/Constitution_Burkina_Faso.pdf': Statut(
        mention='version de 2012, à vérifier',
        avertissement="La Constitution consultée est une version de 2012. "
                      "Elle a pu être modifiée depuis : vérifiez le texte actuel.",
        noms=('constitution',),
        deja_dit=('version de 2012',),
    ),
    # Malgré son nom, ce fichier contient 2 pages d'extraits de la loi de 2004. Le vrai code
    # de 2008 est déjà dans le corpus : il abroge celui-ci.
    'documents_juridiques/Code_du_Travail_2008.pdf': Statut(
        mention='extraits de la loi 033-2004/AN, abrogée par la loi 28-2008/AN',
        retire=True,
    ),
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
