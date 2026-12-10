import yaml, os
import importlib
import inspect
from typing import Dict, List, Any
from app.core.config import settings
"""
Registry Yaml Format:
{
    "{id}":{
        "name": "APILLMServing_1",
        "cls_name": "APILLMServing_request",
        "params": {
            ...
        }
    }
}
"""
SERVING_MODULE = importlib.import_module("dataflow.serving")

# API-backed serving classes exposed to pipelines.  Local GPU servings (vLLM,
# sglang, ...) are left out: the harness targets API-only deployments.
# Classes missing from the installed DataFlow version are skipped, so the
# harness still starts against an older open-dataflow.
SERVING_MODULE_ALL = [
    "APILLMServing_request",
    "APIVLMServing_openai",         # vision-language chat (VQA, image verification)
    "APIASRServing",                # speech -> text
    "APITTSServing",                # text -> speech
    "APIForcedAlignerServing",      # word/char timestamps
    "APIDiarizationServing",        # speaker segments
    "APISEDServing",                # sound event detection
    "APIEmbeddingServing",          # text embeddings
    "APIMultimodalEmbeddingServing",  # text / image / video embeddings
    "APIRerankServing",
    "LocalVectorRetrievalServing",  # retrieval over an index built by VectorIndexGenerator
]

SERVING_CLS_REGISTRY = {
    cls_name: getattr(SERVING_MODULE, cls_name)
    for cls_name in SERVING_MODULE_ALL
    if hasattr(SERVING_MODULE, cls_name)
}



# Serving classes a parameter expects.  Used to pick a default serving for an
# empty required parameter and to warn when a configured serving has another
# class.  Operator-specific entries win over the parameter-name entries
# (Speech2TextGenerator takes its ASR backend through ``llm_serving``).
_PREFERRED_CLASSES = {
    "llm_serving": ("APILLMServing_request",),
    "vlm_serving": ("APIVLMServing_openai",),
    "tts_serving": ("APITTSServing",),
    "asr_serving": ("APIASRServing",),
    "alignment_serving": ("APIForcedAlignerServing",),
    "rerank_serving": ("APIRerankServing",),
    "embedding_serving": ("APIEmbeddingServing", "APIMultimodalEmbeddingServing"),
}
_OPERATOR_PREFERRED_CLASSES = {
    ("Speech2TextGenerator", "llm_serving"): ("APIASRServing",),
    ("Speech2TextGenerator", "retry_serving"): ("APIASRServing",),
    ("SpeakerDiarizationGenerator", "serving"): ("APIDiarizationServing",),
    ("SoundEventDetectionGenerator", "serving"): ("APISEDServing",),
    ("MultimodalEmbeddingGenerator", "embedding_serving"): ("APIMultimodalEmbeddingServing",),
    # Chinese visual CoT chain: every model call carries images.
    ("ChineseImageQARefiner", "llm_serving"): ("APIVLMServing_openai",),
    ("VisualCoTDifficultyFilter", "llm_serving"): ("APIVLMServing_openai",),
    ("VisualCoTDifficultyFilter", "verifier_serving"): ("APIVLMServing_openai",),
    ("VisualCoTTaskGenerator", "teacher_servings"): ("APIVLMServing_openai",),
    ("VisualCoTTaskGenerator", "verifier_serving"): ("APIVLMServing_openai",),
    ("VisualCoTCandidateEvaluator", "llm_serving"): ("APIVLMServing_openai",),
    ("PromptedVQAGenerator", "llm_serving"): ("APIVLMServing_openai",),
    ("VideoCaptionGenerator", "vlm_serving"): ("APIVLMServing_openai",),
    ("VideoQAGenerator", "vlm_serving"): ("APIVLMServing_openai",),
}


def expected_serving_classes(operator: str, param_name: str) -> tuple:
    """Serving classes ``operator.param_name`` expects; empty when unknown."""
    return _OPERATOR_PREFERRED_CLASSES.get((operator, param_name)) or _PREFERRED_CLASSES.get(param_name, ())

# Classes whose test endpoint can send a plain text prompt.
CHAT_SERVING_CLASSES = ("APILLMServing_request", "APIVLMServing_openai")


def takes_api_key(cls_name: str) -> bool:
    """True when a serving class reads its key from ``key_name_of_api_key``.

    For those classes the UI and API expose a write-only ``api_key`` field
    instead of the env-var name; the harness sets the env var at build time.
    """
    cls = SERVING_CLS_REGISTRY.get(cls_name)
    if cls is None:
        return False
    try:
        return "key_name_of_api_key" in inspect.signature(cls.__init__).parameters
    except (TypeError, ValueError):
        return False


def pick_default_serving_id(
    all_servings: Dict[str, Any] | None, param_name: str, operator: str = ""
) -> str | None:
    """Pick a serving for an empty required parameter (DEFAULT_SERVING_FILLING)."""
    if not all_servings:
        return None
    preferred = expected_serving_classes(operator, param_name)
    if preferred:
        for sid, info in all_servings.items():
            if (info or {}).get("cls_name") in preferred:
                return sid
        if operator and (operator, param_name) in _OPERATOR_PREFERRED_CLASSES:
            return None  # a chat serving would only fail later with a confusing error
    ids = list(all_servings)
    if param_name == "embedding_serving" and len(ids) > 1:
        return ids[1]  # legacy convention: the second registered serving is the embedder
    return ids[0]


