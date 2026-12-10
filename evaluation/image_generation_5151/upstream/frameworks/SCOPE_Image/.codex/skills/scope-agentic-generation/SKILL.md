---
name: scope-agentic-generation
description: Run the full SCOPE_Image single-shot image-generation workflow for one prompt. Use when Codex should own the fixed main flow, write the top-level stage input artifacts, route the reason step into the branch skill, and finish with one image generation plus finalize.
---

# SCOPE_Image Agentic Generation

Use this as the top-level SCOPE_Image skill for a single prompt.

This skill is the workflow director. It decides the route from artifacts on
disk. Python stage commands only validate payloads, persist canonical
artifacts, and call deterministic backends.

This fork is SINGLE-SHOT: the image model is called EXACTLY ONCE per run.
There is no verify stage and no repair loop. Spend your effort on
decomposition, reasoning, and prompt synthesis BEFORE generation. Never
re-run generate.

Do not edit `state.json` by hand to fake progress.

## Single-Generation Rule

- Run the `generate` stage exactly once per run, always after `synthesize`.
- Never run `generate` twice, never "retry" it, and never loop back after it.
- There is no `verify`, no `repair`, and no `retrieve` stage in this fork.
- If generation itself errors, report the failure; do not silently retry.

## Branch Ownership Rule

The parent workflow owns:

- `decomposition.input.json`
- `synthesis.input.json`
- stage routing decisions from persisted artifacts
- `generate`, `finalize`, and `eval`

The branch skill owns its own branch artifacts and stage call:

- `scope-reasoner` owns `reasoning.input.json` and the `reason` stage call

When the reason branch is triggered, the parent must hand off that branch and
wait for the branch completion gate. Do not pre-write branch input files in
the parent just to hurry the workflow forward.

The parent must not handwrite:

- `reasoning.input.json`

## Inputs

Required:

- `prompt`

Optional:

- `run_id`
- `output_dir`, default `outputs/<run_id>`

Primary state path:

```text
outputs/<run_id>/state.json
```

## Stage Commands

Run these from the repository root:

```bash
python -m scope_image.cli.stage --stage decompose --prompt "<prompt>" --decomposition-json outputs/<run_id>/decomposition.input.json --state outputs/<run_id>/state.json --output-dir outputs/<run_id>
python -m scope_image.cli.stage --stage reason --reasoning-json outputs/<run_id>/reasoning.input.json --state outputs/<run_id>/state.json
python -m scope_image.cli.stage --stage synthesize --synthesis-json outputs/<run_id>/synthesis.input.json --state outputs/<run_id>/state.json
python -m scope_image.cli.stage --stage generate --state outputs/<run_id>/state.json --output-dir outputs/<run_id>
python -m scope_image.cli.stage --stage finalize --state outputs/<run_id>/state.json --output-dir outputs/<run_id>
python -m scope_image.cli.evaluate --run-dir outputs/<run_id>
```

Note: `reason` may also be skipped — see the completion gate below.

## Fixed Main Flow

Always run this workflow shape, in order, with no loops:

1. `decompose`
2. conditional `reason`: run the `scope-reasoner` branch when `state.unknowns`
   contains any open `semantic_reasoning` unknown; otherwise skip (no command
   needed — the skip is recorded when synthesize consumes the empty set)
3. `synthesize`
4. `generate` (exactly once)
5. `finalize`
6. `eval`

Stop after `eval`. Never go back.

## Main-Loop Playbook

### 1. Decompose

Read the exact prompt (from `prompt.txt` when a runner provides it).
Break it into image-generation requirements covering:

- entities: the subjects/objects that must appear (people, objects, scene)
- constraints: appearance, count, spatial relations and layout, visible text,
  style/atmosphere — each bound to an entity via `spec.target_id` where
  possible; `type` is one of `text | count | relation | layout | attribute | style`
- unknowns: things the prompt leaves implicit that need semantic reasoning
  before synthesis (hidden values, arithmetic, riddles, ambiguous references,
  selections among candidates) — use `kind: "semantic_reasoning"` for all of
  them; do not use `external_reference` (no retrieval in this fork)

