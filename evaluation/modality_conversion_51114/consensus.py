"""Consensus (minimum-Bayes-risk) selection among candidate captions of ONE image.

The captioner writes 5 candidate captions for an image (one call); we keep the candidate
that agrees most with the other 4 (Devlin et al. 2015 "consensus re-ranking" / MBR decoding).
Agreement = CIDEr-D (Vedantam et al. 2015) between a candidate and the other candidates,
with document frequencies taken from the COCO Karpathy *train* captions only (a fixed
table, built once), so the choice for one image never looks at references, at other test
images or at the baseline.
"""
import json
import math
import os
import re
from collections import Counter
from pathlib import Path

DATA = Path(os.environ.get("EVAL_DATA", "/data/hrm/eval-data/modality_conversion_51114"))
DF_PATH = DATA / "r2" / "coco_train_df.json"
_TOK = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")
_df = None


def tokens(s):
    return _TOK.findall(s.lower())


def ngrams(toks, n_max=4):
    return Counter(tuple(toks[i:i + n]) for n in range(1, n_max + 1) for i in range(len(toks) - n + 1))


def build_df():
    import pyarrow.parquet as pq
    rows = pq.read_table(DATA / "raw" / "coco_karpathy_train.parquet", columns=["sentences"]).to_pylist()
    df = Counter()
    for r in rows:  # one document = one image (its 5 references), as in CIDEr
        df.update(set().union(*[set(ngrams(tokens(s))) for s in r["sentences"]]))
    obj = {"n_docs": len(rows), "df": {" ".join(k): v for k, v in df.items() if v > 1}}
    DF_PATH.parent.mkdir(parents=True, exist_ok=True)
    DF_PATH.write_text(json.dumps(obj))
    return obj


def _load():
    global _df
    if _df is None:
        obj = json.loads(DF_PATH.read_text()) if DF_PATH.exists() else build_df()
        _df = (math.log(float(obj["n_docs"])), obj["df"])
    return _df


def _vec(s):
    log_n, df = _load()
    toks = tokens(s)
    vec = [{} for _ in range(4)]
    norm = [0.0] * 4
    for g, tf in ngrams(toks).items():
        n = len(g) - 1
        w = tf * (log_n - math.log(max(1.0, df.get(" ".join(g), 1.0))))
        vec[n][g] = w
        norm[n] += w * w
    return vec, [math.sqrt(x) for x in norm], len(toks)


def cider_d(hyp, refs, sigma=6.0):
    vh, nh, lh = _vec(hyp)
    total = 0.0
    for r in refs:
        vr, nr, lr = _vec(r)
        s = 0.0
        for n in range(4):
            val = sum(min(w, vr[n][g]) * vr[n][g] for g, w in vh[n].items() if g in vr[n])
            if nh[n] and nr[n]:
                val /= nh[n] * nr[n]
            s += val * math.exp(-((lh - lr) ** 2) / (2 * sigma ** 2))
        total += s / 4
    return 10.0 * total / max(len(refs), 1)


_JUNK = re.compile(r"[=(){}\[\]/\\_<>|`]|\bimport\b|\.(?:jpe?g|png)\b", re.I)


def parse_candidates(text):
    """One caption per line.  Leading numbering / bullets / other non-letters are dropped;
    lines that look like code are discarded (the VLM occasionally leaks tool-call snippets
    such as "from PIL import Image" into its answer)."""
    out = []
    for line in (text or "").splitlines():
        line = re.sub(r"^[^A-Za-z]+", "", line).strip().strip('"').strip()
        if len(line.split()) >= 3 and not _JUNK.search(line):
            out.append(line)
    return out


def select(cands):
    """Return (best caption, scores); a single candidate is returned as is."""
    if len(cands) <= 1:
        return (cands[0] if cands else ""), [0.0] * len(cands)
    scores = [cider_d(c, cands[:i] + cands[i + 1:]) for i, c in enumerate(cands)]
    return cands[max(range(len(cands)), key=lambda i: (scores[i], -i))], scores


if __name__ == "__main__":
    _load()
    print(select(["A man riding a wave on top of a surfboard.", "A surfer rides a large wave in the ocean.",
                  "A man on a surfboard riding a wave.", "Person surfing.", "A surfer in a wetsuit catching a wave."]))
