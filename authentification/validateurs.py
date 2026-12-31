"""Refuse les mots de passe déjà publiés dans des fuites de données.

Le « credential stuffing » consiste à essayer, sur notre site, des couples email + mot de passe
volés sur d'autres sites. Il réussit dès le premier essai quand la personne réutilise son mot
de passe : aucun verrou ne peut l'arrêter. Refuser ces mots de passe à l'inscription et au
changement le rend inutile.

Le service Pwned Passwords (haveibeenpwned.com) recense plus d'un milliard de mots de passe
fuités. On ne lui envoie JAMAIS le mot de passe : seulement les 5 premiers caractères de son
empreinte SHA-1 (« k-anonymat »). Il renvoie toutes les empreintes qui commencent ainsi, des
centaines, et la comparaison se fait ici. L'en-tête Add-Padding rend la taille de la réponse
toujours semblable.

Si le service ne répond pas, le mot de passe est accepté : une panne chez eux ne doit pas
empêcher les inscriptions chez nous.
"""
import hashlib
import logging

import requests
from django.conf import settings
from django.core.exceptions import ValidationError

logger = logging.getLogger(__name__)

URL = 'https://api.pwnedpasswords.com/range/'
DELAI = 3  # secondes


def nombre_de_fuites(mot_de_passe):
    """Nombre de fuites où ce mot de passe apparaît ; 0 s'il n'y est pas, None si on ne sait pas."""
    empreinte = hashlib.sha1(mot_de_passe.encode('utf-8', 'replace')).hexdigest().upper()
    debut, fin = empreinte[:5], empreinte[5:]
    try:
        reponse = requests.get(URL + debut, timeout=DELAI,
                               headers={'Add-Padding': 'true', 'User-Agent': 'FasoX-IA'})
        reponse.raise_for_status()
    except requests.RequestException as exc:
        logger.warning('Pwned Passwords injoignable (%s) : mot de passe accepté sans ce contrôle.',
                       type(exc).__name__)
        return None
    for ligne in reponse.text.splitlines():
        suffixe, _, nombre = ligne.partition(':')
        if suffixe.strip() == fin:
            return int(nombre or 0)  # 0 : ligne de remplissage (Add-Padding)
    return 0


class MotDePasseFuiteValidator:
    def validate(self, password, user=None):
        if not getattr(settings, 'VERIFIER_MOTS_DE_PASSE_FUITES', False):
            return
        if nombre_de_fuites(password):
            raise ValidationError(
                "Ce mot de passe a déjà été publié lors d'une fuite de données sur un autre site. "
                "Les pirates l'essaient en premier : choisissez-en un autre.",
                code='mot_de_passe_fuite',
            )

    def get_help_text(self):
        return "Votre mot de passe ne doit pas figurer dans une fuite de données connue."
