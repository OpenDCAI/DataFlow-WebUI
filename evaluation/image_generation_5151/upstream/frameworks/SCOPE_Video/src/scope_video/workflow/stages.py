"""SCOPE_Video stage functions (single-shot fork).

Kept stages: decompose, reason, synthesize, generate, finalize.
Removed from upstream SCOPE: retrieve (no search backend), verify and repair
(single-generation policy — the video model is called exactly once per run).
"""
from __future__ import annotations

import json
import unicodedata
from dataclasses import asdict
from pathlib import Path

from scope_video.contracts.state import (
    ScopeCaseState,
    parse_decomposition_payload,
    parse_reasoning_payload,
    parse_synthesis_payload,
)
from scope_video.runtime.settings import get_runtime_settings
from scope_video.runtime.video_backend import generate_video_bytes
from scope_video.workflow.config import MODEL_NAME


def run_decompose_stage(
    *,
    prompt: str,
    state_path: str | Path,
    output_dir: str | Path,
    decomposition_payload: dict | None = None,
    benchmark_input: dict | None = None,
    benchmark_input_path: str | Path | None = None,
) -> ScopeCaseState:
    output_root = Path(output_dir)
    output_root.mkdir(parents=True, exist_ok=True)
    state = ScopeCaseState(prompt=prompt, model_name=MODEL_NAME)
    state.run_config = get_runtime_settings().describe()
    _write_stage_artifact(
        state=state,
        state_path=state_path,
        filename="run_config.json",
        kind="run_config",
        payload=state.run_config,
    )
    if decomposition_payload is None:
        raise ValueError("decompose requires --decomposition-json")
    decomposition = parse_decomposition_payload(decomposition_payload)
    state.entities = list(decomposition.entities)
    state.constraints = list(decomposition.constraints)
    state.unknowns = list(decomposition.unknowns)
    if not state.entities and not state.constraints and not state.unknowns:
        raise ValueError(
            "decomposition must include at least one item across entities/constraints/unknowns"
        )
    if benchmark_input is not None:
        _bind_benchmark_input(
            state=state,
            benchmark_input=benchmark_input,
            benchmark_input_path=benchmark_input_path,
            state_path=state_path,
        )
    state.stage_trace.append("decompose")
    _write_stage_artifact(
        state=state,
        state_path=state_path,
        filename="decomposition.json",
        kind="decomposition",
        payload={
            "prompt": state.prompt,
            "source": "agent_json",
            "entities": [asdict(item) for item in state.entities],
            "constraints": [asdict(item) for item in state.constraints],
            "unknowns": [asdict(item) for item in state.unknowns],
        },
    )
    save_state(state, state_path)
    return state


def run_reason_stage(
    *,
    state_path: str | Path,
    reasoning_payload: dict | None = None,
) -> ScopeCaseState:
    state = load_state(state_path)
    reasoning_unknowns = _active_unknowns(state.unknowns, kind="semantic_reasoning")
    if reasoning_unknowns:
        if reasoning_payload is None:
            raise ValueError("reason requires --reasoning-json")
        reasoning_resolutions = parse_reasoning_payload(
            reasoning_payload,
            available_unknowns=reasoning_unknowns,
        )
        source = "agent_json"
        state.reasoning_resolutions = _upsert_resolutions(state.reasoning_resolutions, reasoning_resolutions)
        state.unknowns = _mark_unknowns_resolved(state.unknowns, reasoning_resolutions, stage="reason")
        state.stage_trace.append("reason")
        triggered = True
    else:
        if reasoning_payload is not None:
            raise ValueError("reasoning payload was provided but state has no semantic_reasoning unknowns")
        state.stage_trace.append("reason:skipped:no_semantic_reasoning_unknown")
        triggered = False
        source = "stage_skip"
        reasoning_resolutions = []
    _write_stage_artifact(
        state=state,
        state_path=state_path,
        filename="reasoning.json",
        kind="reasoning",
        payload={
            "source": source,
            "triggered": triggered,
            "unknowns": [asdict(item) for item in reasoning_unknowns],
            "reasoning_resolutions": [asdict(item) for item in reasoning_resolutions],
            "resolved_unknown_ids": [item.unknown_id for item in reasoning_resolutions],
            "skip_reason": "" if triggered else "no_semantic_reasoning_unknown",
        },
    )
    save_state(state, state_path)
    return state


