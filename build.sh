#!/usr/bin/env bash
# Build Render (runtime Python natif, plan gratuit 512 Mo).
set -o errexit

pip install --upgrade pip
pip install -r requirements-render.txt

# Modèle d'embedding allégé (ONNX int8, vocabulaire latin) : release GitHub « modele-onnx »
MODEL_DIR="${EMBEDDING_MODEL_DIR:-modele_onnx}"
BASE="https://github.com/DEVELVIS54/IA/releases/download/modele-onnx"
mkdir -p "$MODEL_DIR"
for f in model_fr.onnx vocab_map.npy sentencepiece.bpe.model; do
  [ -s "$MODEL_DIR/$f" ] || curl -fsSL --retry 3 -o "$MODEL_DIR/$f" "$BASE/$f"
done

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
python manage.py creer_admin
python manage.py createcachetable
python manage.py charger_corpus
python manage.py indexer_nouveaux
