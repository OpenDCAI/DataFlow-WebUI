# Registering Operators via MCP

Complements `registration-rules.md` (which covers the on-disk file layout). This
document covers the runtime path: taking a generated operator and making it live
in a running server without a restart.

## When to use this

Use `register_operator` when:

- the agent generated operator source and it should be usable immediately
- the operator is a user-specific extension and belongs under `user_ops`
- a full server restart is undesirable

Do **not** use it to overwrite the built-in DataFlow operator library. Those live
in the installed `dataflow` package, are not writable from here, and must not be
redefined (see the repo's CLAUDE.md rule on OPERATOR_REGISTRY semantics).

## API shape

```
POST /api/v1/operators/register
operation_id: register_operator
```

```json
{
  "name": "MyUppercaseOperator",
  "code": "from dataflow.core import OperatorABC\n...",
  "extension_package": "user_ops",
  "module_path": "core_text/generate",
  "overwrite": false
}
```

Response:

```json
{
  "status": "registered",
  "name": "MyUppercaseOperator",
  "file_path": "/abs/path/backend/dataflow_extensions/user_ops/core_text/generate.py",
  "module_name": "user_ops.core_text.generate",
  "operator_detail": { "...": "same shape as get_operator_detail_by_name" }
}
```

## Validation performed

The endpoint rejects code that fails any of these checks, with a 400 and a
message naming the problem:

| Check | Rule |
|---|---|
| Syntax | `ast.parse` must succeed |
| Class | a class named exactly `name` must exist |
| Base class | it must subclass `OperatorABC` |
| Registration | it must carry `@OPERATOR_REGISTRY.register()` |
| Methods | both `run()` and `get_desc()` must be defined |
| Imports | no `subprocess`, `socket`, `shutil`, `pty`, `multiprocessing`, `ctypes`, `pickle`, `marshal`, `shelve` |
| Calls | no `eval`, `exec`, `compile`, `__import__`, `breakpoint`, `input` |
| Attributes | no `__subclasses__`, `__globals__`, `__builtins__`, `__loader__`, `__spec__`, `__reduce__`, `__reduce_ex__`, `__getattribute__` |
| Path | the resolved target must stay under `backend/dataflow_extensions` |

If validation fails, fix the source. Do not attempt to evade the checks.

## Path rules

- `extension_package` must be a valid Python identifier. Default: `user_ops`.
- `module_path` must have at least two `/`-separated segments, e.g.
  `core_vision/generate`. The first segment conventionally becomes the operator's
  category in the UI (the harness maps `user_ops.core_vision.generate` the same
  way it maps `mm_stubs.core_vision.generate`).
- Missing `__init__.py` files along the chain are created automatically.

## Hot reload semantics

`register_operator` does three things after writing the file:

1. Removes the previous class of that name from `OPERATOR_REGISTRY`. This matters:
   the upstream registry silently ignores a duplicate name, so without the removal
   a re-submitted operator would keep executing the old code.
2. Re-imports the module (`importlib.reload` if already imported).
3. Refreshes the harness's `OperatorRegistry` and clears the `ops.{lang}.json`
   cache so the next list/detail call sees the new operator.

Ray workers are separate processes. They re-run `load_dataflow_extensions()` when a
task starts, so a newly registered operator is available to subsequent tasks
without restarting the server. A task already running is unaffected.

## Overwrite policy

`overwrite` defaults to `false`. When the target file exists the endpoint refuses
and names the file. To replace an operator:

- ask the user first, then pass `overwrite: true`, **or**
- choose a new `module_path` (for a genuinely new operator, this is usually right).

## After registering

1. Call `get_operator_detail_by_name` with the new name and confirm the parameter
   signatures are what the pipeline expects.
2. Use that name in `create_pipeline` / `update_pipeline`.
3. Call `validate_pipeline_config` before executing.
