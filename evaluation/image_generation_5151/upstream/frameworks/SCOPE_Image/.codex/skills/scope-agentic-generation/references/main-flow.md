# Main Flow (SCOPE_Image, single-shot)

The fixed main flow, with no loops:

```text
decompose -> [reason] -> synthesize -> generate (exactly once) -> finalize -> eval
```

`[reason]` is conditional: it runs only when `state.unknowns` contains an
open `semantic_reasoning` unknown. There is no `retrieve`, `verify`, or
`repair` stage in this fork.

## Routing Table

| After stage | Condition | Next |
|---|---|---|
| decompose | any open `semantic_reasoning` unknown | scope-reasoner branch |
| decompose | no open unknowns | synthesize |
| reason | branch gate passes | synthesize |
| synthesize | `state.final_prompt` non-empty | generate |
| generate | `iteration_01.image.*` exists | finalize |
| finalize | `final_prompt.txt` exists | eval |
| eval | `metrics.json` exists | stop |

## Hard Constraints

- `generate` runs exactly once per run, always after `synthesize`.
- Never loop back after `generate`.
- Never handwrite branch artifacts (`reasoning.input.json`).
- Never edit `state.json` by hand.
- The final image prompt must be in the same language as the original user
  prompt and must preserve every decomposed entity and constraint.
