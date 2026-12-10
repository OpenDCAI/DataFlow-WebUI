"""Anchor relative filesystem parameters of operators to stable directories.

Operators run with the working directory switched to ``api_pipelines/``, so a
relative ``save_dir='./dataflow_output/...'`` or ``image_root='.'`` would land
in (or read from) the harness source tree.  Before an operator is constructed
or run, the executor rewrites such values:

* **output locations** (``save_dir``, ``output_dir``, ``output_*_dir``,
  ``output_progress_dir``, ...) -> under the node's own cache dir,
  so generated media lives next to the node output and is served by the
  task media endpoint;
* **input roots** (``image_root``, ``media_root``, ``input_*_dir``, ...) ->
  relative to the input dataset's directory, the same base used for relative
  media paths in records.

File paths (``output_index_path``, ``output_summary_path``, ...) are left
alone: they are often shared with servings or later pipelines that resolve
them independently.  Absolute paths, URLs and ``None`` are left alone.  Model/tokenizer cache
directories are not touched: they are shared caches, not per-run outputs.
"""
from __future__ import annotations

import os
import re
from typing import Any, Optional

_OUTPUT_PATTERNS = (
    re.compile(r"^save_dir$"),
    re.compile(r"^output_dir$"),
    re.compile(r"^output_\w*_(dir|folder)$"),
    re.compile(r"^progress_dir$"),
    re.compile(r"^intermediate_dir$"),
)
_INPUT_PATTERNS = (
    re.compile(r"^(image|media|audio|video|data)_root$"),
    re.compile(r"^input_\w*_(dir|root)$"),
)


def path_param_kind(name: str) -> Optional[str]:
    """``'output'``, ``'input'`` or ``None`` for a parameter name."""
    if not name:
        return None
    if any(p.match(name) for p in _OUTPUT_PATTERNS):
        return "output"
    if any(p.match(name) for p in _INPUT_PATTERNS):
        return "input"
    return None


def _is_relative_local(value: Any) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    v = value.strip()
    if "://" in v:
        return False
    return not os.path.isabs(os.path.expanduser(v))


def anchor_path_param(name: str, value: Any, node_cache_dir: str, dataset_dir: str) -> Any:
    """Return ``value`` with relative paths anchored for parameter ``name``."""
    kind = path_param_kind(name)
    if kind is None or not _is_relative_local(value):
        return value
    rel = os.path.normpath(os.path.expanduser(value.strip()))
    if kind == "output":
        # Keep the operator's sub-path (e.g. dataflow_output/skill_route_image)
        # but never escape the node cache dir via "..".
        rel = rel.lstrip(os.sep)
        while rel.startswith(".." + os.sep) or rel == "..":
            rel = rel[3:] if rel != ".." else ""
        return os.path.normpath(os.path.join(node_cache_dir, rel or "."))
    return os.path.normpath(os.path.join(dataset_dir, rel))


def anchor_params(
    params: dict,
    signature_defaults: dict,
    node_cache_dir: str,
    dataset_dir: str,
    required: object = None,
) -> dict:
    """Anchor configured params and operator defaults that were not configured.

    ``signature_defaults`` maps parameter name -> default value from the
    operator signature, with ``required`` as the marker for "no default".
    A relative default (``save_dir='./dataflow_output/x'``) is anchored and
    passed explicitly even if the pipeline config omitted it.  A required
    output location left empty gets ``<node cache dir>/<param name>``.
    """
    out = dict(params)
    for name, value in list(out.items()):
        if (
            value in (None, "")
            and path_param_kind(name) == "output"
            and signature_defaults.get(name, None) is required
            and required is not None
        ):
            out[name] = os.path.join(node_cache_dir, name)
            continue
        out[name] = anchor_path_param(name, value, node_cache_dir, dataset_dir)
    for name, default in signature_defaults.items():
        if name in out or path_param_kind(name) is None:
            continue
        if default is required and required is not None:
            if path_param_kind(name) == "output":
                out[name] = os.path.join(node_cache_dir, name)
            continue
        anchored = anchor_path_param(name, default, node_cache_dir, dataset_dir)
        if anchored is not default:
            out[name] = anchored
    return out


def anchor_operator_params(func: Any, params: dict, node_cache_dir: str, dataset_dir: str) -> dict:
    """``anchor_params`` using the signature of ``func`` (``__init__`` or ``run``)."""
    import inspect

    try:
        sig = inspect.signature(func)
    except (TypeError, ValueError):
        return dict(params)
    defaults = {
        p.name: p.default
        for p in sig.parameters.values()
        if p.name not in ("self", "storage") and p.kind not in (p.VAR_POSITIONAL, p.VAR_KEYWORD)
    }
    return anchor_params(params, defaults, node_cache_dir, dataset_dir, required=inspect.Parameter.empty)