def run_synthesize_stage(
    *,
    state_path: str | Path,
    synthesis_payload: dict | None = None,
) -> ScopeCaseState:
    state = load_state(state_path)
    notes = _collect_resolution_notes(state)
    if synthesis_payload is None:
        raise ValueError("synthesize requires --synthesis-json")
    synthesis_plan = parse_synthesis_payload(synthesis_payload)
    state.final_prompt = synthesis_plan.final_prompt
    synthesis_notes = synthesis_plan.synthesis_notes
    source = "agent_json"
    state.stage_trace.append("synthesize")
    state.verification_unknowns = []
    state.unknowns = _consume_resolved_unknowns(state.unknowns)
    _write_stage_artifact(
        state=state,
        state_path=state_path,
        filename="synthesis.json",
        kind="synthesis",
        payload={
            "source": source,
            "prompt": state.prompt,
            "notes": notes,
            "reasoning_resolutions": [asdict(item) for item in state.reasoning_resolutions],
            "synthesis_notes": synthesis_notes,
            "final_prompt": state.final_prompt,
        },
    )
    save_state(state, state_path)
    return state


def run_generate_stage(
    *,
    state_path: str | Path,
    output_dir: str | Path,
) -> ScopeCaseState:
    """Generate the video — the ONE and only generation call of the run."""
    state = load_state(state_path)
    settings = get_runtime_settings()
    output_root = Path(output_dir)
    output_root.mkdir(parents=True, exist_ok=True)
    state.iteration += 1
    prompt = state.final_prompt or state.prompt
    video_bytes = generate_video_bytes(prompt=prompt, settings=settings.video_gen)
    video_path = output_root / f"iteration_{state.iteration:02d}.mp4"
    video_path.write_bytes(video_bytes)
    # Legacy state field name kept for contract compatibility; it points at
    # the generated .mp4 artifact of this run.
    state.last_image_path = str(video_path)
    state.add_artifact("video", video_path)
    state.stage_trace.append("generate")
    _write_stage_artifact(
        state=state,
        state_path=state_path,
        filename="generation.json",
        kind="generation",
        payload={
            "iteration": state.iteration,
            "video_path": str(video_path),
            "prompt": prompt,
            "backend": settings.video_gen.provider,
            "model": settings.video_gen.model,
            "duration": settings.video_gen.duration,
            "resolution": settings.video_gen.resolution,
            "ratio": settings.video_gen.ratio,
        },
    )
    save_state(state, state_path)
    return state


def write_final_prompt(*, state_path: str | Path, output_dir: str | Path) -> ScopeCaseState:
    state = load_state(state_path)
    output_root = Path(output_dir)
    output_root.mkdir(parents=True, exist_ok=True)
    final_prompt_path = output_root / "final_prompt.txt"
    final_prompt_path.write_text(state.final_prompt or state.prompt, encoding="utf-8")
    state.add_artifact("final_prompt", final_prompt_path)
    state.stage_trace.append("finalize")
    _write_stage_artifact(
        state=state,
        state_path=state_path,
        filename="finalization.json",
        kind="finalization",
        payload={
            "final_prompt_path": str(final_prompt_path),
            "final_prompt": state.final_prompt or state.prompt,
            "video_path": state.last_image_path,
            "iteration": state.iteration,
        },
    )
    save_state(state, state_path)
    return state


