"""New API pipeline scripts from the installed DataFlow reach an existing core dir."""
from pathlib import Path

import pytest

from app.core import dataflow_setup


def _fake_dataflow(tmp_path: Path, monkeypatch, scripts: dict) -> None:
    pkg = tmp_path / "pkg" / "dataflow"
    api = pkg / "statics" / "pipelines" / "api_pipelines"
    api.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    for name, body in scripts.items():
        (api / name).write_text(body)
    import types
    module = types.ModuleType("dataflow")
    module.__file__ = str(pkg / "__init__.py")
    monkeypatch.setitem(__import__("sys").modules, "dataflow", module)


def test_sync_copies_only_missing_scripts(tmp_path, monkeypatch):
    _fake_dataflow(tmp_path, monkeypatch, {
        "existing.py": "upstream version",
        "agent_image_generation_pipeline.py": "new",
        "_private.py": "skip",
    })
    core = tmp_path / "core"
    (core / "api_pipelines").mkdir(parents=True)
    (core / "api_pipelines" / "existing.py").write_text("local edit")

    added = dataflow_setup.sync_new_api_pipelines(core)

    assert added == ["agent_image_generation_pipeline.py"]
    assert (core / "api_pipelines" / "existing.py").read_text() == "local edit"
    assert not (core / "api_pipelines" / "_private.py").exists()
    assert dataflow_setup.sync_new_api_pipelines(core) == []  # idempotent
