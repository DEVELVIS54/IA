"""Codes à 6 chiffres qui changent toutes les 30 secondes (TOTP, norme RFC 6238).

C'est ce que calculent Google Authenticator, Microsoft Authenticator, Aegis ou 2FAS. Le
serveur et le téléphone partagent un secret, donné une seule fois par le QR code ; ensuite,
chacun calcule le code de l'instant sans rien envoyer. Un pirate qui a volé le mot de passe
ne peut donc pas entrer : il lui manque le téléphone.

Le calcul est écrit ici plutôt qu'avec une bibliothèque : ce sont quelques lignes de la norme,
et chaque dépendance de plus est une porte de plus pour une attaque de la chaîne
d'approvisionnement. Seul le dessin du QR code vient d'une bibliothèque (segno, sans
aucune dépendance, version figée).
"""
import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

PERIODE = 30      # secondes
CHIFFRES = 6
TOLERANCE = 1     # un pas avant ou après : l'heure du téléphone peut avoir 30 s d'écart
EMETTEUR = 'FasoX IA'


def nouveau_secret():
    """160 bits aléatoires en base32 (la taille que recommande la norme)."""
    return base64.b32encode(secrets.token_bytes(20)).decode()


def pas_actuel(maintenant=None):
    return int((time.time() if maintenant is None else maintenant) // PERIODE)


def code(secret, pas):
    cle = base64.b32decode(secret)
    empreinte = hmac.new(cle, struct.pack('>Q', pas), hashlib.sha1).digest()
    debut = empreinte[-1] & 0x0F
    nombre = struct.unpack('>I', empreinte[debut:debut + 4])[0] & 0x7FFFFFFF
    return str(nombre % 10 ** CHIFFRES).zfill(CHIFFRES)


def pas_valide(secret, saisi, maintenant=None):
    """Le pas de temps dont `saisi` est le code, ou None. Comparaison à temps constant."""
    saisi = ''.join(c for c in str(saisi or '') if c.isdigit())
    if len(saisi) != CHIFFRES:
        return None
    actuel = pas_actuel(maintenant)
    trouve = None
    for pas in range(actuel - TOLERANCE, actuel + TOLERANCE + 1):
        if hmac.compare_digest(code(secret, pas), saisi):
            trouve = pas
    return trouve


def adresse_appli(secret, email):
    """Adresse « otpauth:// » contenue dans le QR code."""
    libelle = quote(f'{EMETTEUR}:{email}')
    return f'otpauth://totp/{libelle}?secret={secret}&issuer={quote(EMETTEUR)}&digits={CHIFFRES}&period={PERIODE}'


def qr_svg(texte):
    """QR code en SVG, à insérer tel quel dans la page (aucune image externe)."""
    import io

    import segno
    sortie = io.BytesIO()
    segno.make(texte, error='m').save(sortie, kind='svg', scale=5, border=2, xmldecl=False,
                                      svgns=True, dark='#0A0A0A', light='#ffffff')
    return sortie.getvalue().decode()
