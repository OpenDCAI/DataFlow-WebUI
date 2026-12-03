"""Round 2 analysis for metric (3).

  python analyze_round2.py caption dev            # compare all r2/captions_*_dev.jsonl with BLIP on the dev split
  python analyze_round2.py caption test <variant> # frozen variant vs round-1 BLIP captions on the 100 test images
  python analyze_round2.py t2i                    # PickScore / HPS v2.1 / ImageReward / CLIPScore, ours vs SD-Turbo

Caption metrics are computed exactly as in round 1 (analyze.caption_metrics: pycocoevalcap
PTB tokenizer, BLEU-4, METEOR, ROUGE-L, CIDEr-D with document frequencies from the 100
evaluated images, CLIPScore/RefCLIPScore with CLIP ViT-L/14) plus SPICE (pycocoevalcap,
needs Java) when it runs.  Significance: paired Wilcoxon signed-rank + paired bootstrap 95%
CI of the mean difference (analyze.paired), identical to round 1.
Results are merged into results/quality_3_round2.json.
"""
import json
import sys
from pathlib import Path

import numpy as np

from analyze import DATA, HERE, Clip, caption_metrics, load, paired

OUT = HERE / "results" / "quality_3_round2.json"


NASHORN = DATA / "models" / "nashorn"  # nashorn-core 15.4 + asm 7.3.1 from Maven Central (see README)


