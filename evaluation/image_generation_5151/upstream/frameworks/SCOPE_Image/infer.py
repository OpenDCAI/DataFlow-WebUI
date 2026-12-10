"""Run the SCOPE_Image codex workflow on a single prompt (one-shot image gen).

Usage:
    python infer.py --prompt "一只戴宇航员头盔的柴犬，正弦函数海报风格"
    python infer.py --prompt-file prompt.txt --run-id my_case
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

REPO_ROOT = Path(__file__).resolve().parent
SRC_ROOT = REPO_ROOT / "src"


def load_dotenv_gaps(env: dict[str, str]) -> None:
    """Fill env gaps from .env; existing env wins."""
    dotenv = REPO_ROOT / ".env"
    if not dotenv.is_file():
        return
    for raw in dotenv.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        env.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def prepare_codex_env() -> dict[str, str]:
    env = dict(os.environ)
    load_dotenv_gaps(env)
    # venv python first on PATH so `python -m scope_image.*` inside codex works
    env["PATH"] = str(Path(sys.executable).parent.resolve()) + os.pathsep + env.get("PATH", "")
    env["PYTHONPATH"] = str(SRC_ROOT) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    # relay is direct-connect; corporate proxies 502 it
    hosts = {urlparse(env.get(key, "")).hostname for key in ("SCOPE_IMAGE_BASE_URL", "SCOPE_CODEX_BASE_URL")}
    hosts.discard(None)
    if hosts:
        merged = ",".join(sorted({h.strip() for h in env.get("no_proxy", "").split(",") if h.strip()} | hosts))
        env["no_proxy"] = merged
        env["NO_PROXY"] = merged
    return env


def resolve_codex_bin() -> str:
    import shutil
    resolved = os.environ.get("CODEX_BIN") or shutil.which("codex")
    if not resolved:
        raise FileNotFoundError("Unable to locate Codex CLI. Set CODEX_BIN or add codex to PATH.")
    return resolved


def build_task_prompt(*, run_dir: Path) -> str:
    case_path = shlex.quote(str(run_dir))
    return f"""You are running one SCOPE_Image case with the full Codex-owned workflow.

Repository: {REPO_ROOT}
Top-level skill: .codex/skills/scope-agentic-generation/SKILL.md
Run directory: {case_path}
Workflow variant: single_shot_image
The exact user prompt is stored in {case_path}/prompt.txt — read it from there, never retype or translate it.

Hard rules:
- Do not edit source files, documentation, configs, or skill files.
- Write all case artifacts under the run directory.
- This is a prompt-only case: there are no input or reference images.
- SINGLE GENERATION: run the generate stage exactly once. There is no verify, no repair, no retrieve, and no retry of generate.
- Follow the ownership rule in the main skill: the parent writes decomposition.input.json and synthesis.input.json; scope-reasoner owns reasoning.input.json.

Required execution:
1. Read the exact prompt from {case_path}/prompt.txt.
2. Write {case_path}/decomposition.input.json with keys entities, constraints, unknowns.
   - They cannot all be empty; if uncertain, put unresolved items into unknowns (kind: semantic_reasoning).
   - Before running decompose, self-check: len(entities)+len(constraints)+len(unknowns) > 0.
3. Run decompose with the exact prompt text:
   python -m scope_image.cli.stage --stage decompose --prompt "$(cat {case_path}/prompt.txt)" --decomposition-json {case_path}/decomposition.input.json --state {case_path}/state.json --output-dir {case_path}
4. If state.unknowns has any open semantic_reasoning item, run the scope-reasoner branch (it owns reasoning.input.json and the reason stage). Otherwise skip reason.
5. Write {case_path}/synthesis.input.json (final_prompt in the same language as the prompt, preserving every constraint) and run synthesize.
6. Run generate EXACTLY ONCE:
   python -m scope_image.cli.stage --stage generate --state {case_path}/state.json --output-dir {case_path}
7. Run finalize and then:
   python -m scope_image.cli.evaluate --run-dir {case_path}

Completion requirements:
- {run_dir}/state.json exists.
- {run_dir}/final_prompt.txt exists.
- {run_dir}/metrics.json exists and its image_path points at an existing image.
- Final response briefly reports the run directory, the generated image path, and the metrics path.
"""


def pick_image(run_dir: Path) -> Path | None:
    for name in ("metrics.json", "state.json"):
        path = run_dir / name
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        value = str(data.get("image_path") or data.get("last_image_path") or "").strip()
        if value:
            candidate = Path(value)
            if not candidate.is_absolute():
                candidate = REPO_ROOT / candidate
            if candidate.is_file():
                return candidate
    images = sorted(run_dir.glob("iteration_*.image.*"))
    return images[-1] if images else None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--prompt", default="A book floating in the sky, creative and cool concept, make it look artistic and dreamy.")
    parser.add_argument("--prompt-file", default=None, help="Read the prompt from a file (one line)")
    parser.add_argument("--run-id", default="demo")
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--timeout-seconds", type=int, default=900)
    parser.add_argument("--codex-provider", default=os.getenv("SCOPE_CODEX_PROVIDER", ""))
    parser.add_argument("--codex-model", default=None, help="Default: SCOPE_CODEX_MODEL from .env")
    parser.add_argument("--codex-sandbox", default="",
                        help="Optional --sandbox mode passed to codex exec; empty = codex config default")
    args = parser.parse_args()

    prompt = Path(args.prompt_file).read_text(encoding="utf-8").strip() if args.prompt_file else args.prompt
    run_dir = (args.output_dir or (REPO_ROOT / "outputs" / args.run_id)).resolve()
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "prompt.txt").write_text(prompt, encoding="utf-8")

    env = prepare_codex_env()
    model = args.codex_model or env.get("SCOPE_CODEX_MODEL", "gpt-6-sol")
    task = build_task_prompt(run_dir=run_dir)
    (run_dir / "codex_task.prompt.md").write_text(task, encoding="utf-8")

    command = [resolve_codex_bin(), "exec", "--cd", str(REPO_ROOT), "--skip-git-repo-check",
               "--output-last-message", str(run_dir / "codex_last_message.md")]
    if args.codex_sandbox:
        command.extend(["--sandbox", args.codex_sandbox])
    command.extend(["--model", model])
    if args.codex_provider:
        command.extend(["-c", f"model_provider={args.codex_provider}"])
    command.append("-")

    print(f"Prompt: {prompt}")
    print(f"Run dir: {run_dir}")
    print(f"codex: {model} @ {args.codex_provider}\n")
    completed = subprocess.run(
        command, input=task, text=True, encoding="utf-8",
        cwd=str(REPO_ROOT), env=env, capture_output=True,
        timeout=args.timeout_seconds if args.timeout_seconds > 0 else None,
    )
    (run_dir / "codex_stdout.log").write_text(completed.stdout or "", encoding="utf-8")
    (run_dir / "codex_stderr.log").write_text(completed.stderr or "", encoding="utf-8")

    image_path = pick_image(run_dir)
    if image_path is None or not (run_dir / "metrics.json").is_file():
        print(f"FAILED (see {run_dir}/codex_stdout.log)")
        return 1
    print(f"OK: {image_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
