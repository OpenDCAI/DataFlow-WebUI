---
name: scope-reasoner
description: Resolve semantic or logical unknowns inside the SCOPE_Video main workflow. Use when persisted SCOPE_Video state shows open `semantic_reasoning` gaps and Codex should prepare reasoning resolutions before the parent workflow returns to synthesis.
---

# SCOPE_Video Reasoner

Use this only as a branch inside `scope-agentic-generation`.

This skill does one job: turn open `semantic_reasoning` unknowns into
reasoning resolutions. It does not synthesize, generate, finalize, or
evaluate.

Once the parent workflow chooses this branch, this skill owns the full
reason branch. The parent must not pre-write `reasoning.input.json` on this
skill's behalf.

Before writing `reasoning.input.json`, read:

- `references/quality-bar.md`

## When To Run

Run this skill when all are true:

- `outputs/<run_id>/state.json` exists
- `state.unknowns` contains at least one item with `kind = "semantic_reasoning"` and `status = "open"`

Skip this skill when no such unknown exists.

## What To Read

Read:

- `outputs/<run_id>/state.json`
- `outputs/<run_id>/decomposition.json`

Focus on:

- the active `semantic_reasoning` unknowns
- any decomposition constraint that still needs a concrete answer

## What To Write

Write:

```text
outputs/<run_id>/reasoning.input.json
```

Shape:

```json
{
  "reasoning_resolutions": [
    {
      "unknown_id": "u1",
      "note": "“空中滑轨的动态运镜” resolves to: a cable-camera gliding smoothly forward through the air along a straight, slightly arced path at constant speed."
    }
  ]
}
```

Each resolution should bind one open unknown to one resolved inference. The
`note` is not a process comment; it is the closed semantic result that
synthesis can fuse into the final video prompt.

## Reasoning Rules

Keep the schema light, but make every `note` a closed answer:

- camera/viewpoint terms: resolve to concrete camera rigs, paths, heights,
  angles, and speeds the video model can execute
- physical processes: resolve to the concrete visible event sequence and
  its causality (what moves first, what causes what, what the end state is)
- named subjects/landmarks: resolve to the concrete visual appearance that
  must be rendered
- temporal/order reasoning: write the resolved order of events/states
- count/relation: reason only when hidden, computed, or ambiguous; explicit
  counts/relations go straight to synthesis
- insufficient information: say what remains unresolved briefly

Do not produce a reasoning resolution when the constraint is already
explicit enough for synthesis.

Default to doing less. If a constraint can be copied into the next synthesis
prompt without interpretation or disambiguation, skip reasoning for it.

## How To Run

After writing `reasoning.input.json`, run:

```bash
python -m scope_video.cli.stage --stage reason --reasoning-json outputs/<run_id>/reasoning.input.json --state outputs/<run_id>/state.json
```

This skill owns that full sequence:

1. write `reasoning.input.json`
2. run the `reason` stage

## What Success Looks Like

Check:

- `reasoning.json` exists
- `reasoning.json.source = "agent_json"`
- `state.reasoning_resolutions` exists
- the resolved unknowns are no longer left in `state.unknowns` as `open`
- every `reasoning_resolutions[*].note` contains the final result or explicit resolved semantic instruction
- `state.stage_trace` includes `reason`

The parent workflow may continue only after all of those checks pass. If
any item is missing, the reason branch is incomplete.

If the parent called the reason stage with no matching unknowns, the
expected trace is:

```text
reason:skipped:no_semantic_reasoning_unknown
```

## Handoff Back To Parent

After reasoning succeeds, return control to the parent workflow.

The parent workflow should:

- run `synthesize`
- run `generate` (exactly once)
- run `finalize` and `eval`

For the wider route and stage contract, see:

- `../scope-agentic-generation/references/main-flow.md`
- `../scope-agentic-generation/references/stage-contracts.md`
