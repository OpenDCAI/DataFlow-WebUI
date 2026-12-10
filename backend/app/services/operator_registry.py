import json
import inspect
import os
import re
from pathlib import Path
from typing import Dict, List, Any, Tuple, Optional, Callable
from loguru import logger as log
from dataflow.utils.registry import OPERATOR_REGISTRY, PROMPT_REGISTRY
from app.core.config import settings

# --- 1. Path definitions ---
# __file__ is: .../backend/app/services/operator_registry.py
# .parent.parent.parent is: .../backend
BACKEND_DIR = Path(__file__).parent.parent.parent
OPS_JSON_PATH = BACKEND_DIR / settings.OPS_JSON_PATH
RESOURCE_DIR = OPS_JSON_PATH.parent


# --- 2. Private helper functions (module-internal) ---

def _safe_json_val(val: Any) -> Any:
    """
    Convert inspect.Parameter.empty and other non-serializable values to JSON-safe values.
    """
    if val is inspect.Parameter.empty:
        return None  # In JSON, "no default" is represented as null
    
    if isinstance(val, type) or callable(val):
        return str(val)
        
    try:
        json.dumps(val)
        return val
    except TypeError:
        return str(val)

def _param_to_dict(p: inspect.Parameter) -> Dict[str, Any]:
    """Convert inspect.Parameter to a JSON-serializable dict."""
    return {
        "name": p.name,
        "default_value": _safe_json_val(p.default),
        "kind": p.kind.name,
    }

def _get_method_params(
    method: Any, skip_first_self: bool = False
) -> List[Dict[str, Any]]:
    """
    Extract method parameters and convert to a list.
    When skip_first_self=True, the first 'self' parameter is dropped.
    """
    try:
        sig = inspect.signature(method)
        params = list(sig.parameters.values())
        if skip_first_self and params and params[0].name == "self":
            params = params[1:]
        return [_param_to_dict(p) for p in params]
    except Exception as e:
        log.warning(f"Error getting method {method} parameters: {e}")
        return []


def _call_get_desc_static(cls: type, lang: str = "zh") -> str | None:
    """
    Only call when the class's get_desc is explicitly declared as @staticmethod.
    If get_desc returns a list, join it with newlines into a string.
    """
    func_obj = cls.__dict__.get("get_desc")
    if not isinstance(func_obj, staticmethod):
        return "N/A (not staticmethod)"

    fn = func_obj.__func__
    params = list(inspect.signature(fn).parameters)
    try:
        result: Any = None
        if params == ["lang"]:
            result = fn(lang)
        elif params == ["self", "lang"]:
            result = fn(None, lang)
        else:
            return "N/A (signature mismatch)"

        if isinstance(result, list):
            return "\n".join(str(item) for item in result)
        elif result:
            return str(result)

    except Exception as e:
        log.warning(f"Failed to call {cls.__name__}.get_desc: {e}")

    return "N/A (Call failed)"


