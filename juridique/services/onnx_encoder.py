# juridique/services/onnx_encoder.py
"""Encodeur léger pour l'hébergement gratuit (512 Mo de RAM).

Même modèle que paraphrase-multilingual-mpnet-base-v2 (mêmes vecteurs à 0,996 près),
mais en ONNX quantifié int8, sans torch ni sentence-transformers :
- tokenizer SentencePiece (quelques Mo au lieu de ~300 Mo pour tokenizer.json) ;
- vocabulaire réduit aux pièces en alphabet latin (110 225 sur 250 002), ce qui suffit
  au français et à l'anglais ; une pièce absente devient <unk>.
Fichiers attendus dans EMBEDDING_MODEL_DIR : model_fr.onnx, vocab_map.npy,
sentencepiece.bpe.model (téléchargés par build.sh depuis la release GitHub « modele-onnx »).
Même interface que SentenceTransformer.encode pour les appels du projet.
"""
import os
import numpy as np

MAX_TOKENS = 128  # max_seq_length du modèle d'origine


class OnnxSentenceEncoder:
    def __init__(self, model_dir: str):
        import onnxruntime as ort
        import sentencepiece as spm

        self.sp = spm.SentencePieceProcessor(
            model_file=os.path.join(model_dir, 'sentencepiece.bpe.model'))
        self.vocab_map = np.load(os.path.join(model_dir, 'vocab_map.npy'))
        so = ort.SessionOptions()
        so.intra_op_num_threads = 1
        so.inter_op_num_threads = 1
        so.enable_cpu_mem_arena = False
        so.enable_mem_pattern = False
        so.add_session_config_entry('session.disable_prepacking', '1')
        self.session = ort.InferenceSession(
            os.path.join(model_dir, 'model_fr.onnx'), so,
            providers=['CPUExecutionProvider'])

    def _ids(self, texte: str) -> list:
        pieces = self.sp.encode(texte, out_type=int)[:MAX_TOKENS - 2]
        # Correspondance XLM-RoBERTa : <s>=0, <pad>=1, </s>=2, <unk>=3, pièce i -> i + 1
        return [0] + [3 if i == 0 else i + 1 for i in pieces] + [2]

    def _encode_batch(self, textes: list) -> np.ndarray:
        lots = [self._ids(t) for t in textes]
        longueur = max(len(l) for l in lots)
        ids = np.ones((len(lots), longueur), dtype=np.int64)  # 1 = <pad>
        masque = np.zeros((len(lots), longueur), dtype=np.int64)
        for k, l in enumerate(lots):
            ids[k, :len(l)] = l
            masque[k, :len(l)] = 1
        ids = self.vocab_map[ids].astype(np.int64)
        sortie = self.session.run(None, {'input_ids': ids, 'attention_mask': masque})[0]
        m = masque[..., None].astype(np.float32)
        return (sortie * m).sum(1) / np.clip(m.sum(1), 1e-9, None)

    def encode(self, textes, normalize_embeddings=True, show_progress_bar=False,
               batch_size=16, convert_to_numpy=True, **_):
        un_seul = isinstance(textes, str)
        liste = [textes] if un_seul else list(textes)
        vecteurs = np.vstack([self._encode_batch(liste[i:i + batch_size])
                              for i in range(0, len(liste), batch_size)])
        if normalize_embeddings:
            vecteurs = vecteurs / np.clip(np.linalg.norm(vecteurs, axis=1, keepdims=True), 1e-12, None)
        return vecteurs[0] if un_seul else vecteurs
