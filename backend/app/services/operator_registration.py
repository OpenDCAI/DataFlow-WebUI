"""Register operator source code into an importable DataFlow extension package.

Used by the ``register_operator`` MCP tool (POST /api/v1/operators/register) so an
agent can turn generated code into a live operator without restarting the server.

Safety posture (single-user local tool, but this endpoint writes Python and then
imports it — so it must not become an arbitrary-code-write primitive):
- the target path is resolved with ``realpath`` and must stay under
  ``backend/dataflow_extensions``
- the class name must match ``name`` and subclass ``OperatorABC``
- the source must carry ``@OPERATOR_REGISTRY.register()``
- dangerous imports / dynamic-eval calls are statically rejected

This is still code execution by design (pipeline execution already is, per
docs/architecture/overview.md); the checks narrow the blast radius, they do not
sandbox.
"""
from __future__ import annotations

import ast
import importlib
import hashlib
import json
import tempfile
from threading import RLock
import os
import re
from typing import Any, Dict, List, Optional, Tuple

from app.core.logger_setup import get_logger

logger = get_logger(__name__)

EXTENSIONS_ROOT = os.path.normpath(
    os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "dataflow_extensions",
    )
)

REGISTRATION_LOCK = RLock()
MANIFEST_NAME = ".registered_operators.json"

DEFAULT_PACKAGE = "user_ops"
_SAFE_MODULE_SEGMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

# Imports that would let a "just an operator" snippet reach the host.
_BANNED_IMPORTS = {
    "subprocess", "socket", "shutil", "pty", "multiprocessing",
    "ctypes", "pickle", "marshal", "shelve", "importlib",
}
# ``open`` is deliberately NOT banned: media-generating operators must write
# image/audio/video files (see mm_stubs). This check narrows the blast radius
# for accidental host access, it is not a sandbox.
# Bare builtins an operator must never call.
_BANNED_CALLS = {"eval", "exec", "compile", "__import__", "breakpoint", "input"}
# Attribute calls to reject by method name alone. "compile" is deliberately
# absent: re.compile() is how text operators pre-compile their patterns, and
# a module attribute named compile is not the builtin.
_BANNED_CALL_ATTRS = {"eval", "exec", "__import__", "breakpoint"}
_BANNED_ATTRS = {"system", "popen"}  # os.system, os.popen
_BANNED_DUNDERS = {
    "__subclasses__", "__globals__", "__builtins__", "__loader__",
    "__spec__", "__reduce__", "__reduce_ex__", "__getattribute__",
}


class OperatorRegistrationError(ValueError):
    """Raised when the submitted operator fails validation or cannot be written."""


def _validate_target(package: str, module_path: str) -> Tuple[str, str]:
    """Return ``(package, module_rel_path)`` after validating both segments."""
    package = (package or DEFAULT_PACKAGE).strip()
    if not _SAFE_MODULE_SEGMENT.match(package):
        raise OperatorRegistrationError(
            f"extension_package 必须是合法 Python 包名（字母/数字/下划线，不以数字开头）：{package!r}"
        )

    module_path = (module_path or "").strip().strip("/")
    if module_path.endswith(".py"):
        module_path = module_path[:-3]
    if not module_path:
        raise OperatorRegistrationError(
            "module_path 不能为空。示例：'core_text/generate'（决定算子归属的类别）"
        )
    segments = module_path.split("/")
    if len(segments) < 2:
        raise OperatorRegistrationError(
            f"module_path 至少需要两级，形如 '<category>/<file>'（例如 core_vision/generate）：{module_path!r}"
        )
    for segment in segments:
        if not _SAFE_MODULE_SEGMENT.match(segment):
            raise OperatorRegistrationError(
                f"module_path 含非法片段 {segment!r}；只允许字母/数字/下划线。"
            )
    return package, "/".join(segments)


