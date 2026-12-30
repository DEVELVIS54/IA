"""Transforme les PDF officiels en textes relisibles : corpus/textes/*.txt, un titre par article.

À lancer à la main quand une loi change (il faut pypdf, et `pdftotext` fourni avec Git pour Windows) :
    python corpus/extraire_textes.py DOSSIER_DES_PDF
Puis relire les textes et lancer `python manage.py construire_corpus`.

Le script affiche les trous dans la numérotation et les montants dont les lettres et les chiffres
ne disent pas la même chose. Il ne corrige que des erreurs de lecture sans ambiguïté (« Ia loi »).
"""
import re
import subprocess
import sys
import unicodedata
from collections import Counter
from pathlib import Path

SORTIE = Path(__file__).parent / 'textes'
DIVISION = re.compile(
    r'^(LIVRE|TITRE|CHAPITRE|SECTION|SOUS-SECTION|PARAGRAPHE|Livre|Titre|Chapitre|Section|Sous-section|Paragraphe)'
    r'\s+([IVXLivx\d]+(?:er|ère)?|PRELIMINAIRE|PRÉLIMINAIRE|UNIQUE|[Uu]nique)\b')
ARTICLE = r'Ar(?:t|I:|t:)[il1I]c[l1I]e\s*(\d[\d ]{0,4}(?:\s*-\s*\d+(?: \d{1,2}(?=\s*[:;]))?)*|I|premier|1\s*er)'


# Titres d'articles illisibles pour le programme, corrigés un par un après lecture du PDF.
TITRES_MAL_LUS = {
    'Articlei43-21:': 'Article 143-21:', 'Article272-4B:': 'Article 272-48:', 'Article282-1O:': 'Article 282-10:',
    'Articic296-20:': 'Article 296-20:', 'Article 223-16 Les': 'Article 223-16: Les',
    ' Article 261-15\nL': '\nArticle 261-15:\nL', 'Article 292-9 L': 'Article 292-9: L',
    'Article 3213O:': 'Article 321-30:', 'Artic1eS21-3:': 'Article 521-3:', 'Ari:icle 616-4:': 'Article 616-4:',
    'Article 1$\n': 'Article 15:\n', 'Article 21 L!': "Article 21: L'",
}


def nettoyer_ocr(t):
    """Confusions l / I / 1 des PDF scannés, seulement quand le mot obtenu est le seul possible."""
    t = re.sub(r"\bIa\b", 'la', t)
    t = re.sub(r"\b[Il]oi\b", 'loi', t)
    t = re.sub(r"\bIes\b", 'les', t)
    t = re.sub(r"\bdii\b", 'du', t)
    t = re.sub(r"\b1['’!](?=[a-zàâéèêîôûœA-Z])", "l'", t)
    t = re.sub(r"\bI['’](?=[a-zàâéèêîôûœ])", "l'", t)
    t = re.sub(r"\bII(?= (?:n['’]|est|ne|y|peut|en|a|doit|se)\b)", 'Il', t)
    t = re.sub(r'\bdixhuit\b', 'dix-huit', t)
    t = re.sub(r'\bgarde a vue\b', 'garde à vue', t)
    t = re.sub(r'\b(\d) ?(\d) ?(\d) ?-(\d{1,3})\b', r'\1\2\3-\4', t)  # « article 25 1-12 »
    t = t.replace('LTESSAI', "L'ESSAI")
    t = re.sub(r"\bl!(?=[a-zàâéèêîôûœ])", "l'", t)
    t = re.sub(r"\b(cents?|deux|trois|quatre|cinq|six|sept|huit|neuf|dix|vingt|trente|cinquante) mule\b", r'\1 mille', t)
    for lu, vrai in {'oü': 'où', 'ii': 'il', 'Ii': 'Il', 'us': 'ils', 'dolt': 'doit', 'lol': 'loi', 'Paso': 'Faso',
                     'manage': 'mariage', 'manages': 'mariages', 'cornpter': 'compter'}.items():
        t = re.sub(rf'\b{lu}\b', vrai, t)  # « lu » n'est jamais un mot français de ces textes
    return t


