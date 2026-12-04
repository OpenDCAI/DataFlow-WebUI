"""Generic serving-parameter resolution (vlm_serving, teacher_servings, ...)."""
import inspect
from typing import Iterable, Optional

import pytest

from dataflow.core import LLMServingABC
from app.services.serving_params import (
    ServingResolver,
    collect_serving_ids,
    extract_serving_ids,
    serving_param_specs,
)


class FakeChat(LLMServingABC):
    def __init__(self, api_url: str = "http://x", key_name_of_api_key: str = "DF_API_KEY", model_name: str = "m"):
        self.api_url, self.key_name, self.model_name = api_url, key_name_of_api_key, model_name

    def generate_from_input(self, user_inputs, system_prompt=""):
        return [f"{self.model_name}:{x}" for x in user_inputs]

    def start_serving(self):
        pass

    def cleanup(self):
        pass


class FakeRetrieval(LLMServingABC):
    def __init__(self, embedding_serving: LLMServingABC, candidate_k: int = 5):
        self.embedding_serving, self.candidate_k = embedding_serving, candidate_k

    def generate_from_input(self, user_inputs, system_prompt=""):
        return []

    def start_serving(self):
        pass

    def cleanup(self):
        pass


class TTSServingProtocol:  # mirrors the protocol classes used by core_speech operators
    pass


class MultiServingOp:
    def __init__(
        self,
        llm_serving: LLMServingABC,
        vlm_serving,
        *,
        teacher_servings: Iterable[LLMServingABC],
        tts: TTSServingProtocol = None,
        retry_serving: Optional[LLMServingABC] = None,
        system_prompt: str = "",
    ):
        pass


REGISTRY = {
    "chat": {"id": "chat", "cls_name": "FakeChat", "params": [
        {"name": "model_name", "value": "chat-model"},
        {"name": "api_key", "value": "sk-chat"},
    ]},
    "vlm": {"id": "vlm", "cls_name": "FakeChat", "params": [
        {"name": "model_name", "default_value": "vlm-model"},
        {"name": "key_name_of_api_key", "value": "MY_VLM_KEY"},
        {"name": "api_key", "value": "sk-vlm"},
        {"name": "not_an_init_arg", "value": 1},
    ]},
    "emb": {"id": "emb", "cls_name": "FakeChat", "params": [{"name": "model_name", "value": "emb"}]},
    "ret": {"id": "ret", "cls_name": "FakeRetrieval", "params": [
        {"name": "embedding_serving", "value": "emb"},
        {"name": "candidate_k", "value": 9},
    ]},
}
CLASSES = {"FakeChat": FakeChat, "FakeRetrieval": FakeRetrieval}


def _resolver(env, default=None):
    return ServingResolver(REGISTRY.get, CLASSES, default_id=default, environ=env)


def test_specs_cover_names_annotations_and_lists():
    specs = serving_param_specs(MultiServingOp.__init__)
    assert set(specs) == {"llm_serving", "vlm_serving", "teacher_servings", "tts", "retry_serving"}
    assert specs["teacher_servings"].multi and specs["teacher_servings"].required
    assert specs["tts"].required is False  # detected by *ServingProtocol annotation
    assert specs["retry_serving"].required is False
    assert specs["vlm_serving"].required and not specs["vlm_serving"].multi


def test_llm_serving_none_default_still_counts_as_required():
    class Op:
        def __init__(self, llm_serving: LLMServingABC = None):
            pass
    assert serving_param_specs(Op.__init__)["llm_serving"].required


def test_resolve_single_list_and_shared_instances():
    env = {}
    specs = serving_param_specs(MultiServingOp.__init__)
    r = _resolver(env)
    vlm = r.resolve(specs["vlm_serving"], {"id": "vlm"})
    teachers = r.resolve(specs["teacher_servings"], ["chat", {"serving_id": "vlm"}])
    assert isinstance(vlm, FakeChat) and vlm.model_name == "vlm-model"
    assert [t.model_name for t in teachers] == ["chat-model", "vlm-model"]
    assert teachers[1] is vlm  # one instance per serving id per run
    assert r.resolve(specs["retry_serving"], None) is inspect.Parameter.empty


def test_api_key_goes_to_per_serving_env_var():
    env = {}
    r = _resolver(env)
    chat = r.instance("chat")
    vlm = r.instance("vlm")
    # a stored key_name_of_api_key (often the shared class default) is replaced
    # by a per-serving variable so servings never overwrite each other's key
    assert env == {"DF_API_KEY_chat": "sk-chat", "DF_API_KEY_vlm": "sk-vlm"}
    assert chat.key_name == "DF_API_KEY_chat" and vlm.key_name == "DF_API_KEY_vlm"


