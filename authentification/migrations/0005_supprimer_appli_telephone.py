# La double authentification passe au code email seul : plus de secret d'appli ni de codes de secours.

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('authentification', '0004_double_authentification'),
    ]

    operations = [
        migrations.DeleteModel(name='DeuxFacteurs'),
    ]
