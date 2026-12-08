# Déploiement de FasoX IA (gratuit)

| Partie | Hébergeur | Adresse |
|---|---|---|
| API Django | Render, plan Free (`render.yaml`) | https://fasox-ia-api.onrender.com |
| Site web Flutter | GitHub Pages (dépôt `fasox-ia-web`) | https://develvis54.github.io/fasox-ia-web/ |
| Base PostgreSQL + pgvector | Render Postgres Free (`fasox-ia-db`) | reliée par `DATABASE_URL` |

## À faire par Elvis

1. **Clé Groq** : Render > `fasox-ia-api` > Environment > Add > `GROQ_API_KEY` = ta clé
   (https://console.groq.com/keys), puis Save. Sans elle, le chat répond par une erreur.
2. **Avant 30 jours** : la base gratuite de Render expire au bout de 30 jours puis est supprimée.
   Passer sur Neon (gratuit, sans date limite) :
   - Neon > New project `fasox-ia`, région Frankfurt ; « Connect » : désactiver le pooling, copier l'URL.
   - Render > `fasox-ia-api` > Environment : remplacer `DATABASE_URL` par l'URL Neon, Save.
   - Le redéploiement crée l'extension `vector`, les tables et recharge le corpus (`charger_corpus`).
     Les comptes créés sur l'ancienne base ne sont pas copiés.
   - Supprimer ensuite la base `fasox-ia-db` et son bloc `databases:` dans `render.yaml`.

## Comment ça tient dans 512 Mo

- `requirements-render.txt` : sans torch ni sentence-transformers.
- `juridique/services/onnx_encoder.py` : le même modèle `paraphrase-multilingual-mpnet-base-v2`
  en ONNX int8 (source Xenova, Apache-2.0), tokenizer SentencePiece, vocabulaire réduit aux pièces
  latines. Vecteurs identiques à 0,996 près. Mémoire du worker : ~380 Mo.
  Fichiers dans la release GitHub `modele-onnx`, téléchargés par `build.sh`.
  Activé par `EMBEDDING_BACKEND=onnx` ; en local/Docker, sentence-transformers reste utilisé.
- Corpus déjà indexé (6 codes, 941 passages avec vecteurs) : `corpus/corpus.json.gz`,
  chargé dans une base vide par `python manage.py charger_corpus`.
  Le régénérer après une nouvelle indexation locale : export de `juridique_documentjuridique`
  et `juridique_chunkdocument` (voir l'historique du commit).
- Cache : Redis si `REDIS_URL` (Docker), sinon cache en base (`createcachetable`).

## Notes

- `.github/workflows/deploy.yml` (déploiement SSH sur le VPS) ne se lance plus au push.
- Plan Free : l'API s'endort après 15 min sans visite (réveil ~1 min). Pas de ping configuré,
  pour garder les 750 h gratuites du compte Render pour EASY CV et le site immobilier.
- Les PDF envoyés par les utilisateurs sont effacés à chaque redémarrage (disque éphémère).
