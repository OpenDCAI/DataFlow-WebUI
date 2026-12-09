# Stage Contracts (SCOPE_Video, single-shot)

Stage commands (run from the repository root):

```bash
python -m scope_video.cli.stage --stage decompose --prompt "<prompt>" --decomposition-json outputs/<run_id>/decomposition.input.json --state outputs/<run_id>/state.json --output-dir outputs/<run_id>
python -m scope_video.cli.stage --stage reason --reasoning-json outputs/<run_id>/reasoning.input.json --state outputs/<run_id>/state.json
python -m scope_video.cli.stage --stage synthesize --synthesis-json outputs/<run_id>/synthesis.input.json --state outputs/<run_id>/state.json
python -m scope_video.cli.stage --stage generate --state outputs/<run_id>/state.json --output-dir outputs/<run_id>
python -m scope_video.cli.stage --stage finalize --state outputs/<run_id>/state.json --output-dir outputs/<run_id>
python -m scope_video.cli.evaluate --run-dir outputs/<run_id>
```

## decompose

Input artifact (agent-written): `decomposition.input.json`

```json
{
  "entities": [{"id": "o1", "name": "lagoon", "priority": "primary"}],
  "constraints": [{"id": "c1", "text": "First-person view.", "type": "attribute", "priority": "major", "spec": {"target_id": "o1", "attribute": "camera", "value": "first_person"}}],
  "unknowns": [{"id": "u1", "kind": "semantic_reasoning", "owner_id": "c1", "owner_kind": "constraint", "question": "What rig does the camera term imply?"}]
}
```

Rules:

- entities/constraints/unknowns cannot all be empty
- use only `kind: "semantic_reasoning"` for unknowns (no retrieval in this fork)
- constraint `type` is one of `text | count | relation | layout | attribute | style`

Output: `decomposition.json` with `source = "agent_json"`; state gains
`entities`, `constraints`, `unknowns`.

## reason

Input artifact (owned by scope-reasoner): `reasoning.input.json`

```json
{"reasoning_resolutions": [{"unknown_id": "u1", "note": "<closed semantic result>"}]}
```

Output: `reasoning.json` with `source = "agent_json"`; matched unknowns
become `resolved`; `state.reasoning_resolutions` populated. Runs only when
open `semantic_reasoning` unknowns exist.

## synthesize

Input artifact (agent-written): `synthesis.input.json`

```json
{"final_prompt": "<final video prompt, same language as the user prompt>", "synthesis_notes": ["..."]}
```

Rules:

- `final_prompt` non-empty, single paragraph, single continuous shot
- preserves every entity/constraint; same language as the user prompt
- fuses `state.reasoning_resolutions[*].note` results (semantic substitution)

Output: `synthesis.json`; `state.final_prompt` set.

## generate

No input artifact. Calls the Seedance backend once with
`state.final_prompt` (falling back to `state.prompt`).

Output: `iteration_01.mp4`, `generation.json`; `state.iteration = 1`;
`state.last_image_path` points at the mp4.

## finalize

No input artifact. Writes `final_prompt.txt` and `finalization.json`.

## eval

`python -m scope_video.cli.evaluate --run-dir outputs/<run_id>` writes
`metrics.json` (video path, final prompt, stage trace). Real benchmark
scoring is external (Sci-VBench VT over the collected output directory).