def test_nested_serving_is_built_and_collected():
    r = _resolver({})
    ret = r.instance("ret")
    assert ret.candidate_k == 9 and ret.embedding_serving.model_name == "emb"
    assert sorted(collect_serving_ids("ret", REGISTRY.get, CLASSES)) == ["emb", "ret"]


def test_required_empty_uses_default_or_fails():
    spec = serving_param_specs(MultiServingOp.__init__)["vlm_serving"]
    with pytest.raises(ValueError, match="required"):
        _resolver({}).resolve(spec, None)
    got = _resolver({}, default=lambda s: "vlm" if s.name == "vlm_serving" else None).resolve(spec, "")
    assert got.model_name == "vlm-model"


def test_single_serving_param_rejects_lists_and_unknown_ids():
    spec = serving_param_specs(MultiServingOp.__init__)["vlm_serving"]
    with pytest.raises(ValueError, match="one serving"):
        _resolver({}).resolve(spec, ["chat", "vlm"])
    with pytest.raises(ValueError, match="not found"):
        _resolver({}).resolve(spec, "missing")


def test_extract_ids_handles_all_shapes():
    assert extract_serving_ids("a") == ["a"]
    assert extract_serving_ids({"id": "a"}) == ["a"]
    assert extract_serving_ids([{"serving_id": "a"}, "b", {}]) == ["a", "b", None]


def test_registry_marks_serving_params_of_multimodal_operators():
    from app.services.operator_registry import _gather_single_operator
    from dataflow.utils.registry import OPERATOR_REGISTRY

    names = ["DecomposeVerifyImageGenerator", "VisualCoTTaskGenerator", "TTSGenerator"]

    def installed(name):
        # Released open-dataflow raises KeyError for an unknown name; the KPS
        # fork returns None.
        try:
            return OPERATOR_REGISTRY.get(name) is not None
        except KeyError:
            return False

    if not all(installed(n) for n in names):
        pytest.skip("installed DataFlow has no KPS multimodal operators")
    marked = {}
    for name in names:
        _, info = _gather_single_operator(name, OPERATOR_REGISTRY.get(name), 0)
        marked[name] = {p["name"]: p["serving"] for p in info["parameter"]["init"] if "serving" in p}
    assert set(marked["DecomposeVerifyImageGenerator"]) == {"llm_serving", "vlm_serving"}
    assert marked["VisualCoTTaskGenerator"]["teacher_servings"]["multi"] is True
    assert set(marked["TTSGenerator"]) == {"tts_serving"}


def test_default_serving_respects_operator_specific_class():
    from app.services.serving_registry import pick_default_serving_id
    servings = {
        "chat": {"cls_name": "APILLMServing_request"},
        "asr": {"cls_name": "APIASRServing"},
        "vlm": {"cls_name": "APIVLMServing_openai"},
    }
    assert pick_default_serving_id(servings, "llm_serving", "Speech2TextGenerator") == "asr"
    assert pick_default_serving_id(servings, "llm_serving", "PromptedGenerator") == "chat"
    assert pick_default_serving_id(servings, "vlm_serving", "ImageMatchEvaluator") == "vlm"
    # no ASR serving registered: do not silently hand a chat model to the ASR operator
    assert pick_default_serving_id({"chat": servings["chat"]}, "llm_serving", "Speech2TextGenerator") is None


def test_spec_records_owner_class():
    assert serving_param_specs(MultiServingOp.__init__)["vlm_serving"].owner == "MultiServingOp"


def test_llm_default_is_chat_even_if_audio_serving_registered_first():
    from app.services.serving_registry import pick_default_serving_id
    servings = {"asr": {"cls_name": "APIASRServing"}, "chat": {"cls_name": "APILLMServing_request"}}
    assert pick_default_serving_id(servings, "llm_serving", "PromptedGenerator") == "chat"


def test_api_keys_of_same_class_do_not_collide():
    env = {}
    registry = {
        "a": {"id": "a", "cls_name": "FakeChat", "params": [
            {"name": "key_name_of_api_key", "value": "DF_API_KEY"}, {"name": "api_key", "value": "k1"}]},
        "b": {"id": "b", "cls_name": "FakeChat", "params": [
            {"name": "key_name_of_api_key", "value": "DF_API_KEY"}, {"name": "api_key", "value": "k2"}]},
    }
    r = ServingResolver(registry.get, CLASSES, environ=env)
    a, b = r.instance("a"), r.instance("b")
    assert env[a.key_name] == "k1" and env[b.key_name] == "k2"


def test_serving_named_kwargs_param_resolved_with_owner():
    from app.services.serving_params import serving_specs_for

    class KwOp:
        def __init__(self, **kwargs):
            pass

    specs = serving_specs_for(KwOp, [{"name": "vlm_serving", "value": "x"}, {"name": "k", "value": 1}])
    assert list(specs) == ["vlm_serving"] and specs["vlm_serving"].owner == "KwOp"
