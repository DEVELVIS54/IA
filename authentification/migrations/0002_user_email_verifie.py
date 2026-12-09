from django.db import migrations, models


class Migration(migrations.Migration):
    """Ajoute email_verifie. Les comptes déjà créés sont considérés comme vérifiés
    (default=True à l'ajout), les nouveaux comptes partent à False."""

    dependencies = [
        ('authentification', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='user',
            name='email_verifie',
            field=models.BooleanField(default=True),
        ),
        migrations.AlterField(
            model_name='user',
            name='email_verifie',
            field=models.BooleanField(default=False),
        ),
    ]