def load_state(state_path: str | Path) -> ScopeCaseState:
    path = Path(state_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    return ScopeCaseState.from_dict(data)


def save_state(state: ScopeCaseState, state_path: str | Path) -> None:
    path = Path(state_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")


def _write_stage_artifact(
    *,
    state: ScopeCaseState,
    state_path: str | Path,
    filename: str,
    kind: str,
    payload: dict,
) -> Path:
    path = Path(state_path).parent / filename
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    state.add_artifact(kind, path)
    return path


def _active_unknowns(unknowns: list, *, kind: str) -> list:
    return [item for item in unknowns if item.kind == kind and item.status == "open"]


def _mark_unknowns_resolved(unknowns: list, resolutions: list, *, stage: str) -> list:
    resolved_ids = {item.unknown_id for item in resolutions}
    updated = []
    for unknown in unknowns:
        if unknown.id in resolved_ids:
            updated.append(
                type(unknown)(
                    id=unknown.id,
                    kind=unknown.kind,
                    owner_id=unknown.owner_id,
                    owner_kind=unknown.owner_kind,
                    question=unknown.question,
                    owner_name=unknown.owner_name,
                    status="resolved",
                    source=unknown.source,
                    resolved_by=stage,
                )
            )
        else:
            updated.append(unknown)
    return updated


def _consume_resolved_unknowns(unknowns: list) -> list:
    consumed = []
    for unknown in unknowns:
        if unknown.status == "resolved":
            consumed.append(
                type(unknown)(
                    id=unknown.id,
                    kind=unknown.kind,
                    owner_id=unknown.owner_id,
                    owner_kind=unknown.owner_kind,
                    question=unknown.question,
                    owner_name=unknown.owner_name,
                    status="consumed",
                    source=unknown.source,
                    resolved_by=unknown.resolved_by,
                )
            )
        else:
            consumed.append(unknown)
    return consumed


def _collect_resolution_notes(state: ScopeCaseState) -> list[str]:
    return [item.note for item in state.reasoning_resolutions]


def _upsert_resolutions(existing: list, new_items: list) -> list:
    merged = {item.unknown_id: item for item in existing}
    for item in new_items:
        merged[item.unknown_id] = item
    return list(merged.values())


def _bind_benchmark_input(
    *,
    state: ScopeCaseState,
    benchmark_input: dict,
    benchmark_input_path: str | Path | None,
    state_path: str | Path,
) -> None:
    if not isinstance(benchmark_input, dict):
        raise ValueError("benchmark_input must be a JSON object")

    case_prompt = str(benchmark_input.get("prompt", "")).strip()
    if case_prompt and _normalize_prompt_for_compare(str(state.prompt)) != _normalize_prompt_for_compare(case_prompt):
        raise ValueError("benchmark input prompt does not match the decompose prompt")

    state.case_id = str(benchmark_input.get("case_id", "")).strip()
    state.input_images = [str(item).strip() for item in benchmark_input.get("input_images", []) if str(item).strip()]
    state.reference_images = []
    state.checklist = []
    state.benchmark = {}
    eval_packet_path = ""
    if benchmark_input_path:
        candidate = Path(benchmark_input_path).with_name("benchmark_eval.json")
        if candidate.is_file():
            eval_packet_path = str(candidate)
    binding_path = Path(state_path).parent / "benchmark_binding.json"
    binding_path.write_text(
        json.dumps(
            {
                "source": "benchmark_input_json",
                "case_id": state.case_id,
                "prompt": case_prompt,
                "state_inputs": {
                    "input_images": list(state.input_images),
                    "reference_images": list(state.reference_images),
                    "checklist": list(state.checklist),
                    "benchmark": dict(state.benchmark),
                },
                "eval_packet_json": eval_packet_path,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    state.add_artifact("benchmark_binding", binding_path)


def _normalize_prompt_for_compare(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value)
    normalized = normalized.replace("\ufeff", "").replace("\u200b", "")
    normalized = normalized.replace("\r\n", "\n").replace("\r", "\n")
    return normalized.strip()
