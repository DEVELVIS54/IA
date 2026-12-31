"""Adresses email jetables, refusées à l'inscription.

Un robot qui veut beaucoup de comptes (pour multiplier les quotas d'IA, ou pour vider le
quota d'emails de Brevo) a besoin d'autant de boîtes mail. Les services jetables lui en
donnent des milliers, gratuitement, en une seconde. La liste ne sera jamais complète : elle
retire les plus utilisés, et chaque compte doit de toute façon confirmer son adresse.
"""

DOMAINES_JETABLES = frozenset("""
10minutemail.com 10minutemail.net 20minutemail.com 33mail.com anonbox.net burnermail.io
discard.email dispostable.com dropmail.me emailondeck.com emailfake.com fakeinbox.com
fakemail.net getairmail.com getnada.com guerrillamail.biz guerrillamail.com
guerrillamail.de guerrillamail.info guerrillamail.net guerrillamail.org guerrillamailblock.com
grr.la harakirimail.com inboxkitten.com incognitomail.org mail.tm mail-temp.com
maildrop.cc mailcatch.com mailinator.com mailinator.net mailinator2.com mailnesia.com
mailpoof.com mintemail.com moakt.com mohmal.com mytemp.email mytrashmail.com nada.email
sharklasers.com spam4.me spamgourmet.com temp-mail.io temp-mail.org tempail.com
tempmail.com tempmail.dev tempmail.net tempmailo.com tempinbox.com tempr.email
throwawaymail.com trash-mail.com trashmail.com trashmail.de trashmail.net yopmail.com
yopmail.fr yopmail.net
""".split())


def domaine_jetable(email):
    """Vrai si l'adresse appartient à un service d'emails jetables (sous-domaines compris)."""
    domaine = (email or '').rsplit('@', 1)[-1].strip().lower().rstrip('.')
    morceaux = domaine.split('.')
    return any('.'.join(morceaux[i:]) in DOMAINES_JETABLES for i in range(len(morceaux) - 1))
