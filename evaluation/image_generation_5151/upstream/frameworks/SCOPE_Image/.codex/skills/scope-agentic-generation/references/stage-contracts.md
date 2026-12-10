# Stage Contracts (SCOPE_Image, single-shot)

Stage commands (run from the repository root):

```bash
python -m scope_image.cli.stage --stage decompose --prompt "<prompt>" --decomposition-json outputs/<run_id>/decomposition.input.json --state outputs/<run_id>/state.json --output-dir outputs/<run_id>
python -m scope_image.cli.stage --stage reason --reasoning-json outputs/<run_id>/reasoning.input.json --state outputs/<run_id>/state.json
python -m scope_image.cli.stage --stage synthesize --synthesis-json outputs/<run_id>/synthesis.input.json --state outputs/<run_id>/state.json
python -m scope_image.cli.stage --stage generate --state outputs/<run_id>/state.json --output-dir outputs/<run_id>
python -m scope_image.cli.stage --stage finalize --state outputs/<run_id>/state.json --output-dir outputs/<run_id>
python -m scope_image.cli.evaluate --run-dir outputs/<run_id>
```

## decompose

Input artifact (agent-written): `decomposition.input.json`

```json
{
  "entities": [{"id": "o1", "name": "poster", "priority": "primary"}],
  "constraints": [{"id": "c1", "text": "Shows \"45\" in large digits.", "type": "text", "priority": "major", "spec": {"target_id": "o1", "attribute": "visible_text", "value": "45"}}],
  "unknowns": [{"id": "u1", "kind": "semantic_reasoning", "owner_id": "c1", "owner_kind": "constraint", "question": "Resolved value of the expression?"}]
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
{"final_prompt": "<final image prompt, same language as the user prompt>", "synthesis_notes": ["..."]}
```

Rules:

- `final_prompt` non-empty
- preserves every entity/constraint; same language as the user prompt
- fuses `state.reasoning_resolutions[*].note` results (semantic substitution)
- required visible text quoted exactly and unobstructed

Output: `synthesis.json`; `state.final_prompt` set.

## generate

No input artifact. Calls the OpenAI-compatible image backend once with
`state.final_prompt` (falling back to `state.prompt`).

Output: `iteration_01.image.<ext>`, `generation.json`; `state.iteration = 1`;
`state.last_image_path` points at the image.

## finalize

No input artifact. Writes `final_prompt.txt` and `finalization.json`.

## eval

`python -m scope_image.cli.evaluate --run-dir outputs/<run_id>` writes
`metrics.json` (image path, final prompt, stage trace). No LLM judge.
