"""Generic resolution of serving-typed operator parameters.

DataFlow operators receive model backends through ``__init__`` parameters.
Historically the harness only understood ``llm_serving`` and
``embedding_serving`` and only built ``APILLMServing_request``.  Multimodal
operators use other names (``vlm_serving``, ``tts_serving``,
``alignment_serving``, ``teacher_servings`` ...) and other serving classes, so
this module centralises three things that the validator, the in-process engine
and the Ray executor all need:

* deciding whether an init parameter is a serving reference
  (:func:`serving_param_spec`),
* turning a stored config value into serving ids (:func:`extract_serving_ids`),
* building serving instances from registry entries, including API-key
  injection and servings that themselves take a serving
  (:class:`ServingResolver`).
"""
from __future__ import annotations

import inspect
import os
import typing
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Optional

# Names that are serving references regardless of annotation.  Everything
# ending in ``_serving`` / ``_servings`` and the bare name ``serving`` is also
# treated as a serving reference (see ``serving_param_spec``).
_LEGACY_NAMES = ("llm_serving", "embedding_serving")


@dataclass(frozen=True)
class ServingParamSpec:
    name: str
    multi: bool       # value is a list of serving ids
    required: bool    # operator has no default for this parameter
    owner: str = ""   # class whose __init__ declares the parameter


def _annotation_mentions_serving(annotation: Any) -> bool:
    if annotation is inspect.Parameter.empty or annotation is None:
        return False
    if isinstance(annotation, str):
        return "Serving" in annotation
    try:
        from dataflow.core import LLMServingABC
        if inspect.isclass(annotation) and issubclass(annotation, LLMServingABC):
            return True
    except Exception:
        pass
    name = getattr(annotation, "__name__", "") or ""
    if name.endswith("ServingProtocol") or name.endswith("ServingABC"):
        return True
    return any(_annotation_mentions_serving(a) for a in typing.get_args(annotation))


def _annotation_is_collection(annotation: Any) -> bool:
    origin = typing.get_origin(annotation)
    if origin is None:
        return False
    if origin is typing.Union:
        return any(_annotation_is_collection(a) for a in typing.get_args(annotation))
    try:
        from collections.abc import Iterable as _Iterable
        return inspect.isclass(origin) and issubclass(origin, _Iterable) and origin is not str
    except Exception:
        return False


def serving_param_spec(param: inspect.Parameter, owner: str = "") -> Optional[ServingParamSpec]:
    """Return a spec when ``param`` is a serving reference, else ``None``."""
    name = param.name
    annotation = param.annotation
    by_name = (
        name in _LEGACY_NAMES
        or name == "serving"
        or name.endswith("_serving")
        or name.endswith("_servings")
    )
    if not by_name and not _annotation_mentions_serving(annotation):
        return None
    multi = name.endswith("_servings") or (
        _annotation_mentions_serving(annotation) and _annotation_is_collection(annotation)
    )
    required = param.default is inspect.Parameter.empty or (
        # Many upstream operators declare ``llm_serving=None`` yet cannot run
        # without one; the harness has always default-filled it.
        name == "llm_serving" and param.default is None
    )
    return ServingParamSpec(name=name, multi=multi, required=required, owner=owner)


def serving_param_specs(func: Any) -> Dict[str, ServingParamSpec]:
    """Serving specs for every parameter of ``func`` (usually ``cls.__init__``)."""
    try:
        sig = inspect.signature(func)
    except (TypeError, ValueError):
        return {}
    owner = (getattr(func, "__qualname__", "") or "").split(".")[0]
    specs: Dict[str, ServingParamSpec] = {}
    for p in sig.parameters.values():
        if p.name == "self" or p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD):
            continue
        spec = serving_param_spec(p, owner)
        if spec:
            specs[p.name] = spec
    return specs


def is_serving_param_name(name: str) -> bool:
    """Name-only check for places that have no signature at hand."""
    return (
        name in _LEGACY_NAMES
        or name == "serving"
        or name.endswith("_serving")
        or name.endswith("_servings")
    )


def _one_id(value: Any) -> Optional[str]:
    if isinstance(value, dict):
        sid = value.get("id") or value.get("serving_id")
        return str(sid) if sid else None
    if value is None or value == "":
        return None
    return str(value)


def extract_serving_ids(value: Any) -> List[Optional[str]]:
    """Normalise a stored value into serving ids.

    Accepts a bare id, ``{"id": ...}`` / ``{"serving_id": ...}``, or a list
    of either.  Unparseable entries become ``None`` so callers can report them.
    """
    if isinstance(value, (list, tuple)):
        return [_one_id(v) for v in value]
    return [_one_id(value)]


def _param_value(entry: Dict[str, Any]) -> Any:
    value = entry.get("value")
    return value if value is not None else entry.get("default_value")