def spice(items, caps):
    """Per-image SPICE F-score (Anderson et al. 2016) with the SPICE 1.0 jar bundled in
    pycocoevalcap, same input as pycocoevalcap's Spice (PTB-tokenized refs/candidate,
    corpus score = mean of per-image F).  SPICE 1.0 needs the Nashorn JS engine, which
    was removed from Java 15+ (the server has Java 21), so we call the jar ourselves with
    the standalone Nashorn on the classpath (pycocoevalcap itself is not modified) and
    without the LMDB cache.  Returns (None, None) if SPICE cannot run."""
    import subprocess
    import tempfile
    try:
        import pycocoevalcap.spice as sp
        from pycocoevalcap.tokenizer.ptbtokenizer import PTBTokenizer
        sdir = Path(sp.__file__).parent
        ids = [it["id"] for it in items]
        tok = PTBTokenizer()
        gts = tok.tokenize({i: [{"caption": c} for c in it["references"]] for i, it in zip(ids, items)})
        res = tok.tokenize({i: [{"caption": caps[i]}] for i in ids})
        data = [{"image_id": k, "test": res[k][0], "refs": gts[k]} for k in sorted(gts)]
        with tempfile.TemporaryDirectory(dir=DATA / "r2") as tmp:
            inp, out = Path(tmp) / "in.json", Path(tmp) / "out.json"
            inp.write_text(json.dumps(data))
            cp = f"{sdir / 'spice-1.0.jar'}:{sdir / 'lib'}/*:{NASHORN}/*"
            subprocess.run(["java", "-Xmx8G", "-cp", cp, "edu.anu.spice.SpiceScorer", str(inp),
                            "-out", str(out), "-subset", "-silent"], check=True, cwd=sdir,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            results = json.loads(out.read_text())
        per = {r["image_id"]: float(r["scores"]["All"]["f"]) for r in results}
        return float(np.mean(list(per.values()))), per
    except Exception as e:  # noqa: BLE001
        print("SPICE unavailable:", repr(e)[:300])
        return None, None


def score_system(items, caps, clip):
    corpus, per = caption_metrics(items, caps, clip)
    s, ps = spice(items, caps)
    if s is not None:
        corpus["SPICE"], per["SPICE"] = s, ps
    return corpus, per


def compare(items, a, b, clip):
    ca, pa = score_system(items, a, clip)
    cb, pb = score_system(items, b, clip)
    ids = [it["id"] for it in items]
    tests = {m: paired([pa[m][i] for i in ids], [pb[m][i] for i in ids]) for m in pa if m in pb}
    return ca, cb, tests


def table(ca, cb, tests, la, lb):
    print(f"{'metric':<13}{la:>10}{lb:>10}   diff   [95% CI]          wilcoxon_p  a>b/b>a")
    for m, t in tests.items():
        print(f"{m:<13}{ca[m]:>10.4f}{cb[m]:>10.4f} {t['mean_diff']:+.4f} [{t['ci95_diff'][0]:+.3f},{t['ci95_diff'][1]:+.3f}]"
              f"  {t['wilcoxon_p']:.2e}   {t['a_better']}/{t['b_better']}")
    print(f"avg_words    {ca['avg_words']:>10.2f}{cb['avg_words']:>10.2f}")


def merge(key, value):
    obj = json.loads(OUT.read_text()) if OUT.exists() else {
        "requirement": "5.1.1.1.4 (3) generation quality: automatic metrics significantly better than "
                       "mainstream baseline -- round 2"}
    obj[key] = value
    OUT.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")
    print("wrote", OUT)


def caption(split, variant=None):
    clip = Clip()
    if split == "dev":
        items = load(DATA / "coco_dev" / "items.jsonl")
        blip = {r["id"]: r["caption"] for r in load(DATA / "r2" / "captions_blip_dev.jsonl")}
        dev = {}
        for f in sorted((DATA / "r2").glob("captions_*_dev.jsonl")):
            name = f.stem[len("captions_"):-len("_dev")]
            if name == "blip":
                continue
            caps = {r["id"]: r["caption"] for r in load(f)}
            ca, cb, tests = compare(items, caps, blip, clip)
            print(f"\n=== dev: {name} vs BLIP-base")
            table(ca, cb, tests, name[:10], "BLIP")
            dev[name] = {"corpus": ca, "corpus_blip": cb, "paired_tests_minus_blip": tests}
        merge("caption_dev_selection", {
            "data": "COCO Karpathy val, 100 images (seed 51114), disjoint from test", "variants": dev})
    else:
        items = load(DATA / "coco" / "items.jsonl")
        ours = {r["id"]: r["caption"] for r in load(DATA / "r2" / f"captions_{variant}_test.jsonl")}
        blip = {r["id"]: r["caption"] for r in load(DATA / "captions_blip.jsonl")}  # round-1 baseline captions
        r1 = {r["id"]: r["caption"] for r in load(DATA / "captions_ours.jsonl")}     # round-1 platform captions
        ca, cb, tests = compare(items, ours, blip, clip)
        print(f"\n=== test: {variant} vs BLIP-base")
        table(ca, cb, tests, variant[:10], "BLIP")
        c1, _, tests_r1 = compare(items, r1, blip, clip)  # round-1 numbers incl. SPICE, for reference
        merge("image_captioning", {
            "data": "COCO Karpathy test, the same 100 images x 5 references as round 1",
            "ours": f"harness PromptedVQAGenerator, variant '{variant}' (frozen on dev), see results/caption_r2_run_{variant}_test.json",
            "baseline": "BLIP-base captions from round 1 (unchanged, $EVAL_DATA/captions_blip.jsonl)",
            "corpus_ours": ca, "corpus_baseline": cb, "paired_tests_ours_minus_baseline": tests,
            "round1_platform_recomputed": {"corpus": c1, "paired_tests_minus_baseline": tests_r1},
        })
        sample = [{"id": i, "ours_round2": ours[i], "ours_round1": r1[i], "blip": blip[i],
                   "reference_0": it["references"][0]} for i, it in [(it["id"], it) for it in items][:8]]
        (HERE / "results" / "caption_samples_round2.json").write_text(json.dumps(sample, ensure_ascii=False, indent=2) + "\n")


def t2i():
    import t2i_rewards as R
    t_ours = {r["id"]: r for r in load(DATA / "t2i_ours.jsonl") if r.get("image_path")}
    t_sd = {r["id"]: r for r in load(DATA / "t2i_sdturbo.jsonl")}
    ids = sorted(t_ours.keys() & t_sd.keys())
    prompts = [t_ours[i]["prompt"] for i in ids]
    res = {"data": f"PartiPrompts, {len(ids)} prompts (round-1 images, no regeneration)",
           "ours": "harness SkillRouteImageGenerator (gpt-image-2), round-1 images",
           "baseline": "SD-Turbo (stabilityai/sd-turbo, 512px, 1 step), round-1 images",
           "note": "all scores use the ORIGINAL PartiPrompts prompt, not the rewritten prompt"}
    per = {}
    for name, scorer in R.SCORERS.items():
        a = scorer([t_ours[i]["image_path"] for i in ids], prompts)
        b = scorer([t_sd[i]["image_path"] for i in ids], prompts)
        per[name] = {"ours": dict(zip(ids, a)), "sdturbo": dict(zip(ids, b))}
        res[name] = paired(a, b)
        print(name, json.dumps(res[name]))
        R.free()
    res["models"] = R.MODEL_INFO
    merge("text_to_image", res)
    (DATA / "r2" / "t2i_rewards_per_prompt.json").write_text(json.dumps(per, indent=1))


if __name__ == "__main__":
    if sys.argv[1] == "caption":
        caption(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
    else:
        t2i()