def _safe_join(root: str, package: str, module_path: str) -> str:
    target = os.path.normpath(os.path.join(root, package, *module_path.split("/"))) + ".py"
    real_root = os.path.realpath(root)
    real_target = os.path.realpath(target)
    if not (real_target == real_root or real_target.startswith(real_root + os.sep)):
        raise OperatorRegistrationError(f"目标路径越出扩展目录：{target}")
    return real_target


def _static_safety_check(tree: ast.AST, class_name: str) -> None:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] in _BANNED_IMPORTS:
                    raise OperatorRegistrationError(
                        f"不允许导入 '{alias.name}'：算子代码应当在 storage/dataframe 上工作。"
                    )
        elif isinstance(node, ast.ImportFrom):
            root = (node.module or "").split(".")[0]
            if root in _BANNED_IMPORTS:
                raise OperatorRegistrationError(
                    f"不允许从 '{node.module}' 导入：算子代码应当在 storage/dataframe 上工作。"
                )
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id in _BANNED_CALLS:
                raise OperatorRegistrationError(
                    f"不允许调用 '{func.id}'：算子不应动态执行代码。"
                )
            if isinstance(func, ast.Attribute) and func.attr in _BANNED_CALL_ATTRS | _BANNED_ATTRS:
                raise OperatorRegistrationError(
                    f"不允许调用 '*.{func.attr}'：算子不应动态执行代码或直接访问系统。"
                )
        elif isinstance(node, ast.Attribute):
            if node.attr in _BANNED_DUNDERS:
                raise OperatorRegistrationError(
                    f"不允许访问 '{node.attr}'。"
                )
        elif isinstance(node, ast.Subscript):
            # Catch __builtins__["eval"] and similar subscript access to banned dunders
            if isinstance(node.value, ast.Name) and node.value.id in _BANNED_DUNDERS:
                raise OperatorRegistrationError(
                    f"不允许下标访问 '{node.value.id}'。"
                )


def validate_operator_source(code: str, name: str) -> ast.Module:
    """Parse and validate operator source. Returns the AST for reuse."""
    if not isinstance(code, str) or not code.strip():
        raise OperatorRegistrationError("code 不能为空。")
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        raise OperatorRegistrationError(
            f"代码语法错误：第 {exc.lineno} 行 {exc.msg}"
        ) from exc

    _static_safety_check(tree, name)

    class_defs = [n for n in tree.body if isinstance(n, ast.ClassDef)]
    target = next((c for c in class_defs if c.name == name), None)
    if target is None:
        found = ", ".join(c.name for c in class_defs) or "(无)"
        raise OperatorRegistrationError(
            f"代码中找不到类 '{name}'。找到的类：{found}。"
            " name 必须与算子类名完全一致。"
        )

    base_names = set()
    for base in target.bases:
        if isinstance(base, ast.Name):
            base_names.add(base.id)
        elif isinstance(base, ast.Attribute):
            base_names.add(base.attr)
    if "OperatorABC" not in base_names:
        raise OperatorRegistrationError(
            f"类 '{name}' 必须继承 OperatorABC（当前基类：{sorted(base_names) or '(无)'}）。"
        )

    decorated = False
    for dec in target.decorator_list:
        source = ast.unparse(dec)
        if "OPERATOR_REGISTRY.register" in source:
            decorated = True
            break
    if not decorated:
        raise OperatorRegistrationError(
            f"类 '{name}' 缺少 @OPERATOR_REGISTRY.register() 装饰器。"
        )

    if not any(isinstance(n, ast.FunctionDef) and n.name == "run" for n in target.body):
        raise OperatorRegistrationError(f"类 '{name}' 缺少 run() 方法。")
    if not any(isinstance(n, ast.FunctionDef) and n.name == "get_desc" for n in target.body):
        raise OperatorRegistrationError(
            f"类 '{name}' 缺少 get_desc() 静态方法（zh/en 双语描述是注册约定）。"
        )
    return tree


