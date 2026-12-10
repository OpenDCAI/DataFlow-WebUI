"""Shared helpers for running SCOPE_Video benchmark inference (codex-driven).

Adapted from SCOPE's scope_bench_common.py for the single-shot video fork.
Each benchmark sample is dispatched as one independent `codex exec` run of
the scope-agentic-generation skill; the generated video is collected into
the layout Sci-VBench's run_vt.py expects (<root>/<model>/<id>.mp4).
"""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

REPO_ROOT = Path(__file__).resolve().parent
SRC_ROOT = REPO_ROOT / "src"


def load_jsonl(path: str | Path) -> list[dict[str, Any]]:
    records = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                records.append(json.loads(line))
    return records


def load_dotenv_gaps(env: dict[str, str], dotenv_path: Path) -> None:
    """Fill env gaps from a KEY=VALUE .env file; existing env wins."""
    if not dotenv_path.is_file():
        return
    for raw_line in dotenv_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in env:
            env[key] = value


def prepare_codex_env(python_bin: str | None = None) -> dict[str, str]:
    """Environment for codex exec: SCOPE_Video .env values, venv python first
    on PATH (so `python -m scope_video.cli.*` inside codex uses the right
    venv), src on PYTHONPATH (works even without an editable install), and
    no_proxy covering every configured relay host (corporate proxies 502
    direct-IP relay calls)."""
    env = dict(os.environ)
    load_dotenv_gaps(env, REPO_ROOT / ".env")

    python = Path(python_bin or sys.executable)
    if python.parent.is_dir():
        env["PATH"] = str(python.parent.resolve()) + os.pathsep + env.get("PATH", "")

    env["PYTHONPATH"] = str(SRC_ROOT) + (
        os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
    )

    hosts = {
        urlparse(env.get(key, "")).hostname
        for key in ("SCOPE_VIDEO_BASE_URL", "SCOPE_CODEX_BASE_URL")
    }
    hosts.discard(None)
    if hosts:
        current = {h.strip() for h in env.get("no_proxy", env.get("NO_PROXY", "")).split(",") if h.strip()}
        merged = ",".join(sorted(current | hosts))
        env["no_proxy"] = merged
        env["NO_PROXY"] = merged
    return env


def resolve_codex_bin(codex_bin: str) -> str:
    explicit = str(codex_bin or "").strip()
    if explicit and explicit != "codex":
        return explicit
    import shutil

    resolved = os.environ.get("CODEX_BIN") or shutil.which("codex")
    if not resolved:
        raise FileNotFoundError(
            "Unable to locate Codex CLI. Set CODEX_BIN, pass --codex-bin, or add codex to PATH."
        )
    return resolved


def build_codex_command(
    *,
    codex_bin: str,
    model: str,
    provider: str,
    run_dir: Path,
    extra_args: list[str] | None = None,
    sandbox: str = "",
) -> list[str]:
    command = [
        codex_bin,
        "exec",
        "--cd",
        str(REPO_ROOT),
        "--skip-git-repo-check",
        "--output-last-message",
        str(run_dir / "codex_last_message.md"),
    ]
    if sandbox:
        command.extend(["--sandbox", sandbox])
    if model:
        command.extend(["--model", model])
    if provider:
        command.extend(["-c", f"model_provider={provider}"])
    command.extend(extra_args or [])
    command.append("-")
    return command


def build_case_prompt(*, case_id: str, run_dir: Path) -> str:
    case_path = shlex.quote(str(run_dir))
    return f"""You are running one SCOPE_Video benchmark case with the full Codex-owned workflow.

Repository: {REPO_ROOT}
Top-level skill: .codex/skills/scope-agentic-generation/SKILL.md
Case id: {case_id}
Run directory: {case_path}
Workflow variant: single_shot_video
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
   python -m scope_video.cli.stage --stage decompose --prompt "$(cat {case_path}/prompt.txt)" --decomposition-json {case_path}/decomposition.input.json --state {case_path}/state.json --output-dir {case_path}
4. If state.unknowns has any open semantic_reasoning item, run the scope-reasoner branch (it owns reasoning.input.json and the reason stage). Otherwise skip reason.
5. Write {case_path}/synthesis.input.json (final_prompt must be in the same language as the prompt, preserve every constraint, single continuous shot) and run synthesize.
6. Run generate EXACTLY ONCE:
   python -m scope_video.cli.stage --stage generate --state {case_path}/state.json --output-dir {case_path}
7. Run finalize and then:
   python -m scope_video.cli.evaluate --run-dir {case_path}

Completion requirements:
- {run_dir}/state.json exists.
- {run_dir}/final_prompt.txt exists.
- {run_dir}/metrics.json exists and its video_path points at an existing mp4.
- Final response briefly reports case_id, run_dir, the generated video path, and the metrics path.
"""


def pick_best_video(run_dir: Path) -> Path | None:
    """Best video of a finished run: metrics -> state -> newest iteration file."""
    for name in ("metrics.json", "state.json"):
        path = run_dir / name
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        for key in ("video_path", "best_image_path", "last_image_path"):
            value = str(data.get(key, "")).strip()
            if not value:
                continue
            candidate = Path(value)
            if not candidate.is_absolute():
                candidate = REPO_ROOT / candidate
            if candidate.is_file() and candidate.suffix == ".mp4":
                return candidate
    iterations = sorted(run_dir.glob("iteration_*.mp4"))
    return iterations[-1] if iterations else None


def run_scope_video_case(
    *,
    case_id: str,
    prompt: str,
    run_dir: Path,
    codex_env: dict[str, str],
    codex_bin: str,
    model: str,
    provider: str,
    timeout_seconds: int,
    extra_args: list[str] | None = None,
    sandbox: str = "",
) -> Path | None:
    """Run one SCOPE_Video codex case; return the generated video path."""
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "prompt.txt").write_text(prompt, encoding="utf-8")
    task = build_case_prompt(case_id=case_id, run_dir=run_dir)
    (run_dir / "codex_task.prompt.md").write_text(task, encoding="utf-8")

    command = build_codex_command(
        codex_bin=codex_bin, model=model, provider=provider, run_dir=run_dir,
        extra_args=extra_args, sandbox=sandbox,
    )
    try:
        completed = subprocess.run(
            command,
            input=task,
            text=True,
            encoding="utf-8",
            cwd=str(REPO_ROOT),
            env=codex_env,
            capture_output=True,
            timeout=timeout_seconds if timeout_seconds > 0 else None,
        )
        (run_dir / "codex_stdout.log").write_text(completed.stdout or "", encoding="utf-8")
        (run_dir / "codex_stderr.log").write_text(completed.stderr or "", encoding="utf-8")
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        (run_dir / "codex_stdout.log").write_text(stdout, encoding="utf-8")
        (run_dir / "codex_stderr.log").write_text(
            stderr + f"\ncodex task timed out after {timeout_seconds} seconds\n", encoding="utf-8"
        )
        return None

    video_path = pick_best_video(run_dir)
    if not (run_dir / "metrics.json").is_file() or video_path is None:
        return None
    return video_path


def progress_iter(pending: list, total: int, desc: str):
    """tqdm if available, otherwise a plain counter."""
    try:
        from tqdm import tqdm

        return tqdm(pending, total=total, desc=desc)
    except ImportError:

        class _Plain:
            def __init__(self, items):
                self._items = items
                self._n = 0

            def __iter__(self):
                for item in self._items:
                    yield item
                    self._n += 1
                    print(f"{desc}: {self._n}/{total}", flush=True)

        return _Plain(pending)
