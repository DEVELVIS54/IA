#!/usr/bin/env bash
# Build Render (runtime Python natif, plan gratuit 512 Mo).
# Pendant ce script, l'ANCIENNE version répond encore aux visiteurs, sur la même base.
# D'où l'ordre : d'abord ce qui peut échouer sans toucher la base, la base en dernier.
set -o errexit -o nounset -o pipefail

pip install --upgrade pip
pip install -r requirements-render.txt
bash telecharger_modele.sh
python manage.py check --deploy --fail-level ERROR
python manage.py collectstatic --noinput

# Extension pgvector (aucune migration ne la crée)
python - <<'PY'
import django, os
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()
from django.db import connection
with connection.cursor() as c:
    c.execute('CREATE EXTENSION IF NOT EXISTS vector')
print('Extension vector OK')
PY
python manage.py migrate --noinput
python manage.py createcachetable
python manage.py creer_admin
python manage.py charger_corpus
python manage.py indexer_nouveaux

# Ménage : jetons de connexion et sessions expirés, que Django ne supprime jamais seul.
# Un ménage raté n'empêche pas la mise en ligne : il sera refait au prochain build.
python manage.py flushexpiredtokens || echo "Ménage des jetons impossible (sans gravité)."
python manage.py clearsessions || echo "Ménage des sessions impossible (sans gravité)."
