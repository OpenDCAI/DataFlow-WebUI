"""Node storage keeps JSON types (ids like "001", nested records) intact."""
import inspect
import json

import pytest

pytest.importorskip("dataflow", reason="open-dataflow not installed")
from dataflow.utils.storage import FileStorage  # noqa: E402

from app.services.node_io import build_node_storage  # noqa: E402

if "preserve_json_types" not in inspect.signature(FileStorage.__init__).parameters:
    pytest.skip("installed DataFlow FileStorage has no preserve_json_types", allow_module_level=True)


def test_node_storage_preserves_string_ids_and_nested_records(tmp_path):
    src = tmp_path / "in.jsonl"
    rows = [
        {"recording_id": "001", "speech_result": {"segments": [{"id": 0, "transcript": "你好"}]}},
        {"recording_id": "010", "speech_result": {"segments": []}},
    ]
    src.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")

    storage = build_node_storage(str(src), str(tmp_path / "cache"), "t", "n").step()
    frame = storage.read("dataframe")
    assert frame["recording_id"].tolist() == ["001", "010"]
    assert frame["speech_result"][0]["segments"][0]["transcript"] == "你好"