class ServingResolver:
    """Build and cache serving instances for one pipeline run.

    ``lookup(serving_id)`` returns the registry entry (``{"cls_name", "params",
    "id"}``) or ``None``.  ``classes`` maps ``cls_name`` to the serving class.
    ``default_id(spec)`` is consulted when a required serving parameter was left
    empty; return ``None`` to make that an error.
    """

    def __init__(
        self,
        lookup: Callable[[str], Optional[Dict[str, Any]]],
        classes: Dict[str, Any],
        default_id: Optional[Callable[[ServingParamSpec], Optional[str]]] = None,
        environ: Optional[Dict[str, str]] = None,
    ) -> None:
        self._lookup = lookup
        self._classes = classes
        self._default_id = default_id
        self._environ = os.environ if environ is None else environ
        self._instances: Dict[str, Any] = {}
        self._building: set[str] = set()

    # -- public ---------------------------------------------------------
    def resolve(self, spec: ServingParamSpec, value: Any) -> Any:
        """Instance (or list of instances) for an operator parameter value.

        Returns ``inspect.Parameter.empty`` when the value is empty and the
        operator has its own default, meaning "do not pass this argument".
        """
        ids = [i for i in extract_serving_ids(value) if i] if value not in (None, "", []) else []
        if not ids:
            if not spec.required:
                return inspect.Parameter.empty
            fallback = self._default_id(spec) if self._default_id else None
            if not fallback:
                raise ValueError(f"serving parameter '{spec.name}' is required but empty")
            ids = [fallback]
        if spec.multi:
            return [self.instance(i) for i in ids]
        if len(ids) > 1:
            raise ValueError(f"serving parameter '{spec.name}' takes one serving, got {len(ids)}")
        return self.instance(ids[0])

    def instance(self, serving_id: str) -> Any:
        if serving_id in self._instances:
            return self._instances[serving_id]
        if serving_id in self._building:
            raise ValueError(f"serving '{serving_id}' references itself")
        info = self._lookup(serving_id)
        if not info:
            raise ValueError(f"serving '{serving_id}' not found")
        self._building.add(serving_id)
        try:
            self._instances[serving_id] = self._build(serving_id, info)
        finally:
            self._building.discard(serving_id)
        return self._instances[serving_id]

    # -- internals --------------------------------------------------------
    def _build(self, serving_id: str, info: Dict[str, Any]) -> Any:
        cls_name = info.get("cls_name")
        cls = self._classes.get(cls_name)
        if cls is None:
            raise ValueError(f"unsupported serving class: {cls_name}")
        sig = inspect.signature(cls.__init__)
        accepts_kwargs = any(p.kind == p.VAR_KEYWORD for p in sig.parameters.values())
        nested = serving_param_specs(cls.__init__)

        entries = list(info.get("params") or [])
        api_key = None
        key_name = None
        kwargs: Dict[str, Any] = {}
        for entry in entries:
            name = entry.get("name")
            value = _param_value(entry)
            if name == "api_key":
                api_key = value
                continue
            if name == "key_name_of_api_key":
                key_name = value
            if name in nested:
                resolved = self.resolve(nested[name], value)
                if resolved is inspect.Parameter.empty:
                    continue
                value = resolved
            if name in sig.parameters or accepts_kwargs:
                kwargs[name] = value

        if api_key:
            # Servings read secrets from the env var named by key_name_of_api_key,
            # some lazily at request time.  A stored name is usually the class
            # default shared by every serving of that class, so export each key
            # under a per-serving name to keep servings from overwriting each other.
            if "key_name_of_api_key" in sig.parameters or accepts_kwargs:
                key_name = f"DF_API_KEY_{info.get('id') or serving_id}"
                kwargs["key_name_of_api_key"] = key_name
            if key_name:
                self._environ[key_name] = str(api_key)
        return cls(**kwargs)


def collect_serving_ids(
    value: Any,
    lookup: Callable[[str], Optional[Dict[str, Any]]],
    classes: Dict[str, Any],
) -> List[str]:
    """Ids referenced by ``value`` plus servings those servings reference."""
    seen: List[str] = []
    stack = [i for i in extract_serving_ids(value) if i]
    while stack:
        sid = stack.pop()
        if sid in seen:
            continue
        seen.append(sid)
        info = lookup(sid)
        cls = classes.get((info or {}).get("cls_name"))
        if not info or cls is None:
            continue
        nested = serving_param_specs(cls.__init__)
        for entry in info.get("params") or []:
            if entry.get("name") in nested:
                stack.extend(i for i in extract_serving_ids(_param_value(entry)) if i)
    return seen


def serving_specs_for(op_cls: Any, init_params: Iterable[Dict[str, Any]]) -> Dict[str, ServingParamSpec]:
    """Serving specs from the signature plus serving-named params the config sets
    (operators taking ``**kwargs``).  Shared by validation-free decode, the
    in-process engine and the Ray worker so all three agree."""
    specs = dict(serving_param_specs(getattr(op_cls, "__init__", None)))
    owner = getattr(op_cls, "__name__", "") or ""
    for entry in init_params:
        name = entry.get("name") or ""
        if name not in specs and is_serving_param_name(name):
            specs[name] = ServingParamSpec(name, name.endswith("_servings"), True, owner)
    return specs


def iter_serving_params(op_cls: Any, init_params: Iterable[Dict[str, Any]]):
    """Yield ``(spec, entry)`` for each configured init param that is a serving."""
    entries = list(init_params)
    specs = serving_specs_for(op_cls, entries)
    for entry in entries:
        spec = specs.get(entry.get("name"))
        if spec:
            yield spec, entry
