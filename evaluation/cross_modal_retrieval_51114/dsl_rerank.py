"""Supplementary: dual-softmax (DSL) inference re-ranking on top of the operator embeddings.

DSL (Cheng et al. 2021, "Improving Video-Text Retrieval by Multi-Stream Corpus Alignment
and Dual Softmax Loss", CAMoE) re-weights the cosine matrix S (queries x candidates) by a
softmax over the *query* axis: S' = S * softmax(T * S, dim=queries), then ranks candidates
per query as usual.  It uses the whole test query set at once (transductive), which is why
this is reported separately from the plain operator numbers.

The embeddings are read from the last node output of a run_eval.py pipeline (written by
MultimodalEmbeddingGenerator); plain cosine ranks are recomputed and asserted equal to the
CrossModalRetrievalEvaluator summary before DSL is applied.

Usage: python dsl_rerank.py results/<task>_<model>.json [temperature=100]
"""
import json
import sys
from pathlib import Path

import numpy as np

res_path = Path(sys.argv[1])
TEMP = float(sys.argv[2]) if len(sys.argv) > 2 else 100.0
res = json.loads(res_path.read_text())
task = res["task"]
media = "image_embedding" if task == "flickr30k" else "video_embedding"
group_key = {"flickr30k": "image_id", "msrvtt": None}.get(task, "video_id")
rows = [json.loads(l) for l in open(res["nodes"]["eval_bwd"]["output_file"], encoding="utf-8")]

text = np.asarray([r["text_embedding"] for r in rows], dtype=np.float64)
groups = [r[group_key] if group_key else i for i, r in enumerate(rows)]
uniq, first = [], {}
for i, g in enumerate(groups):
    if g not in first:
        first[g] = i
        uniq.append(g)
med = np.asarray([rows[first[g]][media] for g in uniq], dtype=np.float64)
text /= np.linalg.norm(text, axis=1, keepdims=True)
med /= np.linalg.norm(med, axis=1, keepdims=True)
gidx = {g: j for j, g in enumerate(uniq)}
text_group = np.array([gidx[g] for g in groups])
S = text @ med.T  # (num_texts, num_media)


def ranks(scores, correct):
    best = np.where(correct, scores, -np.inf).max(axis=1)
    return 1 + (np.where(correct, -np.inf, scores) >= best[:, None]).sum(axis=1)


def recall(r):
    return {f"recall@{k}": round(float((r <= k).mean()), 4) for k in (1, 5, 10)}


def dsl(scores):  # softmax over the query axis (axis 0), per candidate column
    z = TEMP * scores
    z = np.exp(z - z.max(axis=0, keepdims=True))
    return scores * (z / z.sum(axis=0, keepdims=True))


correct_t2m = text_group[:, None] == np.arange(len(uniq))[None, :]
correct_m2t = correct_t2m.T
names = ("text_to_image", "image_to_text") if task == "flickr30k" else ("text_to_video", "video_to_text")
out = {"task": task, "model": res["model"], "method": "dual softmax (DSL) inference re-ranking",
       "temperature": TEMP, "num_texts": int(S.shape[0]), "num_media": int(S.shape[1])}
for name, sc, corr in ((names[0], S, correct_t2m), (names[1], S.T, correct_m2t)):
    plain = recall(ranks(sc, corr))
    op = {k: round(res[name][k], 4) for k in plain}
    assert all(abs(plain[k] - op[k]) < 1e-3 for k in plain), (name, plain, op)
    out[name] = {"plain_cosine (= operator)": plain, "dsl": recall(ranks(dsl(sc), corr))}
dst = res_path.with_name(res_path.stem + "_dsl.json")
dst.write_text(json.dumps(out, ensure_ascii=False, indent=2))
print(json.dumps(out, indent=1))