def _ensure_package_files(package: str, module_path: str, root: str) -> None:
    """Create empty ``__init__.py`` along the package chain so imports resolve."""
    package_dir = os.path.join(root, package)
    os.makedirs(package_dir, exist_ok=True)
    segments = module_path.split("/")[:-1]  # directories only

    init_paths = [os.path.join(package_dir, "__init__.py")]
    current = package_dir
    for segment in segments:
        current = os.path.join(current, segment)
        os.makedirs(current, exist_ok=True)
        init_paths.append(os.path.join(current, "__init__.py"))

    for init_path in init_paths:
        if not os.path.exists(init_path):
            with open(init_path, "w", encoding="utf-8") as f:
                f.write("")


def _invalidates_ops_cache() -> None:
    """Drop the ops.json cache so the next detail/list call rescans."""
    try:
        from app.services.operator_registry import OPS_JSON_PATH
    except Exception:  # pragma: no cover — registry import is heavy
        return
    for suffix in (".zh.json", ".en.json", ".json"):
        path = OPS_JSON_PATH.with_suffix(suffix)
        try:
            if path.exists():
                path.unlink()
        except OSError as exc:
            logger.warning(f"Could not remove operator cache {path}: {exc}")


def hot_reload_operator(module_name: str, class_name: str, target_file_path: str) -> None:
    """(Re)import the module so the decorated class registers, replacing any old one.

    ``Registry._do_register`` silently ignores a name that already exists, so a
    re-submitted operator would otherwise keep running the previous code.

    Uses spec_from_file_location + exec_module instead of importlib.reload to force
    a fresh load from the updated file (reload uses stale .pyc bytecode cache).
    """
    import importlib.util
    import sys

    from dataflow.utils.registry import OPERATOR_REGISTRY  # type: ignore[import]

    # Import parents so relative imports work for newly created packages.
    importlib.import_module(module_name.rpartition(".")[0])
    previous_objects = dict(OPERATOR_REGISTRY._obj_map)
    previous_module = sys.modules.get(module_name)
    try:
        # A module may contain several operators; reload all of them together.
        for name, cls in list(OPERATOR_REGISTRY._obj_map.items()):
            if getattr(cls, "__module__", None) == module_name:
                OPERATOR_REGISTRY._obj_map.pop(name)
        cache_file = importlib.util.cache_from_source(str(target_file_path))
        if os.path.exists(cache_file):
            os.remove(cache_file)
        spec = importlib.util.spec_from_file_location(module_name, str(target_file_path))
        if spec is None or spec.loader is None:
            raise OperatorRegistrationError(f"Could not load module spec from {target_file_path}")
        new_module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = new_module
        spec.loader.exec_module(new_module)
        registered = OPERATOR_REGISTRY._obj_map.get(class_name)
        if registered is None or registered is not getattr(new_module, class_name, None):
            raise OperatorRegistrationError(f"Operator {class_name} was not registered by {module_name}")
        with open(target_file_path, "rb") as source:
            new_module.__dataflow_source_digest__ = hashlib.sha256(source.read()).hexdigest()
    except Exception:
        OPERATOR_REGISTRY._obj_map.clear()
        OPERATOR_REGISTRY._obj_map.update(previous_objects)
        if previous_module is None:
            sys.modules.pop(module_name, None)
        else:
            sys.modules[module_name] = previous_module
        raise


def _write_operator_source(target: str, source: str) -> None:
    # A Ray worker must see either the old complete source or the new one.
    fd, temporary = tempfile.mkstemp(dir=os.path.dirname(target), prefix=".operator-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            output.write(source)
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)


def _persist_registration(module_name: str, name: str, target: str) -> None:
    """Atomically persist modules loaded at startup and before each Ray task."""
    manifest_path = os.path.join(EXTENSIONS_ROOT, MANIFEST_NAME)
    manifest = {}
    if os.path.exists(manifest_path):
        with open(manifest_path, encoding="utf-8") as source:
            manifest = json.load(source)
    manifest[module_name] = {"name": name, "path": os.path.relpath(target, EXTENSIONS_ROOT)}
    fd, temporary = tempfile.mkstemp(dir=EXTENSIONS_ROOT, prefix=".operators-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            json.dump(manifest, output, indent=2)
        os.replace(temporary, manifest_path)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)