Write:

```text
outputs/<run_id>/decomposition.input.json
```

Required shape:

```json
{
  "entities": [
    {"id": "o1", "name": "poster", "priority": "primary"}
  ],
  "constraints": [
    {
      "id": "c1",
      "text": "The poster shows the number 45 in large readable digits.",
      "type": "text",
      "priority": "major",
      "spec": {"target_id": "o1", "attribute": "visible_text", "value": "45"}
    }
  ],
  "unknowns": [
    {
      "id": "u1",
      "kind": "semantic_reasoning",
      "owner_id": "c1",
      "owner_kind": "constraint",
      "question": "What is the resolved value of the arithmetic expression in the prompt?"
    }
  ]
}
```

Then run `decompose`.

Check:

- `decomposition.json` exists
- `decomposition.json.source = "agent_json"`
- `state.stage_trace` includes `decompose`
- `state.entities`, `state.constraints`, and `state.unknowns` all exist

### 2. Conditional reason

Read `state.json`.

- If any unknown with `kind = "semantic_reasoning"` and `status = "open"`
  exists, trigger `scope-reasoner`.
- If none exists, do not invent reasoning work; continue to `synthesize`.

Reason branch completion gate:

- `reasoning.json` exists
- `reasoning.json.source = "agent_json"` when reasoning was triggered
- `state.reasoning_resolutions` exists
- the matched `semantic_reasoning` unknowns are no longer `open`
- `state.stage_trace` includes `reason`

If the triggered branch fails its gate, fix that branch first. Only after
the gate passes may the parent continue to `synthesize`.

### 3. Synthesize

When reasoning ran, read `state.reasoning_resolutions[*].note` together with
the original prompt and constraints. Fuse the resolved results into
`final_prompt` instead of doing another hidden reasoning pass.

Write the final IMAGE prompt with these rules:

- Preserve EVERY entity and constraint exactly — never drop, weaken,
  contradict, or re-interpret them.
- Write the final prompt in the SAME language as the original user prompt.
- Use semantic substitution, not mechanical concatenation: replace unresolved
  expressions/riddles/hidden values with their resolved results; remove
  process words such as `calculate`, `infer`, `unknown`.
- When required text must appear in the image, quote it exactly and require
  it to be large, legible, complete, and unobstructed.
- Only add details the original left unspecified: composition and framing,
  subject placement, lighting and atmosphere, visual style and medium.
- Do not request watermarks, split screens, collages, or multiple variants.

Write:

```text
outputs/<run_id>/synthesis.input.json
```

Example:

```json
{
  "final_prompt": "A clean physical poster on a wall with large readable text: \"45\", no extra text, no distracting objects.",
  "synthesis_notes": [
    "Replaced the unresolved arithmetic expression with the resolved final answer."
  ]
}
```

Then run `synthesize`.

Check:

- `synthesis.json` exists
- `synthesis.json.source = "agent_json"`
- `state.final_prompt` is non-empty

### 4. Generate (exactly once)

Run `generate`. This calls the image backend with `state.final_prompt` and
writes `iteration_01.image.<ext>`.

Check:

- `generation.json` exists
- `state.iteration` is 1
- `state.last_image_path` points at an existing image file

### 5. Finalize

Run `finalize`.

Check:

- `final_prompt.txt` exists
- `finalization.json` exists

### 6. Eval

Run:

```bash
python -m scope_image.cli.evaluate --run-dir outputs/<run_id>
```

Check:

- `metrics.json` exists

## Failure Handling

- If a required input artifact is missing or a stage payload is invalid,
  rewrite only that payload and rerun the same stage.
- If `generate` errors, report the failure and stop — do not retry.
- Do not run any stage after `eval`.

## Reporting

At the end, report:

- run directory
- final prompt path
- generated image path
- metrics path
- actual `stage_trace`
- whether the reason branch was triggered