def make_serving_resolver(lookup, all_servings_fn=None, default_filling: bool = False):
    """ServingResolver bound to SERVING_CLS_REGISTRY.

    ``lookup(id)`` returns a registry entry; ``all_servings_fn()`` returns the
    whole registry and is only needed when ``default_filling`` is on.
    """
    from app.services.serving_params import ServingResolver

    default_id = None
    if default_filling and all_servings_fn is not None:
        def default_id(spec):
            return pick_default_serving_id(all_servings_fn(), spec.name, spec.owner)
    return ServingResolver(lookup, SERVING_CLS_REGISTRY, default_id=default_id)


def register_serving_class(cls_name: str, cls) -> None:
    """Register a custom serving class into SERVING_CLS_REGISTRY.

    Call this from a DataFlow extension module (loaded via _DATAFLOW_EXTENSIONS)
    before the container's ServingRegistry is initialised so that pipeline
    configs can reference it by cls_name.

    Example (in a multimodal extension)::

        from app.services.serving_registry import register_serving_class
        from myext.vlm_serving import MultimodalAPIServing
        register_serving_class("MultimodalAPIServing", MultimodalAPIServing)
    """
    if cls_name in SERVING_CLS_REGISTRY:
        return  # idempotent
    SERVING_CLS_REGISTRY[cls_name] = cls

class ServingRegistry:
    """Serving管理类，负责管理算子所需的LLM Serving实例的参数。主要用于**API Serving**"""
    def __init__(self, path: str | None = None):
        self.path = path or settings.SERVING_REGISTRY
        self._ensure()

    def _ensure(self):
        if not os.path.exists(self.path):
            with open(self.path, 'w') as f:
                yaml.dump({}, f)
                
    def _get_all(self):
        with open(self.path, 'r') as f:
            data = yaml.safe_load(f)
        return data
    
    def _get(self, id: str) -> Dict[str, Any] | None:
        data = self._get_all()
        item = data.get(id)
        if not item:
            return None
        item['id'] = id
        return item
                
    def _set(self, name: str, cls_name: str, params: List[Dict[str, Any]]) -> str:
        data = self._get_all() or {}
        id = os.urandom(8).hex()
        data[id] = {
            "name": name,
            "cls_name": cls_name,
            "params": params
        }
        with open(self.path, 'w') as f:
            yaml.dump(data, f)
        return id

    def _update(self, id: str, name: str | None = None, cls_name: str | None = None, params: List[Dict[str, Any]] | None = None) -> bool:
        data = self._get_all()
        if id not in data:
            return False
        
        if name:
            data[id]["name"] = name
        if cls_name:
            raise ValueError("cls_name is not allowed to be updated")
        if params is not None:
            # Update parameter values only, keeping other metadata
            current_params_map = {p['name']: p for p in data[id].get("params", [])}
            
            for new_p in params:
                pname = new_p.get('name')
                if pname in current_params_map:
                    # Only update the value if present in the new param
                    if 'value' in new_p:
                         current_params_map[pname]['value'] = new_p['value']
                else:
                     # If it's a new parameter (like api_key), add it
                     current_params_map[pname] = new_p
                     
            data[id]["params"] = list(current_params_map.values())
            
        with open(self.path, 'w') as f:
            yaml.dump(data, f)
        return True

    def _delete(self, id: str) -> bool:
        data = self._get_all()
        if id not in data:
            return False
        del data[id]
        with open(self.path, 'w') as f:
            yaml.dump(data, f)
        return True

    def get_serving_classes(self) -> List[Dict[str, Any]]:
        """获取所有注册的Serving类及其初始化参数信息"""
        result = []
        for cls_name, cls in SERVING_CLS_REGISTRY.items():
            params = []
            init_method = getattr(cls, "__init__", None)
            if init_method:
                try:
                    sig = inspect.signature(init_method)
                    for name, param in sig.parameters.items():
                        if name == "self":
                            continue
                        
                        # Get type string
                        if param.annotation != inspect.Parameter.empty:
                            if hasattr(param.annotation, "__name__"):
                                p_type = param.annotation.__name__
                            else:
                                p_type = str(param.annotation)
                        else:
                            p_type = "Any"
                                                        
                        # Get default value
                        default_val = None
                        required = True
                        if param.default != inspect.Parameter.empty:
                            default_val = param.default
                            required = False
                            # Handle un-serializable defaults
                            if isinstance(default_val, (type,  property)):
                                default_val = str(default_val)
                            # simple check
                            try:
                                import json
                                json.dumps(default_val)
                            except:
                                default_val = str(default_val)
                        if param.kind == inspect.Parameter.VAR_KEYWORD:
                            p_type = "dict"
                            ## default value is {}
                            default_val = {}
                            required = False

                        
                        params.append({
                            "name": name,
                            "type": p_type,
                            "default_value": default_val,
                            "required": required
                        })
                except ValueError:
                    pass
            
            result.append({
                "cls_name": cls_name,
                "params": params
            })
        return result
        
# _SERVING_REGISTRY = ServingRegistry()