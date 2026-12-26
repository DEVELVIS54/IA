# juridique/services/texte.py
import re
import unicodedata


def normaliser(texte: str) -> str:
    """Minuscules, sans accents ni ponctuation : « Ça va ? » devient « ca va »."""
    texte = unicodedata.normalize('NFD', texte.lower())
    texte = ''.join(c for c in texte if not unicodedata.combining(c))
    return ' '.join(re.findall(r'[a-z0-9]+', texte))
