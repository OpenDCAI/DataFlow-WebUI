"""Tests for app/services/operator_registration.py.

The pure validation helpers run without dataflow. Registration itself imports
dataflow, so those cases are skip-gated.
"""
import os

import pytest

from app.services import operator_registration as reg


GOOD_CODE = '''
from dataflow.core import OperatorABC
from dataflow.utils.registry import OPERATOR_REGISTRY
from dataflow.utils.storage import DataFlowStorage


@OPERATOR_REGISTRY.register()
class MyUppercaseOperator(OperatorABC):

    def __init__(self, lang: str = "zh"):
        self.lang = lang

    @staticmethod
    def get_desc(lang: str = "zh") -> str:
        return "uppercases a text column"

    def run(self, storage: DataFlowStorage, input_key: str = "text", output_key: str = "upper") -> str:
        df = storage.read("dataframe")
        df[output_key] = df[input_key].astype(str).str.upper()
        storage.write(df)
        return output_key
'''


def test_validate_good_source():
    tree = reg.validate_operator_source(GOOD_CODE, "MyUppercaseOperator")
    assert tree is not None


def test_rejects_missing_class_name():
    with pytest.raises(reg.OperatorRegistrationError, match="找不到类"):
        reg.validate_operator_source(GOOD_CODE, "OtherName")


def test_rejects_syntax_error():
    with pytest.raises(reg.OperatorRegistrationError, match="语法错误"):
        reg.validate_operator_source("class Broken(:", "Broken")


def test_rejects_missing_registry_decorator():
    code = GOOD_CODE.replace("@OPERATOR_REGISTRY.register()\n", "")
    with pytest.raises(reg.OperatorRegistrationError, match="OPERATOR_REGISTRY.register"):
        reg.validate_operator_source(code, "MyUppercaseOperator")


def test_rejects_missing_operatorabc_base():
    code = GOOD_CODE.replace("(OperatorABC)", "")
    with pytest.raises(reg.OperatorRegistrationError, match="OperatorABC"):
        reg.validate_operator_source(code, "MyUppercaseOperator")


def test_rejects_missing_run_and_get_desc():
    no_run = GOOD_CODE.replace("    def run(", "    def process(")
    with pytest.raises(reg.OperatorRegistrationError, match="run\\(\\)"):
        reg.validate_operator_source(no_run, "MyUppercaseOperator")

    no_desc = GOOD_CODE.replace("    def get_desc(", "    def describe(").replace(
        "staticmethod\n    def describe", "staticmethod\n    def describe"
    )
    with pytest.raises(reg.OperatorRegistrationError, match="get_desc\\(\\)"):
        reg.validate_operator_source(no_desc, "MyUppercaseOperator")


@pytest.mark.parametrize("import_line", [
    "import subprocess",
    "from socket import socket",
    "import shutil",
    "import ctypes",
    "import importlib",
    "from importlib import import_module",
])
def test_rejects_dangerous_imports(import_line):
    code = GOOD_CODE.replace("import os\n", "")  # no-op guard
    code = import_line + "\n" + code
    with pytest.raises(reg.OperatorRegistrationError, match="不允许"):
        reg.validate_operator_source(code, "MyUppercaseOperator")


@pytest.mark.parametrize("call", [
    "eval(x)",
    "exec(x)",
    "__import__('os')",
])
def test_rejects_dynamic_execution(call):
    code = GOOD_CODE.replace(
        "        df[output_key] = df[input_key].astype(str).str.upper()",
        f"        df[output_key] = df[input_key].astype(str).str.upper()\n        {call}",
    )
    with pytest.raises(reg.OperatorRegistrationError, match="不允许"):
        reg.validate_operator_source(code, "MyUppercaseOperator")


@pytest.mark.parametrize("call", [
    "os.system('id')",
    "os.popen('id')",
])
def test_rejects_shell_execution(call):
    code = "import os\n" + GOOD_CODE.replace(
        "        df[output_key] = df[input_key].astype(str).str.upper()",
        f"        df[output_key] = df[input_key].astype(str).str.upper()\n        {call}",
    )
    with pytest.raises(reg.OperatorRegistrationError, match="不允许"):
        reg.validate_operator_source(code, "MyUppercaseOperator")


def test_rejects_builtins_subscript_escape():
    code = GOOD_CODE.replace(
        "        df[output_key] = df[input_key].astype(str).str.upper()",
        "        fn = __builtins__['eval']\n"
        "        df[output_key] = df[input_key].astype(str).str.upper()",
    )
    with pytest.raises(reg.OperatorRegistrationError, match="不允许"):
        reg.validate_operator_source(code, "MyUppercaseOperator")


def test_rejects_dunder_escape():
    code = GOOD_CODE.replace(
        "        df[output_key] = df[input_key].astype(str).str.upper()",
        "        x = ().__class__.__base__.__subclasses__()\n"
        "        df[output_key] = df[input_key].astype(str).str.upper()",
    )
    with pytest.raises(reg.OperatorRegistrationError, match="不允许"):
        reg.validate_operator_source(code, "MyUppercaseOperator")