def _gather_single_operator(
    op_name: str, cls: type, node_index: int, lang: str = "zh"
) -> Tuple[str, Dict[str, Any]]:
    """
    Gather full details for a single operator, used for cache generation.
    """
    # 1) Category (top-level key for ops.json)
    category = "unknown"
    if hasattr(cls, "__module__"):
        parts = cls.__module__.split(".")
        if len(parts) >= 3 and parts[0] == "dataflow" and parts[1] == "operators":
            category = parts[2]
        elif len(parts) >= 3:
            # <extension>.<level_1>.<file> uses the same categories as DataFlow
            category = parts[1]  # e.g. "core_vision", "core_speech", "core_text" 

    # 2) Description (using staticmethod logic)
    description = _call_get_desc_static(cls, lang=lang) or ""

    # 3) Type (three-level classification) and allowed_prompts
    op_type_category = OPERATOR_REGISTRY.get_type_of_objects().get(op_name, "Unknown/Unknown")
    # Format: ['dataflow', 'operators', 'core_text', 'generate', 'text2qa_generator']
    # [0]=dataflow prefix, [1]=operators, [2]=level_1 category, [3]=level_2 type, [4]=concrete name
    offset = 2 if op_type_category[:2] == ["dataflow", "operators"] else 1
    type1 = op_type_category[offset] if len(op_type_category) > offset else "Unknown"
    type2 = op_type_category[offset + 1] if len(op_type_category) > offset + 1 else "Unknown"

    allowed_prompt_templates = getattr(cls, "ALLOWED_PROMPTS", [])
    allowed_prompt_templates = [prompt_name.__name__ for prompt_name in allowed_prompt_templates]

    # 4) Command parameters
    init_params = _get_method_params(getattr(cls, "__init__", None), skip_first_self=True)
    run_params = _get_method_params(getattr(cls, "run", None), skip_first_self=True)
    # Mark serving-typed init params so the UI renders a serving picker and the
    # validator / agent know to expect serving ids (a list for *_servings).
    from app.services.serving_params import serving_param_specs
    serving_specs = serving_param_specs(getattr(cls, "__init__", None))
    for item in init_params:
        spec = serving_specs.get(item["name"])
        if spec:
            item["serving"] = {"multi": spec.multi, "required": spec.required}

    info = {
        "node": node_index,
        "name": op_name,
        "description": description,
        "type": {
            "level_1": type1,
            "level_2": type2,
        },
        "allowed_prompts": allowed_prompt_templates,
        "parameter": {
            "init": init_params,
            "run": run_params,
        },
        "required": "",
        "depends_on": [],
        "mode": "",
    }
    return category, info


# --- 3. Public service class ---

def operator_class(name: str):
    """The registered operator class for ``name``, or ``None`` when absent.

    Released open-dataflow raises ``KeyError`` for an unknown name while the
    KPS fork returns ``None``; callers want one answer for "not installed".
    """
    try:
        return OPERATOR_REGISTRY.get(name)
    except KeyError:
        return None


def _load_all_operators(registry) -> None:
    """Import every operator; one broken module must not hide the rest.

    Newer DataFlow versions skip failing classes themselves, but older ones
    raise from ``_get_all`` on the first import error (e.g. an operator whose
    optional dependency is missing).  Fall back to per-class imports then.
    """
    if hasattr(registry, "_init_loaders"):
        registry._init_loaders()
    if not hasattr(registry, "_get_all"):
        return
    try:
        registry._get_all()
    except Exception as e:
        log.warning(f"Bulk operator import failed ({e}); importing operators one by one")
        for loader in getattr(registry, "loader_map", {}).values():
            for cls_name in getattr(loader, "__all__", []):
                try:
                    getattr(loader, cls_name)
                except Exception as err:
                    log.warning(f"Skipping operator {cls_name}: {err}")


