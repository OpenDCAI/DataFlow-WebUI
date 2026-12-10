"""KPS multimodal operators run inside the harness DAG executors.

Exercises the integration points the stub operators cannot:
- serving params other than llm_serving (vlm_serving) built from the serving
  registry with a non-APILLMServing_request class;
- operator default ``save_dir='./dataflow_output/...'`` anchored under the node
  cache dir instead of the cwd (api_pipelines/);
- generate -> filter -> eval chain of real DataFlow operators.

Skipped when the installed DataFlow does not ship the KPS core_vision operators.
"""
import json
import os

import pytest

pytest.importorskip("dataflow", reason="open-dataflow not installed")
from dataflow.utils.registry import OPERATOR_REGISTRY  # noqa: E402

def _has_operator(name):
    # Released open-dataflow raises KeyError for an unknown name; the KPS fork
    # returns None. Either way this means the operator is not installed.
    try:
        return OPERATOR_REGISTRY.get(name) is not None
    except KeyError:
        return False


if not _has_operator("SkillRouteImageGenerator"):
    pytest.skip("installed DataFlow has no KPS core_vision operators", allow_module_level=True)

from dataflow.core import LLMServingABC  # noqa: E402
from dataflow.utils import generation_backends as gb  # noqa: E402

FAKE_PNG = b"\x89PNG\r\n\x1a\n" + b"fake-image-data"


class FakeChatServing(LLMServingABC):
    """Routes to a known skill and returns a rewritten prompt."""

    def __init__(self, api_url: str = "http://fake", key_name_of_api_key: str = "DF_API_KEY",
                 model_name: str = "fake-llm"):
        self.key_name_of_api_key = key_name_of_api_key

    def generate_from_input(self, user_inputs, system_prompt=""):
        if "Skill Router" in (system_prompt or ""):
            return ["text_rendering"] * len(user_inputs)
        return ["一只戴红色宇航员头盔的柴犬"] * len(user_inputs)

    def start_serving(self):
        pass

    def cleanup(self):
        pass


class FakeVLMServing(FakeChatServing):
    def generate_from_input_one_image(self, image_paths, text_prompts, **kwargs):
        # The key must have been exported by the harness under the configured name.
        assert os.environ.get(self.key_name_of_api_key) == "sk-vlm"
        return ["yes"] * len(image_paths)


@pytest.mark.parametrize("executor", ["sync", "worker"])
def test_kps_image_generation_chain(tmp_path, monkeypatch, executor):
    ds_file = tmp_path / "prompts.jsonl"
    ds_file.write_text(
        "\n".join(json.dumps({"id": i, "prompt": p}, ensure_ascii=False)
                  for i, p in enumerate(["一只戴宇航员头盔的柴犬", ""])) + "\n",
        encoding="utf-8",
    )
    api_pipelines = tmp_path / "dataflow_core" / "api_pipelines"
    api_pipelines.mkdir(parents=True)
    task_dir = tmp_path / "cache"
    task_id = f"kps_img_{executor}"

    monkeypatch.setattr(gb, "relay_image_bytes", lambda **kw: FAKE_PNG)
    monkeypatch.setenv("DF_IMAGE_API_KEY", "test-key")

    from app.core.container import container
    import app.core.config as _cfg
    from app.services import serving_registry as sr
    from app.services.dataset_registry import DatasetRegistry
    from app.services.task_registry import TaskRegistry

    monkeypatch.setattr(_cfg.settings, "CACHE_DIR", str(task_dir), raising=False)
    monkeypatch.setattr(_cfg.settings, "DATAFLOW_CORE_DIR", str(tmp_path / "dataflow_core"), raising=False)
    monkeypatch.setattr(_cfg.settings, "BASE_DIR", str(tmp_path), raising=False)
    monkeypatch.setitem(sr.SERVING_CLS_REGISTRY, "FakeChatServing", FakeChatServing)
    monkeypatch.setitem(sr.SERVING_CLS_REGISTRY, "FakeVLMServing", FakeVLMServing)

    serving_reg = sr.ServingRegistry(path=str(tmp_path / "serving.yaml"))
    llm_id = serving_reg._set("llm", "FakeChatServing", [{"name": "model_name", "value": "m"}])
    vlm_id = serving_reg._set("vlm", "FakeVLMServing", [
        {"name": "key_name_of_api_key", "value": "KPS_TEST_VLM_KEY"},
        {"name": "api_key", "value": "sk-vlm"},
    ])
    ds_reg = DatasetRegistry(path=str(tmp_path / "ds.yaml"), scan=False)
    ds = ds_reg.add_or_update({"name": "prompts", "root": str(ds_file), "pipeline": "test", "meta": {}})

    monkeypatch.setattr(container, "serving_registry", serving_reg, raising=False)
    monkeypatch.setattr(container, "dataset_registry", ds_reg, raising=False)
    monkeypatch.setattr(container, "task_registry", TaskRegistry(path=str(tmp_path / "tasks.json")), raising=False)
    monkeypatch.delenv("KPS_TEST_VLM_KEY", raising=False)

    pipeline_config = {
        "file_path": "",
        "input_dataset": {"id": ds["id"]},
        "operators": [
            {"id": "gen", "name": "SkillRouteImageGenerator", "params": {
                "init": [
                    {"name": "llm_serving", "value": llm_id},
                    {"name": "api_base", "value": "http://image.invalid"},
                ],
                "run": [{"name": "input_key", "value": "prompt"}, {"name": "output_key", "value": "image_path"}],
            }},
            {"id": "keep", "name": "GeneratedArtifactFilter", "params": {
                "init": [], "run": [{"name": "input_key", "value": "image_path"}],
            }},
            {"id": "score", "name": "ImageMatchEvaluator", "params": {
                "init": [{"name": "vlm_serving", "value": {"id": vlm_id}}],
                "run": [{"name": "input_image_key", "value": "image_path"},
                        {"name": "input_prompt_key", "value": "prompt"}],
            }},
        ],
        "edges": [{"source": "gen", "target": "keep"}, {"source": "keep", "target": "score"}],
    }

    from app.services.dataflow_engine import DataFlowEngine
    if executor == "sync":
        result = DataFlowEngine().run(pipeline_config=pipeline_config, task_id=task_id)
    else:
        from app.services.ray_pipeline_executor import dataflow_pipeline_execute
        runtime = DataFlowEngine.decode_hashed_arguments(pipeline_config, task_id)
        assert set(runtime["serving_map"]) == {llm_id, vlm_id}
        result = dataflow_pipeline_execute(pipeline_config, runtime, task_id, execution_path=None)

    assert result["status"] == "completed", result.get("output", {}).get("error")
    detail = {v["node_id"]: v for v in result["output"]["operators_detail"].values()}

    rows = [json.loads(line) for line in open(detail["score"]["output_file"], encoding="utf-8")]
    assert len(rows) == 1  # the empty-prompt row produced no image and was filtered
    image_path = rows[0]["image_path"]
    node_dir = os.path.join(str(task_dir), f"{task_id}_output", "nodes", "gen")
    assert image_path.startswith(node_dir + os.sep), image_path  # not under api_pipelines/
    assert os.path.isfile(image_path)
    assert rows[0]["ImageMatchScore"] == 1
    assert not any(api_pipelines.iterdir())  # nothing written to the shared cwd
    assert detail["keep"]["conversion_rate"] == 0.5
