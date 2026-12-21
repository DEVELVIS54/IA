"""Index HNSW sur les vecteurs des passages de loi.

Sans index, chaque recherche compare la question à TOUS les passages (lecture complète
de la table). L'index HNSW (opérateur cosinus `<=>`, celui de CosineDistance) trouve
les plus proches directement.

PostgreSQL + pgvector uniquement : rien à faire sur SQLite (tests locaux).
"""
from django.db import migrations

NOM = 'juridique_chunk_embedding_hnsw'


def creer_index(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    table = apps.get_model('juridique', 'ChunkDocument')._meta.db_table
    schema_editor.execute(
        f'CREATE INDEX IF NOT EXISTS {NOM} ON "{table}" '
        'USING hnsw (embedding vector_cosine_ops)'
    )


def supprimer_index(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    schema_editor.execute(f'DROP INDEX IF EXISTS {NOM}')


class Migration(migrations.Migration):

    dependencies = [
        ('juridique', '0002_feedbackmessage_logechecrag'),
    ]

    operations = [
        migrations.RunPython(creer_index, supprimer_index),
    ]