class OperatorRegistry:
    """
    Encapsulates all operator-related business logic,
    including loading, live queries, and cache generation.
    """
    def __init__(self):
        self._op_registry = OPERATOR_REGISTRY
        self._prompt_registry = PROMPT_REGISTRY

        log.info("Initializing OperatorRegistry, loading all operators...")
        _load_all_operators(self._op_registry)

        self.op_obj_map = self._op_registry.get_obj_map()
        self.op_to_type = self._op_registry.get_type_of_objects()
        log.info(f"Loaded {len(self.op_obj_map)} operators.")


    def refresh(self):
        _load_all_operators(self._op_registry)
        self.op_obj_map = self._op_registry.get_obj_map()
        self.op_to_type = self._op_registry.get_type_of_objects()
        return {"num_ops": len(self.op_obj_map)}

    def get_op_list(self, lang: str = "zh") -> list[dict]:
        """Get simplified operator list (computed on demand) for frontend listing."""

        op_list: list[dict] = []
        for op_name, op_cls in self.op_obj_map.items():
            # Type info, three-level classification
            op_type_category = self.op_to_type.get(op_name, "Unknown/Unknown")

            # Format: ['dataflow', 'operators', 'core_text', 'generate', 'text2qa_generator']
            offset = 2 if op_type_category[:2] == ["dataflow", "operators"] else 1
            type1 = op_type_category[offset] if len(op_type_category) > offset else "Unknown"
            type2 = op_type_category[offset + 1] if len(op_type_category) > offset + 1 else "Unknown"

            # Description
            if hasattr(op_cls, "get_desc") and callable(op_cls.get_desc):
                desc = op_cls.get_desc(lang=lang)
            else:
                desc = "N/A"
            desc = str(desc)

            # prompt template
            allowed_prompt_templates = getattr(op_cls, "ALLOWED_PROMPTS", [])
            allowed_prompt_templates = [prompt_name.__name__ for prompt_name in allowed_prompt_templates]

            # Parameter info from .run() (brief only, no full param details)
            op_info = {
                "name": op_name,
                "type": {
                    "level_1": type1,
                    "level_2": type2,
                },
                "description": desc,
                "allowed_prompts": allowed_prompt_templates,
            }
            op_list.append(op_info)

        return op_list
    

    def dump_ops_to_json(self, lang: str = "zh") -> Dict[str, List[Dict[str, Any]]]:
        """
        Run a full operator scan with detailed params and write to ops_{lang}.json cache.
        This is a heavy operation.
        """
        log.info(f"Scanning operators (dump_ops_to_json), generating {OPS_JSON_PATH.with_suffix(f'.{lang}.json')} ...")

        all_ops: Dict[str, List[Dict[str, Any]]] = {}
        default_bucket: List[Dict[str, Any]] = []

        idx = 1
        # Use op_obj_map loaded in __init__
        for op_name, cls in self.op_obj_map.items():
            # Call private helper _gather_single_operator
            category, info = _gather_single_operator(op_name, cls, idx, lang=lang)
            
            all_ops.setdefault(category, []).append(info)   
            default_bucket.append(info)                     
            idx += 1

        all_ops["Default"] = default_bucket

        # Ensure directory exists
        RESOURCE_DIR.mkdir(parents=True, exist_ok=True)
        try:
            with open(OPS_JSON_PATH.with_suffix(f'.{lang}.json'), "w", encoding="utf-8") as f:
                json.dump(all_ops, f, ensure_ascii=False, indent=2)
            log.info(f"Operator info written to {OPS_JSON_PATH.with_suffix(f'.{lang}.json')} ({len(default_bucket)} operators)")
        except Exception as e:
            log.error(f"Failed to write {OPS_JSON_PATH.with_suffix(f'.{lang}.json')}: {e}")
            raise

        return all_ops

    def get_op_details(self, op_name: str, lang: str = "zh") -> Optional[Dict[str, Any]]:
        """Get detailed info for a single operator (including param defaults)."""
        cls = self.op_obj_map.get(op_name)
        if not cls:
            return None

        # Use module-level _gather_single_operator; node_index can be 0 or -1 here
        category, info = _gather_single_operator(op_name, cls, -1, lang=lang)
        return info


# --- compact, agent-facing operator listing ---------------------------------
#
# The full 243-operator catalog is 128 KB and one category can be 24 KB, most of
# it ``get_desc`` prose (71%). MCP clients cap tool results, so a long category
# got truncated and operators registered last (custom ones) were invisible. The
# listing therefore carries a one-line summary plus totals, never truncates
# silently, and marks where the full text and the implementation live.

_BOILERPLATE_PREFIX = re.compile(r"^(?:该|本|这个)算子(?:用于|的作用是|主要|支持|会|将)?[:：]?")
_SENTENCE_RE = re.compile(r".{2,}?[。！？]")
_SUMMARY_MAX = 200
_SHORT_SUMMARY = 25


def summarize_description(text: Any, max_chars: int = _SUMMARY_MAX) -> str:
    """One-or-two sentence summary of ``get_desc`` for listing responses.

    Drops the "该算子用于" boilerplate and caps the length. A very short first
    sentence is extended with the second one, because a 10-character summary is
    not enough to choose an operator.
    """
    raw = str(text or "").strip()
    if not raw:
        return ""
    line = raw.splitlines()[0].strip()
    sentences = _SENTENCE_RE.findall(line)
    if not sentences:
        return _BOILERPLATE_PREFIX.sub("", line).strip()[:max_chars]
    body = _BOILERPLATE_PREFIX.sub("", sentences[0]).strip()
    if len(body) < _SHORT_SUMMARY and len(sentences) > 1:
        body = _BOILERPLATE_PREFIX.sub("", "".join(sentences[:2])).strip()
    return body[:max_chars]


