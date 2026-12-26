"""Recherche plein texte française sur les passages de loi.

La colonne `recherche` contient les mots de chaque passage ramenés à leur racine
(« licencié » et « licenciement » → « licenc »). PostgreSQL la remplit et la met à jour
seul (colonne générée) : l'ancien code, encore en ligne pendant le déploiement, continue
donc de fonctionner sans la connaître. L'index GIN rend la recherche immédiate.

PostgreSQL uniquement (configuration `french` fournie d'origine, aucune extension) : rien à
faire sur SQLite, où la recherche par mots est simplement absente.
"""
from django.db import migrations

INDEX = 'juridique_chunk_recherche_gin'


def ajouter(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    table = apps.get_model('juridique', 'ChunkDocument')._meta.db_table
    schema_editor.execute(
        f'ALTER TABLE "{table}" ADD COLUMN IF NOT EXISTS recherche tsvector '
        "GENERATED ALWAYS AS (to_tsvector('french'::regconfig, contenu)) STORED"
    )
    schema_editor.execute(f'CREATE INDEX IF NOT EXISTS {INDEX} ON "{table}" USING gin (recherche)')


def retirer(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    table = apps.get_model('juridique', 'ChunkDocument')._meta.db_table
    schema_editor.execute(f'ALTER TABLE "{table}" DROP COLUMN IF EXISTS recherche')  # et son index


class Migration(migrations.Migration):

    dependencies = [
        ('juridique', '0003_index_hnsw_embedding'),
    ]

    operations = [
        migrations.RunPython(ajouter, retirer),
    ]
