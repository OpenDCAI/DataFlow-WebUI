"""Node storage keeps JSON types for speech operators only."""
import inspect
import json

import pytest

pytest.importorskip("dataflow", reason="open-dataflow not installed")
from dataflow.utils.storage import FileStorage  # noqa: E402

from app.services.node_io import build_node_storage  # noqa: E402

if "preserve_json_types" not in inspect.signature(FileStorage.__init__).parameters:
    pytest.skip("installed DataFlow FileStorage has no preserve_json_types", allow_module_level=True)

SPEECH = "dataflow.operators.core_speech.generate.speech_input_preparer"


def _write(tmp_path, rows):
    src = tmp_path / "in.jsonl"
    src.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    return str(src)


def test_speech_node_preserves_string_ids_and_nested_records(tmp_path):
    src = _write(tmp_path, [
        {"recording_id": "001", "speech_result": {"segments": [{"id": 0, "transcript": "你好"}]}},
        {"recording_id": "010", "speech_result": {"segments": []}},
    ])
    frame = build_node_storage(src, str(tmp_path / "c"), "t", "n", SPEECH).step().read("dataframe")
    assert frame["recording_id"].tolist() == ["001", "010"]
    assert frame["speech_result"][0]["segments"][0]["transcript"] == "你好"


def test_text_node_still_writes_nan_and_arrays(tmp_path):
    import numpy as np

    src = _write(tmp_path, [{"text": "a", "score": 0.9}, {"text": "b"}])
    storage = build_node_storage(src, str(tmp_path / "c"), "t", "n",
                                 "dataflow.operators.general_text.filter.x").step()
    frame = storage.read("dataframe")
    frame["vec"] = [np.array([1.0, 2.0]), np.array([3.0, 4.0])]
    storage.write(frame)  # raised ValueError/TypeError with preserve_json_types on
