"""A filter that drops every row makes downstream nodes skip, not fail."""
import json
import os

import pytest

pytest.importorskip("dataflow", reason="open-dataflow not installed")


@pytest.fixture(autouse=True)
def _load_stubs():
    from app.core.extension_loader import load_dataflow_extensions
    load_dataflow_extensions()


@pytest.mark.parametrize("executor", ["sync", "worker"])
def test_downstream_of_empty_filter_is_skipped(tmp_path, monkeypatch, executor):
    ds_file = tmp_path / "rows.jsonl"
    ds_file.write_text("\n".join(json.dumps({"id": i, "text": ""}) for i in range(3)) + "\n", encoding="utf-8")
    (tmp_path / "dataflow_core" / "api_pipelines").mkdir(parents=True)
    task_dir = tmp_path / "cache"

    from app.core.container import container
    import app.core.config as _cfg
    from app.services.dataset_registry import DatasetRegistry
    from app.services.task_registry import TaskRegistry

    monkeypatch.setattr(_cfg.settings, "CACHE_DIR", str(task_dir), raising=False)
    monkeypatch.setattr(_cfg.settings, "DATAFLOW_CORE_DIR", str(tmp_path / "dataflow_core"), raising=False)
    ds_reg = DatasetRegistry(path=str(tmp_path / "ds.yaml"), scan=False)
    ds = ds_reg.add_or_update({"name": "rows", "root": str(ds_file), "pipeline": "test", "meta": {}})
    monkeypatch.setattr(container, "dataset_registry", ds_reg, raising=False)
    monkeypatch.setattr(container, "task_registry", TaskRegistry(path=str(tmp_path / "t.json")), raising=False)

    config = {
        "file_path": "",
        "input_dataset": {"id": ds["id"]},
        "operators": [
            {"id": "keep", "name": "FieldPresentFilterStub",
             "params": {"init": [{"name": "field", "value": "text"}], "run": []}},
            {"id": "gen", "name": "ImageGenStub",
             "params": {"init": [], "run": [{"name": "input_key", "value": "text"},
                                            {"name": "output_key", "value": "img"}]}},
            {"id": "gen2", "name": "ImageGenStub",
             "params": {"init": [], "run": [{"name": "input_key", "value": "text"},
                                            {"name": "output_key", "value": "img2"}]}},
        ],
        "edges": [{"source": "keep", "target": "gen"}, {"source": "gen", "target": "gen2"}],
    }
    task_id = f"empty_{executor}"
    from app.services.dataflow_engine import DataFlowEngine
    if executor == "sync":
        result = DataFlowEngine().run(pipeline_config=config, task_id=task_id)
    else:
        from app.services.ray_pipeline_executor import dataflow_pipeline_execute
        runtime = {"storage": {"first_entry_file_name": str(ds_file), "cache_path": str(task_dir),
                               "file_name_prefix": "dataflow_cache_step", "cache_type": "jsonl"}}
        result = dataflow_pipeline_execute(config, runtime, task_id, execution_path=None)

    assert result["status"] == "completed", result.get("output", {}).get("error")
    detail = {v["node_id"]: v for v in result["output"]["operators_detail"].values()}
    assert detail["keep"]["status"] == "completed"
    assert detail["keep"]["input_count"] == 3 and detail["keep"]["sample_count"] == 0
    assert detail["keep"]["conversion_rate"] == 0.0  # a lone newline is not a row
    for node in ("gen", "gen2"):
        assert detail[node]["status"] == "skipped"
        assert os.path.exists(detail[node]["output_file"])
