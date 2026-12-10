"""A pipeline with explicit but broken edges fails instead of running linearly."""
import json

import pytest

pytest.importorskip("dataflow", reason="open-dataflow not installed")


@pytest.fixture(autouse=True)
def _load_stubs():
    from app.core.extension_loader import load_dataflow_extensions
    load_dataflow_extensions()


@pytest.mark.parametrize("executor", ["sync", "worker"])
@pytest.mark.parametrize("edges", [
    [{"source": "keep", "target": "missing_node"}],
    [{"source": "keep", "target": "gen"}, {"source": "gen", "target": "keep"}],
])
def test_broken_dag_fails_up_front(tmp_path, monkeypatch, executor, edges):
    ds_file = tmp_path / "rows.jsonl"
    ds_file.write_text(json.dumps({"id": 0, "text": "hello"}) + "\n", encoding="utf-8")
    (tmp_path / "dataflow_core" / "api_pipelines").mkdir(parents=True)

    from app.core.container import container
    import app.core.config as _cfg
    from app.services.dataset_registry import DatasetRegistry
    from app.services.task_registry import TaskRegistry

    monkeypatch.setattr(_cfg.settings, "CACHE_DIR", str(tmp_path / "cache"), raising=False)
    monkeypatch.setattr(_cfg.settings, "DATAFLOW_CORE_DIR", str(tmp_path / "dataflow_core"), raising=False)
    ds_reg = DatasetRegistry(path=str(tmp_path / "ds.yaml"), scan=False)
    ds = ds_reg.add_or_update({"name": "rows", "root": str(ds_file), "pipeline": "test", "meta": {}})
    monkeypatch.setattr(container, "dataset_registry", ds_reg, raising=False)
    monkeypatch.setattr(container, "task_registry", TaskRegistry(path=str(tmp_path / "t.json")), raising=False)

    config = {
        "file_path": "", "input_dataset": {"id": ds["id"]},
        "operators": [
            {"id": "keep", "name": "FieldPresentFilterStub", "params": {"init": [], "run": []}},
            {"id": "gen", "name": "ImageGenStub", "params": {"init": [], "run": [
                {"name": "input_key", "value": "text"}, {"name": "output_key", "value": "img"}]}},
        ],
        "edges": edges,
    }
    from app.services.dataflow_engine import DataFlowEngine
    if executor == "sync":
        result = DataFlowEngine().run(pipeline_config=config, task_id=f"bad_{executor}")
    else:
        from app.services.ray_pipeline_executor import dataflow_pipeline_execute
        runtime = {"storage": {"first_entry_file_name": str(ds_file), "cache_path": str(tmp_path / "cache"),
                               "file_name_prefix": "dataflow_cache_step", "cache_type": "jsonl"}}
        result = dataflow_pipeline_execute(config, runtime, f"bad_{executor}", execution_path=None)

    assert result["status"] == "failed"
    assert "Invalid pipeline DAG" in json.dumps(result["output"], ensure_ascii=False)