def register_operator(
    name: str, code: str, extension_package: Optional[str] = None,
    module_path: Optional[str] = None, overwrite: bool = False,
) -> Dict[str, Any]:
    # FastAPI dispatches sync requests concurrently; serialize writes and imports.
    with REGISTRATION_LOCK:
        return _register_operator(name, code, extension_package, module_path, overwrite)


def _register_operator(
    name: str,
    code: str,
    extension_package: Optional[str] = None,
    module_path: Optional[str] = None,
    overwrite: bool = False,
) -> Dict[str, Any]:
    """Validate and persist an operator, then hot-reload it into the registry."""
    name = (name or "").strip()
    if not name or not _SAFE_MODULE_SEGMENT.match(name):
        raise OperatorRegistrationError(f"name 必须是合法 Python 类名：{name!r}")

    package, module_rel = _validate_target(extension_package or DEFAULT_PACKAGE, module_path or "")
    target = _safe_join(EXTENSIONS_ROOT, package, module_rel)

    if os.path.exists(target) and not overwrite:
        raise OperatorRegistrationError(
            f"文件已存在，未覆盖：{os.path.relpath(target, EXTENSIONS_ROOT)}。"
            " 若要替换，请显式传 overwrite=true；新算子请换一个 module_path。"
        )

    validate_operator_source(code, name)

    from dataflow.utils.registry import OPERATOR_REGISTRY
    import sys
    module_name = f"{package}." + module_rel.replace("/", ".")
    existing = OPERATOR_REGISTRY.get_obj_map().get(name)
    if existing is not None and getattr(existing, "__module__", None) != module_name:
        raise OperatorRegistrationError(f"算子名 {name!r} 已由其他模块注册，请使用新的类名。")
    previous_objects = dict(OPERATOR_REGISTRY.get_obj_map())
    previous_module = sys.modules.get(module_name)

    # Keep the previous file so a failed import can be rolled back instead of
    # leaving an orphan that makes the next non-overwrite call fail.
    previous_source: Optional[str] = None
    if os.path.exists(target):
        with open(target, "r", encoding="utf-8") as f:
            previous_source = f.read()

    _ensure_package_files(package, module_rel, EXTENSIONS_ROOT)
    _write_operator_source(target, code.rstrip() + "\n")

    module_name = f"{package}." + module_rel.replace("/", ".")

    # Make the extension root importable (same path the extension loader uses).
    from app.core.extension_loader import _ensure_path
    _ensure_path()

    try:
        hot_reload_operator(module_name, name, target)
        _persist_registration(module_name, name, target)
    except Exception:
        OPERATOR_REGISTRY._obj_map.clear()
        OPERATOR_REGISTRY._obj_map.update(previous_objects)
        if previous_module is None:
            sys.modules.pop(module_name, None)
        else:
            sys.modules[module_name] = previous_module
        # Roll back the file so a failed import does not leave an orphan.
        try:
            if previous_source is None:
                os.remove(target)
            else:
                _write_operator_source(target, previous_source)
        except OSError as exc:
            logger.error(f"Could not roll back {target} after failed import: {exc}")
        raise

    from app.core.container import container
    if container.operator_registry is not None:
        container.operator_registry.refresh()

    _invalidates_ops_cache()

    detail = None
    try:
        detail = container.operator_registry.get_op_details(name) if container.operator_registry else None
    except Exception as exc:
        logger.warning(f"Registered '{name}' but could not read its details: {exc}")

    return {
        "status": "registered",
        "name": name,
        "file_path": target,
        "module_name": module_name,
        "operator_detail": detail,
    }
