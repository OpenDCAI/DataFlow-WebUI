"""Compute all metrics for 4b (relevance >= 4/5) and 3 (quality vs baseline).

Inputs (produced by the other scripts, under $EVAL_DATA):
  captions_ours.jsonl, captions_blip.jsonl, coco/items.jsonl       (image -> text)
  t2i_ours.jsonl, t2i_sdturbo.jsonl                               (text -> image)
  judge/*.jsonl                                                   (judge.py outputs)
Writes results/relevance_4b.json and results/quality_3.json.

Caption metrics: pycocoevalcap (PTB tokenizer, BLEU-4, METEOR 1.5, ROUGE-L, CIDEr-D),
CLIPScore / RefCLIPScore (Hessel et al. 2021: w=2.5, prefix "A photo depicts", here
with the locally available CLIP ViT-L/14).  Text->image: CLIPScore = 100*max(cos,0)
(torchmetrics convention), same CLIP model.  Significance: paired Wilcoxon signed-rank
on per-item scores + paired bootstrap 95% CI of the mean difference (10k resamples);
pairwise preference: two-sided sign test.
"""
import json
import os
import random
from collections import Counter
from pathlib import Path

import numpy as np
import torch
from PIL import Image
from scipy.stats import binomtest, wilcoxon

HERE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("EVAL_DATA", "/data/hrm/eval-data/modality_conversion_51114"))
CLIP_PATH = os.environ.get("CLIP_PATH", "/data/models/Clip/clip-vit-large-patch14")


def load(p):
    return [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]


def paired(a, b, n_boot=10000):
    a, b = np.asarray(a, float), np.asarray(b, float)
    d = a - b
    rng = np.random.default_rng(0)
    boots = d[rng.integers(0, len(d), (n_boot, len(d)))].mean(1)
    try:
        p = float(wilcoxon(a, b).pvalue) if np.any(d != 0) else 1.0
    except ValueError:
        p = 1.0
    return {"mean_a": float(a.mean()), "mean_b": float(b.mean()), "mean_diff": float(d.mean()),
            "ci95_diff": [float(np.percentile(boots, 2.5)), float(np.percentile(boots, 97.5))],
            "wilcoxon_p": p, "n": int(len(d)), "a_better": int((d > 0).sum()), "b_better": int((d < 0).sum())}


def judge_summary(tag):
    rows = load(DATA / "judge" / f"{tag}.jsonl")
    scores = [int(r["parsed"]["score"]) for r in rows if r.get("parsed") and "score" in r["parsed"]]
    return {"n": len(rows), "n_scored": len(scores), "mean": float(np.mean(scores)) if scores else None,
            "distribution": {str(k): Counter(scores).get(k, 0) for k in range(1, 6)},
            "share_ge4": float(np.mean([s >= 4 for s in scores])) if scores else None,
            "scores": {r["key"]: (int(r["parsed"]["score"]) if r.get("parsed") else None) for r in rows}}


class Clip:
    def __init__(self):
        from transformers import CLIPModel, CLIPProcessor
        self.dev = "cuda" if torch.cuda.is_available() else "cpu"
        self.model = CLIPModel.from_pretrained(CLIP_PATH).to(self.dev).eval()
        self.proc = CLIPProcessor.from_pretrained(CLIP_PATH)

    @torch.no_grad()
    def img(self, paths):
        out = []
        for i in range(0, len(paths), 16):
            ims = [Image.open(p).convert("RGB") for p in paths[i:i + 16]]
            x = self.proc(images=ims, return_tensors="pt").to(self.dev)
            out.append(torch.nn.functional.normalize(self.model.get_image_features(**x), dim=-1).cpu())
        return torch.cat(out)

    @torch.no_grad()
    def txt(self, texts):
        out = []
        for i in range(0, len(texts), 64):
            x = self.proc(text=texts[i:i + 64], return_tensors="pt", padding=True, truncation=True,
                          max_length=77).to(self.dev)
            out.append(torch.nn.functional.normalize(self.model.get_text_features(**x), dim=-1).cpu())
        return torch.cat(out)


