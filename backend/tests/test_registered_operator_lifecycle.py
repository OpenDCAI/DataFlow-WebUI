"""Regression coverage for registering real operators across process boundaries."""
import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from app.core import extension_loader
from app.core.container import container
from app.services import operator_registration as reg

CODE = '''
from dataflow.core import OperatorABC
from dataflow.utils.registry import OPERATOR_REGISTRY

@OPERATOR_REGISTRY.register()
class ReviewUppercase(OperatorABC):
    @staticmethod
    def get_desc(lang="zh"):
        return "uppercase"

    def run(self, storage, input_key="text", output_key="upper"):
        df = storage.read("dataframe")
        df[output_key] = df[input_key].str.upper()
        storage.write(df)
        return output_key
'''
MODULE = "review_ops.core_text.generate"


@pytest.fixture
def registration_env(tmp_path, monkeypatch):
    pytest.importorskip("dataflow")
    from dataflow.utils.registry import OPERATOR_REGISTRY
    extension_loader.load_dataflow_extensions()
    previous = dict(OPERATOR_REGISTRY._obj_map)
    modules = dict(sys.modules)
    monkeypatch.setattr(reg, "EXTENSIONS_ROOT", str(tmp_path))
    monkeypatch.setattr(extension_loader, "_EXTENSIONS_ROOT", str(tmp_path))
    monkeypatch.setattr(reg, "_invalidates_ops_cache", lambda: None)
    monkeypatch.setattr(container, "operator_registry", None)
    monkeypatch.syspath_prepend(str(tmp_path))
    try:
        yield tmp_path, OPERATOR_REGISTRY
    finally:
        OPERATOR_REGISTRY._obj_map.clear()
        OPERATOR_REGISTRY._obj_map.update(previous)
        for name in list(sys.modules):
            if name == "review_ops" or name.startswith("review_ops."):
                if name in modules:
                    sys.modules[name] = modules[name]
                else:
                    sys.modules.pop(name, None)


def register(code=CODE, overwrite=False):
    return reg.register_operator("ReviewUppercase", code, "review_ops", "core_text/generate", overwrite)


def test_registered_operator_survives_fresh_process_and_executes(registration_env):
    root, _ = registration_env
    register()
    child = '''
import sys
from app.core import extension_loader
from app.core.config import settings
settings._DATAFLOW_EXTENSIONS = []
extension_loader._EXTENSIONS_ROOT = sys.argv[1]
extension_loader.load_dataflow_extensions()
from dataflow.utils.registry import OPERATOR_REGISTRY
from dataflow.utils.storage import FileStorage
from pathlib import Path
import json
root = Path(sys.argv[1])
source = root / 'input.jsonl'
source.write_text('{"text":"Hello"}\\n')
storage = FileStorage(first_entry_file_name=str(source), cache_path=str(root / 'cache'), file_name_prefix='test', cache_type='jsonl')
OPERATOR_REGISTRY.get('ReviewUppercase')().run(storage.step())
assert json.loads((root / 'cache/test_step1.jsonl').read_text())['upper'] == 'HELLO'
print('FRESH_PROCESS_EXECUTED')
'''
    result = subprocess.run([sys.executable, "-c", child, str(root)], capture_output=True, text=True, timeout=90)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "FRESH_PROCESS_EXECUTED" in result.stdout


def test_reused_worker_reloads_changed_operator(registration_env):
    _, registry = registration_env
    register()
    old_module = sys.modules[MODULE]
    old_class = registry.get("ReviewUppercase")
    register(CODE.replace('"uppercase"', '"lowercase"'), overwrite=True)
    # Emulate a worker that still has the previous class/module in memory.
    sys.modules[MODULE] = old_module
    registry._obj_map["ReviewUppercase"] = old_class
    extension_loader.load_dataflow_extensions()
    assert registry.get("ReviewUppercase").get_desc() == "lowercase"


def test_failed_overwrite_restores_file_module_and_registry(registration_env):
    root, registry = registration_env
    result = register()
    previous_class = registry.get("ReviewUppercase")
    previous_module = sys.modules[MODULE]
    previous_source = open(result["file_path"]).read()
    manifest = (root / reg.MANIFEST_NAME).read_bytes()
    with pytest.raises(RuntimeError, match="broken import"):
        register(CODE + '\nraise RuntimeError("broken import")\n', overwrite=True)
    assert registry.get("ReviewUppercase") is previous_class
    assert sys.modules[MODULE] is previous_module
    assert open(result["file_path"]).read() == previous_source
    assert (root / reg.MANIFEST_NAME).read_bytes() == manifest


def test_failed_first_registration_leaves_no_operator(registration_env):
    root, registry = registration_env
    with pytest.raises(RuntimeError):
        register(CODE + '\nraise RuntimeError("broken import")\n')
    assert "ReviewUppercase" not in registry.get_obj_map()
    assert MODULE not in sys.modules
    assert not (root / "review_ops/core_text/generate.py").exists()
    register()  # A corrected retry does not require overwrite.


def test_manifest_failure_rolls_back_registration(registration_env, monkeypatch):
    root, registry = registration_env
    def fail(*_):
        raise OSError("manifest unavailable")
    monkeypatch.setattr(reg, "_persist_registration", fail)
    with pytest.raises(OSError, match="manifest unavailable"):
        register()
    assert "ReviewUppercase" not in registry.get_obj_map()
    assert MODULE not in sys.modules
    assert not (root / "review_ops/core_text/generate.py").exists()


def test_cannot_replace_operator_from_another_module(registration_env):
    root, registry = registration_env
    original = type("ReviewUppercase", (), {"__module__": "other_package.operators"})
    registry._obj_map["ReviewUppercase"] = original
    with pytest.raises(reg.OperatorRegistrationError, match="其他模块"):
        register(overwrite=True)
    assert registry.get("ReviewUppercase") is original
    assert not (root / "review_ops/core_text/generate.py").exists()


def test_registered_operator_has_correct_category_and_type(registration_env):
    _, registry = registration_env
    register()
    from app.services.operator_registry import _gather_single_operator, OperatorRegistry
    category, info = _gather_single_operator("ReviewUppercase", registry.get("ReviewUppercase"), 0)
    assert category == "core_text"
    assert info["type"] == {"level_1": "core_text", "level_2": "generate"}
    view = OperatorRegistry.__new__(OperatorRegistry)
    view.op_obj_map = {"ReviewUppercase": registry.get("ReviewUppercase")}
    view.op_to_type = registry.get_type_of_objects()
    assert view.get_op_list()[0]["type"] == info["type"]