def custom_operator_names(manifest_path: Optional[str] = None) -> set:
    """Names registered at runtime through ``register_operator``."""
    from app.services import operator_registration as registration

    path = manifest_path or os.path.join(
        registration.EXTENSIONS_ROOT, registration.MANIFEST_NAME
    )
    try:
        with open(path, encoding="utf-8") as source:
            manifest = json.load(source)
    except (OSError, ValueError):
        return set()
    return {
        entry["name"]
        for entry in manifest.values()
        if isinstance(entry, dict) and entry.get("name")
    }


def build_operator_list(
    op_list: List[Dict[str, Any]],
    category: str,
    query: Optional[str] = None,
    limit: int = 50,
    custom: Optional[set] = None,
) -> Dict[str, Any]:
    """Category listing for agents: summaries, keyword filter, explicit truncation.

    ``custom`` names sort first so operators registered at runtime are always on
    the first screen. ``total`` counts category matches before ``query`` and
    ``limit``, so a client that truncates the payload makes it visible
    (``returned`` < ``total``).
    """
    custom = set(custom or ())
    items = [op for op in op_list if (op.get("type") or {}).get("level_1") == category]
    total = len(items)

    terms = [t for t in re.split(r"[|\s]+", str(query or "").strip()) if t]
    if terms:
        lowered = [t.lower() for t in terms]

        def matches(op: Dict[str, Any]) -> bool:
            haystack = (
                str(op.get("name", "")) + " " + summarize_description(op.get("description"))
            ).lower()
            return any(term in haystack for term in lowered)

        items = [op for op in items if matches(op)]

    items.sort(key=lambda op: (op.get("name") not in custom, str(op.get("name", ""))))
    shown = items[:limit]
    truncated = len(items) > len(shown)

    if not items and terms:
        hint = (
            f"No operator matched {terms} in category '{category}'. Try broader keywords, "
            "or pick another category from list_operator_categories."
        )
    elif truncated:
        hint = (
            f"Showing {len(shown)} of {len(items)} matches. Narrow with query=<keywords> "
            "(space or | separated) or raise limit (max 200). Call get_operator_detail_by_name"
            "(name=...) for the full description and parameters, get_operator_source(name=...) "
            "for the implementation."
        )
    else:
        hint = (
            "Call get_operator_detail_by_name(name=...) for the full description and parameters, "
            "get_operator_source(name=...) for the implementation. Operators registered at runtime "
            "(source=custom) are listed first."
        )

    return {
        "category": category,
        "query": query,
        "total": total,
        "returned": len(shown),
        "truncated": truncated,
        "hint": hint,
        "operators": [
            {
                "name": op.get("name"),
                "type": op.get("type") or {},
                "summary": summarize_description(op.get("description")),
                "source": "custom" if op.get("name") in custom else "builtin",
                "allowed_prompts": op.get("allowed_prompts") or [],
            }
            for op in shown
        ],
    }


def operator_source(name: str, max_chars: int = 60000) -> Dict[str, Any]:
    """Read an operator class's implementation from the loaded module.

    Reads only already-imported classes (no path argument), so it cannot be used
    to read arbitrary files.
    """
    cls = operator_class(name)
    if cls is None:
        raise LookupError(f"operator '{name}' is not registered")
    try:
        source = inspect.getsource(cls)
    except (OSError, TypeError) as exc:
        raise LookupError(f"source for '{name}' is not available: {exc}") from exc
    try:
        file_path = inspect.getsourcefile(cls) or ""
    except TypeError:
        file_path = ""
    return {
        "name": name,
        "module": getattr(cls, "__module__", ""),
        "file": file_path,
        "chars": len(source),
        "truncated": len(source) > max_chars,
        "source": source[:max_chars],
    }
