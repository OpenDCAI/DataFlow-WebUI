"""Run both models on the same frozen Chinese inputs, score, and compare."""
import argparse
import csv
import json
import os
from pathlib import Path
import subprocess
import sys

from zhitu.io import sha256


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("root", "base", "zhitu", "judge", "output"):
        parser.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args()
    package = Path(__file__).resolve().parent
    root, base, model, judge, out = (p.resolve() for p in
                                     (args.root, args.base, args.zhitu, args.judge, args.output))
    protocol = json.loads((package / "metadata/evaluation_protocol.json").read_text(encoding="utf-8"))
    expected = {model / "model.safetensors": protocol["models"]["zhitu"]["weights_sha256"]}
    expected.update({base / name: digest for name, digest in protocol["models"]["base"]["weights_sha256"].items()})
    expected.update({judge / name: digest for name, digest in protocol["models"]["judge"]["weights_sha256"].items()})
    for path, digest in expected.items():
        if sha256(path) != digest:
            raise ValueError(f"Model weights differ from the release: {path.name}")
    if not (base / "config.json").is_file():
        raise FileNotFoundError(f"Base model config missing: {base}")
    out.mkdir(parents=True, exist_ok=True)
    protocol_stamp = out / "evaluation_protocol.sha256"
    protocol_digest = sha256(package / "metadata/evaluation_protocol.json")
    if protocol_stamp.exists():
        if protocol_stamp.read_text(encoding="ascii").strip() != protocol_digest:
            raise ValueError("These outputs use a different protocol. Choose a new --output directory.")
    elif any(out.glob("*.predictions.jsonl")) or any(out.glob("*.scores.jsonl")):
        raise ValueError("Existing outputs have no protocol identifier. Choose a new --output directory.")
    else:
        protocol_stamp.write_text(protocol_digest, encoding="ascii")
    env = dict(os.environ, VLLM_ENABLE_V1_MULTIPROCESSING="0")

    def run(module, *arguments):
        subprocess.run([sys.executable, "-m", "zhitu." + module, *map(str, arguments)],
                       check=True, env=env, cwd=package)

    reports = []
    for label, checkpoint in (("base", base), ("zhitu", model)):
        predictions = out / (label + ".predictions.jsonl")
        scores = out / (label + ".scores.jsonl")
        report = out / (label + ".report.json")
        run("generate", "--root", root, "--label", label, "--language", "zh",
            "--model", checkpoint, "--base", base, "--output", predictions)
        run("score", "--root", root, "--predictions", predictions, "--judge", judge, "--output", scores)
        run("report", "--root", root, "--scores", scores, "--output", report)
        result = json.loads(report.read_text(encoding="utf-8"))
        values = {r["benchmark"]: r["accuracy"] for r in result["table"]}
        reports.append({**values, **result["means"]})
    baseline, sft = reports
    with (out / "comparison.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["benchmark", "base_pct", "zhitu_pct", "delta_pp", "relative_gain_pct"])
        for key, a in baseline.items():
            b = sft[key]
            writer.writerow([key, a, b, b - a, (b - a) * 100 / a if a else ""])
    print(out / "comparison.csv")


if __name__ == "__main__":
    main()