def sans_accents(mot):
    return ''.join(c for c in unicodedata.normalize('NFD', mot) if not unicodedata.combining(c))


def remettre_accents(texte, reference):
    """« procedure » → « procédure » : seulement si les textes non scannés n'emploient jamais la forme
    lue et ne connaissent qu'un seul mot accentué possible."""
    # Une forme rare (moins de 5 % des emplois du mot) est une coquille, pas un mot connu.
    nombre = Counter(re.findall(r'[^\W\d_]{4,}', reference.lower()))
    formes = {}
    for mot in nombre:
        formes.setdefault(sans_accents(mot), set()).add(mot)
    for cle, mots in formes.items():
        formes[cle] = {m for m in mots if nombre[m] >= 0.05 * sum(nombre[x] for x in mots)}
    connus = set().union(*formes.values())

    def corriger(m):
        mot = m.group(0)
        possibles = formes.get(sans_accents(mot.lower()), set())
        if mot.isupper() or mot.lower() in connus or len(possibles) != 1 \
                or 'célèbre' in possibles:  # ou « célébré » : impossible de trancher
            return mot
        juste = next(iter(possibles))
        return juste.capitalize() if mot[0].isupper() else juste

    # « l'essai » lu « Fessai » : seulement si « fessai » n'existe pas et que « essai » existe.
    tous = set(re.findall(r'[^\W\d_]+', reference.lower()))

    def apostrophe(m):
        reste = m.group(1)
        return m.group(0) if 'f' + reste in tous or reste not in tous else "l'" + reste

    texte = re.sub(r'[^\W\d_]{4,}', corriger, texte)
    return re.sub(r'\bF([aeiouyhéèêâîôœ][^\W\d_]+)', apostrophe, texte)


def lire(pdf):
    return subprocess.run(['pdftotext', '-enc', 'UTF-8', str(pdf), '-'],
                          capture_output=True, check=True).stdout.decode('utf-8').replace('\r', '').replace('\f', '\n')


def decouper(texte, debut, fin, reference='', motif=ARTICLE, separateur=r'\s*[:;]'):
    """Liste de (divisions, numéro, texte)."""
    texte = texte[re.search(debut, texte, re.M).start():]
    m = re.search(fin, texte, re.M)
    texte = texte[:m.start()] if m else texte
    if reference:  # PDF scanné
        for lu, vrai in TITRES_MAL_LUS.items():
            texte = texte.replace(lu, vrai)
        texte = remettre_accents(nettoyer_ocr(texte), reference)
    # Titres et articles collés au milieu d'une ligne : chacun sur la sienne.
    texte = re.sub(r'(?<=[.;:»a-zé]) +(?=(?:LIVRE|TITRE|CHAPITRE) [IVX\d]+ ?:|(?:Sous-section|Section|Paragraphe) \d+ ?:)', '\n', texte)
    texte = re.sub(rf'(?<=\S) +(?={motif}{separateur})', '\n', texte)
    articles, divisions, dans_titre = [], {}, None
    niveaux = ['livre', 'titre', 'chapitre', 'section', 'sous-section', 'paragraphe']
    for ligne in texte.split('\n'):
        ligne = ligne.strip()
        if not ligne or re.fullmatch(r'\d{1,3}', ligne):  # numéro de page
            continue
        d = DIVISION.match(ligne)
        if d and len(ligne) < 260:
            niveau = niveaux.index(d.group(1).lower())
            divisions = {k: v for k, v in divisions.items() if k < niveau}
            divisions[niveau] = ligne
            dans_titre = niveau
            continue
        a = re.match(rf'{motif}(?:{separateur}|\s*$|(?<=-\d)\s+(?=[A-ZÀ-Ý])|(?<=-\d\d)\s+(?=[A-ZÀ-Ý]))\s*(.*)', ligne)
        if a:
            numero = re.sub(r'\s+', '', a.group(1)).replace('premier', '1').replace('1er', '1')
            articles.append([list(divisions.values()), '1' if numero == 'I' else numero, [a.group(2)] if a.group(2) else []])
            dans_titre = None
        elif dans_titre is not None and ligne == ligne.upper():  # suite d'un titre sur deux lignes
            divisions[dans_titre] += ' ' + ligne
        elif articles:
            articles[-1][2].append(ligne)
    return articles