def caption_metrics(items, caps, clip):
    from pycocoevalcap.bleu.bleu import Bleu
    from pycocoevalcap.cider.cider import Cider
    from pycocoevalcap.meteor.meteor import Meteor
    from pycocoevalcap.rouge.rouge import Rouge
    from pycocoevalcap.tokenizer.ptbtokenizer import PTBTokenizer

    ids = [it["id"] for it in items]
    tok = PTBTokenizer()
    gts = tok.tokenize({i: [{"caption": c} for c in it["references"]] for i, it in zip(ids, items)})
    res = tok.tokenize({i: [{"caption": caps[i]}] for i in ids})
    corpus, per = {}, {}
    b, bs = Bleu(4).compute_score(gts, res, verbose=0)
    corpus["BLEU-4"], per["BLEU-4"] = b[3], bs[3]
    for name, scorer in (("METEOR", Meteor()), ("ROUGE-L", Rouge()), ("CIDEr", Cider())):
        s, ss = scorer.compute_score(gts, res)
        corpus[name], per[name] = float(s), [float(x) for x in ss]
    # CLIPScore / RefCLIPScore
    keys = list(gts.keys())  # pycocoevalcap iterates in this order
    order = {k: n for n, k in enumerate(ids)}
    img = clip.img([items[order[k]]["image_path"] for k in keys])
    cand = clip.txt(["A photo depicts " + caps[k] for k in keys])
    cos = (img * cand).sum(-1).clamp(min=0)
    clip_s = (2.5 * cos).tolist()
    ref_s = []
    for n, k in enumerate(keys):
        refs = clip.txt(items[order[k]]["references"])
        rmax = float((refs @ cand[n]).max().clamp(min=0))
        c = clip_s[n]
        ref_s.append(2 * c * rmax / (c + rmax) if c + rmax > 0 else 0.0)
    per["CLIPScore"], per["RefCLIPScore"] = clip_s, ref_s
    corpus["CLIPScore"], corpus["RefCLIPScore"] = float(np.mean(clip_s)), float(np.mean(ref_s))
    per = {m: dict(zip(keys, v)) for m, v in per.items()}
    corpus["avg_words"] = float(np.mean([len(caps[i].split()) for i in ids]))
    return corpus, per


