"""Le fichier envoyé n'est plus gardé après l'analyse : le champ devient facultatif.

`blank=True` ne concerne que les formulaires : aucune requête n'est envoyée à la base. Les
anciennes lignes et leurs fichiers ne sont pas touchés.
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('documents', '0002_documentutilisateur_conversation_and_more'),
    ]

    operations = [
        migrations.AlterField(
            model_name='documentutilisateur',
            name='fichier',
            field=models.FileField(blank=True, upload_to='documents_utilisateurs/'),
        ),
    ]