# --- path handling -----------------------------------------------------------

def test_validate_target_defaults_and_normalisation():
    package, module_rel = reg._validate_target(None, "core_text/generate.py")
    assert package == reg.DEFAULT_PACKAGE
    assert module_rel == "core_text/generate"


@pytest.mark.parametrize("package,module_path", [
    ("../evil", "core_text/generate"),
    ("pkg", "core_text"),
    ("pkg", "../escape/generate"),
    ("pkg", "core text/generate"),
    ("pkg", ""),
])
def test_validate_target_rejects_bad_input(package, module_path):
    with pytest.raises(reg.OperatorRegistrationError):
        reg._validate_target(package, module_path)


def test_safe_join_stays_under_root(tmp_path):
    root = str(tmp_path)
    target = reg._safe_join(root, "pkg", "core_text/generate")
    assert target == os.path.join(root, "pkg", "core_text", "generate.py")
    assert os.path.realpath(target).startswith(os.path.realpath(root) + os.sep)


def test_safe_join_rejects_traversal(tmp_path):
    # module_path is validated separately, but _safe_join must also refuse a
    # package that escapes via a symlinked directory.
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / "link").symlink_to(outside, target_is_directory=True)
    with pytest.raises(reg.OperatorRegistrationError, match="越出扩展目录"):
        reg._safe_join(str(root), "link", "core_text/generate")


def test_ensure_package_files(tmp_path):
    root = str(tmp_path)
    reg._ensure_package_files("pkg", "core_text/generate", root)
    assert os.path.exists(os.path.join(root, "pkg", "__init__.py"))
    assert os.path.exists(os.path.join(root, "pkg", "core_text", "__init__.py"))


# --- end-to-end registration (needs dataflow) --------------------------------

def test_register_operator_hot_reload(tmp_path, monkeypatch):
    pytest.importorskip("dataflow")
    from dataflow.utils.registry import OPERATOR_REGISTRY

    monkeypatch.setattr(reg, "EXTENSIONS_ROOT", str(tmp_path))
    monkeypatch.setattr(reg, "_invalidates_ops_cache", lambda: None)
    monkeypatch.setattr(
        reg, "hot_reload_operator",
        lambda module_name, class_name, target_file_path: _local_register(module_name, class_name, tmp_path),
    )

    result = reg.register_operator(
        name="MyUppercaseOperator",
        code=GOOD_CODE,
        extension_package="user_ops",
        module_path="core_text/generate",
    )
    assert result["status"] == "registered"
    assert os.path.exists(result["file_path"])
    assert "MyUppercaseOperator" in OPERATOR_REGISTRY.get_obj_map()


def _local_register(module_name, class_name, tmp_path):
    """Import the written file under an isolated name and register it."""
    from dataflow.utils.registry import OPERATOR_REGISTRY
    import importlib.util

    target = os.path.join(str(tmp_path), "user_ops", "core_text", "generate.py")
    spec = importlib.util.spec_from_file_location(module_name, target)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    OPERATOR_REGISTRY._obj_map[class_name] = getattr(module, class_name)


def test_register_refuses_overwrite(tmp_path, monkeypatch):
    pytest.importorskip("dataflow")
    monkeypatch.setattr(reg, "EXTENSIONS_ROOT", str(tmp_path))
    monkeypatch.setattr(reg, "_invalidates_ops_cache", lambda: None)
    monkeypatch.setattr(reg, "hot_reload_operator", lambda *a: None)

    reg.register_operator(
        name="MyUppercaseOperator",
        code=GOOD_CODE,
        extension_package="user_ops",
        module_path="core_text/generate",
    )
    with pytest.raises(reg.OperatorRegistrationError, match="文件已存在"):
        reg.register_operator(
            name="MyUppercaseOperator",
            code=GOOD_CODE,
            extension_package="user_ops",
            module_path="core_text/generate",
        )


@pytest.mark.parametrize("call", [
    "re.compile(r\"\\d+\")",
    "pattern.sub(\"\", text)",
])
def test_allows_regex_precompilation(call):
    """re.compile is how text operators pre-compile patterns, not dynamic execution."""
    code = "import re\n" + GOOD_CODE.replace(
        "        df[output_key] = df[input_key].astype(str).str.upper()",
        f"        {call}\n        df[output_key] = df[input_key].astype(str).str.upper()",
    )
    assert reg.validate_operator_source(code, "MyUppercaseOperator") is not None


@pytest.mark.parametrize("call", [
    "compile(src, \"<s>\", \"exec\")",
    "obj.eval(src)",
])
def test_still_rejects_builtin_compile_and_attribute_eval(call):
    code = GOOD_CODE.replace(
        "        df[output_key] = df[input_key].astype(str).str.upper()",
        f"        {call}\n        df[output_key] = df[input_key].astype(str).str.upper()",
    )
    with pytest.raises(reg.OperatorRegistrationError, match="不允许"):
        reg.validate_operator_source(code, "MyUppercaseOperator")