def main():
    items = load(DATA / "coco" / "items.jsonl")
    ours = {r["id"]: r["caption"] for r in load(DATA / "captions_ours.jsonl")}
    blip = {r["id"]: r["caption"] for r in load(DATA / "captions_blip.jsonl")}
    clip = Clip()
    c_ours, p_ours = caption_metrics(items, ours, clip)
    c_blip, p_blip = caption_metrics(items, blip, clip)
    ids = [it["id"] for it in items]
    cap_tests = {m: paired([p_ours[m][i] for i in ids], [p_blip[m][i] for i in ids]) for m in p_ours}

    # text -> image CLIPScore: ours (gpt-image-2 via SkillRoute) vs SD-Turbo, same prompts
    t_ours = {r["id"]: r for r in load(DATA / "t2i_ours.jsonl") if r.get("image_path")}
    t_sd = {r["id"]: r for r in load(DATA / "t2i_sdturbo.jsonl")}
    common = sorted(t_ours.keys() & t_sd.keys())
    prompts = clip.txt([t_ours[i]["prompt"] for i in common])
    cs_ours = (100 * (clip.img([t_ours[i]["image_path"] for i in common]) * prompts).sum(-1).clamp(min=0)).tolist()
    cs_sd = (100 * (clip.img([t_sd[i]["image_path"] for i in common]) * prompts).sum(-1).clamp(min=0)).tolist()

    # judge results
    j = {tag: judge_summary(tag) for tag in
         ("t2i_ours", "t2i_sdturbo", "i2t_ours", "i2t_blip", "mismatch_t2i", "mismatch_i2t")
         if (DATA / "judge" / f"{tag}.jsonl").exists()}

    def judge_pair(a, b):
        sa, sb = j[a]["scores"], j[b]["scores"]
        keys = [k for k in sa if sa[k] is not None and sb.get(k) is not None]
        return paired([sa[k] for k in keys], [sb[k] for k in keys])

    pref_rows = load(DATA / "judge" / "pref_ours_vs_blip.jsonl")
    wins = Counter()
    for r in pref_rows:
        w = (r.get("parsed") or {}).get("winner")
        if w in ("A", "B"):
            ours_first = not r["swap"]
            wins["ours" if (w == "A") == ours_first else "blip"] += 1
        else:
            wins["tie" if w == "tie" else "failed"] += 1
    decided = wins["ours"] + wins["blip"]
    pref = {**dict(wins), "n": len(pref_rows),
            "ours_win_rate_excl_ties": wins["ours"] / decided if decided else None,
            "sign_test_p": float(binomtest(wins["ours"], decided, 0.5).pvalue) if decided else None}

    strip = lambda d: {k: v for k, v in d.items() if k != "scores"}
    relevance = {
        "requirement": "5.1.1.1.4 (4) image->text / text->image relevance >= 4/5",
        "judge_model": os.environ.get("JUDGE_MODEL", "gpt-5.6-sol"),
        "text_to_image": {"system": "SkillRouteImageGenerator (gpt-5.4-mini routing/rewrite + gpt-image-2)",
                          "data": "PartiPrompts, 66 prompts (6 x 11 categories)", **strip(j["t2i_ours"]),
                          "pass": j["t2i_ours"]["mean"] >= 4},
        "image_to_text": {"system": "PromptedVQAGenerator (gpt-5.4-mini)",
                          "data": "COCO Karpathy test, 100 images", **strip(j["i2t_ours"]),
                          "pass": j["i2t_ours"]["mean"] >= 4},
        "judge_sanity_mismatched": {k: strip(j[k]) for k in ("mismatch_t2i", "mismatch_i2t") if k in j},
        "baselines_same_judge": {k: strip(j[k]) for k in ("t2i_sdturbo", "i2t_blip") if k in j},
        "t2i_per_category_mean": {
            cat: float(np.mean([j["t2i_ours"]["scores"][i] for i in t_ours if t_ours[i]["category"] == cat
                                and j["t2i_ours"]["scores"].get(i) is not None]))
            for cat in sorted({r["category"] for r in t_ours.values()})},
    }
    quality = {
        "requirement": "5.1.1.1.4 (3) generation quality: automatic metrics significantly better than mainstream baseline",
        "image_captioning": {
            "data": "COCO Karpathy test, 100 images x 5 references",
            "ours": "harness PromptedVQAGenerator + gpt-5.4-mini (zero-shot, COCO-style instruction)",
            "baseline": "BLIP base captioning (Salesforce/blip-image-captioning-base, finetuned on COCO)",
            "corpus_ours": c_ours, "corpus_baseline": c_blip,
            "paired_tests_ours_minus_baseline": cap_tests,
            "judge_relevance_ours_vs_baseline": judge_pair("i2t_ours", "i2t_blip") if "i2t_blip" in j else None,
            "judge_pairwise_preference": pref,
        },
        "text_to_image": {
            "data": f"PartiPrompts, {len(common)} prompts",
            "ours": "harness SkillRouteImageGenerator (gpt-image-2)",
            "baseline": "SD-Turbo (stabilityai/sd-turbo, 512px, 1 step)",
            "clipscore": paired(cs_ours, cs_sd),
            "judge_relevance_ours_vs_baseline": judge_pair("t2i_ours", "t2i_sdturbo") if "t2i_sdturbo" in j else None,
        },
        "clip_model": CLIP_PATH,
    }
    (HERE / "results" / "relevance_4b.json").write_text(json.dumps(relevance, ensure_ascii=False, indent=2) + "\n")
    (HERE / "results" / "quality_3.json").write_text(json.dumps(quality, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"relevance": relevance, "quality": quality}, ensure_ascii=False, indent=1))
    # small sample file for the README
    sample = [{"id": i, "ours": ours[i], "blip": blip[i], "reference_0": it["references"][0]}
              for i, it in list(zip(ids, items))[:8]]
    (HERE / "results" / "caption_samples.json").write_text(json.dumps(sample, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
