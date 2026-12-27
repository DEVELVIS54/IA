#!/usr/bin/env bash
# Télécharge le modèle d'embedding et refuse tout fichier dont l'empreinte SHA-256 a changé.
set -o errexit -o nounset -o pipefail

MODEL_DIR="${EMBEDDING_MODEL_DIR:-modele_onnx}"
BASE="${MODELE_BASE_URL:-https://github.com/DEVELVIS54/IA/releases/download/modele-onnx}"
mkdir -p "$MODEL_DIR"

verifier() { echo "$1  $2" | sha256sum --check --status; }

while read -r empreinte fichier; do
  cible="$MODEL_DIR/$fichier"
  if [ -s "$cible" ] && verifier "$empreinte" "$cible"; then
    echo "Modèle : $fichier déjà présent et intact"
    continue
  fi
  # On télécharge à côté : le fichier ne prend son vrai nom qu'une fois complet et vérifié.
  curl -fsSL --retry 3 -o "$cible.tmp" "$BASE/$fichier"
  if ! verifier "$empreinte" "$cible.tmp"; then
    rm -f "$cible.tmp"
    echo "ERREUR : l'empreinte de $fichier ne correspond pas, déploiement arrêté." >&2
    exit 1
  fi
  mv "$cible.tmp" "$cible"
  echo "Modèle : $fichier téléchargé et vérifié"
done <<'LISTE'
486d277fc9a6944aa0d602b726992fca065d11a821c6749b086f44d858a3694a model_fr.onnx
b509b1bbcc37103930c591c45472c851859505aead5bf3f68f95313de01c4040 vocab_map.npy
cfc8146abe2a0488e9e2a0c56de7952f7c11ab059eca145a0a727afce0db2865 sentencepiece.bpe.model
LISTE
