"""Supprime, une seule fois, les comptes de test créés pendant la mise au point
de la vérification d'email (décembre 2026). Sécurité : on ne touche QUE des comptes
non vérifiés dont l'email suit un préfixe de test précis — jamais un vrai utilisateur.
"""
from django.db import migrations

PREFIXES = [
    'test-brevo-%', 'diagnostic-%', 'diag2-%', 'verif-cle-%', 'final-%',
    'essai-%',  # essais locaux éventuels
]


def supprimer(apps, schema_editor):
    from django.db.models import Q
    User = apps.get_model('authentification', 'User')
    filtre = Q()
    for p in PREFIXES:
        filtre |= Q(email__istartswith=p.rstrip('%'))
    # Garde-fou : uniquement les comptes NON vérifiés.
    qs = User.objects.filter(filtre, email_verifie=False, is_staff=False, is_superuser=False)
    n = qs.count()
    qs.delete()
    print(f'  Comptes de test supprimés : {n}')


class Migration(migrations.Migration):
    dependencies = [
        ('authentification', '0002_user_email_verifie'),
    ]
    operations = [
        migrations.RunPython(supprimer, migrations.RunPython.noop),
    ]
