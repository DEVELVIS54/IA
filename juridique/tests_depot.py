from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase


class RacineDuProjetTests(SimpleTestCase):
    def test_un_seul_script_a_la_racine(self):
        """« manage.py test » importe tout fichier test*.py de la racine : un script oublié
        serait exécuté (l'ancien test.py l'était). Les scripts manuels vont dans outils/."""
        self.assertEqual([f.name for f in Path(settings.BASE_DIR).glob('*.py')], ['manage.py'])
