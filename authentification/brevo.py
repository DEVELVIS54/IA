"""Backend d'email Django qui passe par l'API HTTP de Brevo.

Les services gratuits de Render bloquent le SMTP sortant (ports 25, 465, 587) :
l'API HTTPS de Brevo (port 443) fonctionne partout.
Réglages : BREVO_API_KEY (clé API Brevo), DEFAULT_FROM_EMAIL (expéditeur validé dans Brevo).
"""
import logging

import requests
from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend

logger = logging.getLogger(__name__)
URL = 'https://api.brevo.com/v3/smtp/email'


class BrevoBackend(BaseEmailBackend):
    def send_messages(self, email_messages):
        if not settings.BREVO_API_KEY:
            raise RuntimeError('BREVO_API_KEY absente : aucun email envoyé')
        envoyes = 0
        for msg in email_messages:
            html = next((c for c, t in getattr(msg, 'alternatives', []) if t == 'text/html'), None)
            corps = {
                'sender': {'email': settings.DEFAULT_FROM_EMAIL, 'name': settings.EMAIL_FROM_NAME},
                'to': [{'email': adresse} for adresse in msg.to],
                'subject': msg.subject,
                'textContent': msg.body,
            }
            if html:
                corps['htmlContent'] = html
            try:
                r = requests.post(URL, json=corps, timeout=15, headers={
                    'api-key': settings.BREVO_API_KEY,
                    'accept': 'application/json',
                })
                if r.status_code in (200, 201, 202):
                    envoyes += 1
                else:
                    logger.error('Brevo a refusé l\'email (%s) : %s', r.status_code, r.text[:300])
                    if not self.fail_silently:
                        raise RuntimeError(f'Brevo {r.status_code}')
            except requests.RequestException:
                logger.exception('Brevo injoignable')
                if not self.fail_silently:
                    raise
        return envoyes