def constitution(pdf):
    """Le texte est en taille 14. Les appels de note (« Article 98⁵⁶ ») et les notes sont plus petits."""
    from pypdf import PdfReader
    pages = []
    for page in PdfReader(pdf).pages:
        morceaux = []

        def garder(texte, cm, tm, police, taille):
            if round(taille * abs(tm[3]) * abs(cm[3])) == 14:
                morceaux.append(texte)
        page.extract_text(visitor_text=garder)
        pages.append(''.join(morceaux))
    texte = re.sub(r'[ \t\xa0]+', ' ', '\n'.join(pages))
    texte = re.sub(r'\s*\n\s*', '\n', texte)
    # Une ligne du PDF n'est pas un paragraphe : on recolle, sauf après une fin de phrase.
    texte = re.sub(r'(?<![.;:])\n(?!Article |TITRE |Chapitre |CHAPITRE |- )', ' ', texte)
    return decouper(texte, r'^TITRE I ?:', r'\Z(?!\Z)', motif=r'Article (premier|\d+(?:\.\d+)?)',
                    separateur=r'(?: ?:|(?=\s))')


def penal(pdf, pdf_2019):
    """Code pénal de 2018, avec les changements de la loi 044-2019/AN."""
    articles = decouper(lire(pdf), r'^LIVRE I\b', r'^Ainsi fait')
    modif = lire(pdf_2019)
    # On ne garde que les blocs « Lire : … » : les blocs « Au lieu de : … » citent l'ancien texte.
    nouveaux = {}
    for bloc in re.findall(r'Lire :\n(.*?)(?=Au lieu de :|\Z)', modif, re.S):
        for _, numero, lignes in decouper(bloc, r'^Article', r'\Z(?!\Z)'):
            nouveaux[numero] = lignes + ['(Texte issu de la loi n° 044-2019/AN du 21 juin 2019.)']
    assert set(nouveaux) == {'312-11', '312-13', '312-14', '312-15', '312-16', '312-17', '312-18', '312-19',
                             '361-23', '361-24'}, nouveaux.keys()
    resultat = []
    for divisions, numero, lignes in articles:
        resultat.append([divisions, numero, nouveaux.pop(numero, lignes)])
        prefixe, n = numero.rsplit('-', 1)
        while (suivant := f'{prefixe}-{int(n) + 1}') in nouveaux and suivant not in {a[1] for a in articles}:
            resultat.append([divisions, suivant, nouveaux.pop(suivant)])
            n = int(n) + 1
        if numero == '524-6':
            resultat[-1][2].append("(Attention : article modifié par la loi n° 044-2019/AN du 21 juin 2019. Sa "
                                   "nouvelle version manque dans le PDF officiel ; ceci est le texte de 2018.)")
    assert not nouveaux, nouveaux.keys()
    return resultat


