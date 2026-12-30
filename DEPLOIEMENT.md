# Déploiement de FasoX IA (gratuit)

| Partie | Hébergeur | Adresse |
|---|---|---|
| API Django | Render, plan Free (`render.yaml`) | https://fasox-ia-api.onrender.com |
| Site web Flutter | GitHub Pages (dépôt `fasox-ia-web`) | https://develvis54.github.io/fasox-ia-web/ |
| Base PostgreSQL + pgvector | Neon, plan gratuit | reliée par `DATABASE_URL` (sans pooling) |

## Mettre en ligne une modification

1. Travailler sur une branche, puis ouvrir une *pull request* (demande de fusion) vers `master`.
2. GitHub lance `.github/workflows/ci.yml` : réglages de production, migrations sur une base vide,
   tests, failles connues des bibliothèques. **Attendre le vert.**
3. Fusionner. Tout ce qui arrive sur `master` part en ligne : Render lance `build.sh`.
   Pour l'instant Render n'attend pas la CI (`autoDeployTrigger: commit`). Quand elle aura été verte
   sur `master`, le remplacer par `checksPass`.
4. Vérifier sur le site : connexion, une question, un petit PDF. Regarder la mémoire dans
   Render > Metrics (limite 512 Mo).

`build.sh` s'arrête à la première erreur : l'ancienne version reste alors en ligne. Il vérifie le modèle
d'IA téléchargé (`telecharger_modele.sh`) et les réglages avant de toucher à la base.

## Revenir en arrière

Render > `fasox-ia-api` > **Deploys** > une version précédente > **Rollback**.

- Cela remet l'ancien **code**, pas l'ancienne **base** : les migrations déjà faites restent.
- Render coupe alors le déploiement automatique : le réactiver dans Settings après la correction.
- Neon garde un court historique de la base (6 h sur le plan gratuit) : agir vite en cas de perte.

## Variables (Render > Environment)

La liste commentée est dans `.env.example`. À saisir à la main, jamais dans un fichier du dépôt :
`DATABASE_URL`, `GROQ_API_KEY`, `BREVO_API_KEY`, `DEFAULT_FROM_EMAIL`, `DJANGO_SUPERUSER_EMAIL`,
`DJANGO_SUPERUSER_PASSWORD`.

Le mot de passe de `DJANGO_SUPERUSER_PASSWORD` est réappliqué à **chaque** déploiement (`creer_admin`) :
si tu changes celui de l'administrateur autrement, change-le aussi ici.

## Connexion bloquée (« Trop de tentatives »)

Attendre 15 minutes, ou utiliser « Mot de passe oublié » : la réinitialisation lève le blocage, y compris
pour l'administration. Détail des seuils : `authentification/antibruteforce.py`.

## Comment ça tient dans 512 Mo

- `requirements-render.txt` : sans torch ni sentence-transformers.
- `juridique/services/onnx_encoder.py` : le même modèle `paraphrase-multilingual-mpnet-base-v2`
  en ONNX int8 (source Xenova, Apache-2.0), tokenizer SentencePiece, vocabulaire réduit aux pièces
  latines. Vecteurs identiques à 0,996 près.
  Fichiers dans la release GitHub `modele-onnx`, téléchargés et vérifiés par `telecharger_modele.sh`.
  Remplacer un fichier de la release oblige à mettre à jour son empreinte SHA-256 dans ce script.
  Activé par `EMBEDDING_BACKEND=onnx` ; en local/Docker, sentence-transformers reste utilisé.
- 1 worker et 20 threads : une réponse en cours d'écriture occupe un thread, et il doit en rester
  pour les autres visiteurs.
- Textes de loi déjà indexés : `corpus/corpus.json.gz`, chargé par `python manage.py charger_corpus`
  à chaque mise en ligne (seulement les textes absents de la base).
- Cache : Redis si `REDIS_URL` (Docker), sinon cache en base (`createcachetable`).

## Mettre à jour une loi

1. Télécharger le PDF sur un site officiel (assembleenationale.bf, legiburkina.gov.bf, dgi.bf, dgre.gov.bf)
   et vérifier qu'elle est promulguée.
2. Ajouter le PDF dans `corpus/extraire_textes.py` avec un **nouveau** nom de sortie (`penal-2027`), puis
   le lancer. Il signale les articles manquants. **Relire** `corpus/textes/penal-2027.txt`.
3. Remplacer l'ancienne ligne dans `TEXTES` (`construire_corpus.py`), et marquer l'ancien texte
   `retire=True` dans `juridique/services/statuts_textes.py`.
4. `python manage.py construire_corpus`, `charger_corpus`, puis `evaluer_recherche` pour comparer.

Les anciens textes restent en base, mais ne sont plus jamais envoyés à l'IA.

| Texte | Source | Réserve |
|---|---|---|
| Constitution, octobre 2024 | dgre.gov.bf | révision du 20 janvier 2026 (004-2026/ALT) non incluse : publiée en scan |
| Code pénal 025-2018/AN + 044-2019/AN | assembleenationale.bf | nouveau code voté le 20 octobre 2026 ; article 524-6 de 2019 absent du PDF |
| Procédure pénale 009-2025/ALT | assembleenationale.bf | PDF scanné : fautes de lecture possibles |
| Personnes et famille 012-2025/ALT | assembleenationale.bf | PDF scanné : fautes de lecture possibles |
| Travail 013-2026/ALP | assembleenationale.bf | PDF scanné : fautes de lecture possibles |
| Impôts, édition 2026 | dgi.bf | sans les arrêtés d'application ; à refaire chaque année |
| Code civil | ancien fichier | non revu ; le Code des personnes et de la famille l'emporte |

## Notes

- Plan Free : l'API s'endort après 15 min sans visite (réveil ~1 min). Pas de ping configuré,
  pour garder les 750 h gratuites du compte Render pour EASY CV et le site immobilier.
- Les PDF envoyés par les utilisateurs sont effacés à chaque redémarrage (disque éphémère). Ils sont
  exclus de Git par `.gitignore` : ce sont des données personnelles.