def impots(pdf):
    """Seulement le code (« Art.12.- »). Les arrêtés imprimés au milieu ou en annexe (« Article 3 : »)
    sont écartés : on ne peut pas dire de façon sûre à quel arrêté appartient chaque article."""
    texte = lire(pdf)
    texte = '\n'.join(l for l in texte.split('\n') if not re.match(
        r'\s*(Code général des impôts 2026|Livre \d+ - .*)\s*$', l))
    texte = texte[re.search(r'^Art\.1\.-', texte, re.M).start():]
    texte = re.sub(r'(?<=\S) +(?=Art\. ?\d[\d-]*(?: ?(?:bis|ter|quater))?\.-|Article \d+(?:er)? ?:)', '\n', texte)
    articles, divisions, dans_arrete = [], {}, False
    niveaux = ['titre', 'chapitre', 'section', 'sous-section', 'paragraphe']
    for ligne in texte.split('\n'):
        ligne = ligne.strip()
        if ligne == 'Autres textes fiscaux' and articles[-1][1] == '821':  # fin du code
            break
        if not ligne or re.fullmatch(r'\d{1,3}', ligne):
            continue
        code = re.match(r'Art\. ?(\d[\d-]*(?: ?(?:bis|ter|quater))?)\.-\s*(.*)', ligne)
        division = re.match(r'(Titre|Chapitre|Section|Sous-section|Paragraphe) \d+ - ', ligne)
        if code:
            dans_arrete = False
            articles.append([list(divisions.values()), code.group(1), [code.group(2)]])
        elif division:
            niveau = niveaux.index(division.group(1).lower())
            divisions = {k: v for k, v in divisions.items() if k < niveau} | {niveau: ligne}
        elif re.match(r'Article (\d+)(?:er)? ?:|CHAPITRE [IVX\d]+ ?:|TITRE [IVX\d]+ ?:', ligne):
            dans_arrete = True
        elif not dans_arrete:
            articles[-1][2].append(ligne)
    return articles


def controler(nom, articles):
    numeros = [a[1] for a in articles]
    trous, precedent = [], None
    for n in numeros:
        p = re.split(r'[-.]', n)
        if precedent and p[:-1] == precedent[:-1] and p[-1].isdigit() and precedent[-1].isdigit() \
                and int(p[-1]) != int(precedent[-1]) + 1:
            trous.append(f"{'-'.join(precedent)} → {n}")
        precedent = p
    doubles = sorted({n for n in numeros if numeros.count(n) > 1})
    vides = [a[1] for a in articles if len(' '.join(a[2])) < 15]
    print(f'{nom} : {len(articles)} articles | trous : {trous[:25]} ({len(trous)}) | doublons : {doubles[:15]} '
          f'({len(doubles)}) | vides : {vides[:15]} ({len(vides)})')


def ecrire(nom, articles):
    controler(nom, articles)
    blocs = []
    for divisions, numero, lignes in articles:
        titre = ' > '.join(re.sub(r'\s+', ' ', d) for d in divisions[-2:])
        blocs.append(f'### Article {numero}' + (f' | {titre}' if titre else '') + '\n' + '\n'.join(lignes))
    (SORTIE / f'{nom}.txt').write_text('\n\n'.join(blocs) + '\n', encoding='utf-8', newline='\n')


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    source = Path(sys.argv[1])
    fin = r'^Ainsi fait et délibéré'
    propre = ''.join(lire(source / f'{n}.pdf') for n in ('constitution-2024', 'penal-025-2018-AN', 'impots-2026'))
    ecrire('constitution-2024', constitution(source / 'constitution-2024.pdf'))
    ecrire('penal-2018', penal(source / 'penal-025-2018-AN.pdf', source / 'penal-modif-044-2019-AN.pdf'))
    ecrire('procedure-penale-2025', decouper(
        lire(source / 'procedure-penale-009-2025-ALT.pdf'), r'^Article 100-1', fin, propre))
    ecrire('famille-2025', decouper(
        lire(source / 'personnes-famille-012-2025-ALT.pdf'), r'^PREMIERE PARTIE', fin, propre))
    ecrire('travail-2026', decouper(
        lire(source / 'travail-013-2026-ALP.pdf'), r'^Article 1\s*$', fin, propre))
    ecrire('impots-2026', impots(source / 'impots-2026.pdf'))
