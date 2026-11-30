"""Shared DataFlow extension loader.

Injects ``backend/dataflow_extensions`` onto ``sys.path`` (idempotent) then
imports each module listed in ``settings._DATAFLOW_EXTENSIONS``.  Both the
main-process ``AppContainer.init()`` and the Ray worker's
``dataflow_pipeline_execute`` call this, so the plumbing lives in one place.
"""
from __future__ import annotations

import importlib
import os
import sys

from app.core.logger_setup import get_logger

logger = get_logger(__name__)

# Absolute path to ``backend/dataflow_extensions``.
_EXTENSIONS_ROOT = os.path.join(
    os.path.dirname(  # app/
        os.path.dirname(  # app/core/
            os.path.abspath(__file__)
        )
    ),
    os.pardir,           # backend/
    "dataflow_extensions",
)
_EXTENSIONS_ROOT = os.path.normpath(_EXTENSIONS_ROOT)


def _ensure_path() -> None:
    if _EXTENSIONS_ROOT not in sys.path:
        sys.path.insert(0, _EXTENSIONS_ROOT)


def load_dataflow_extensions() -> None:
    """Import every module in ``settings._DATAFLOW_EXTENSIONS``.

    Safe to call multiple times; the path injection is idempotent and Python's
    module cache prevents double-loading.
    """
    from app.core.config import settings  # local import avoids circular deps

    _ensure_path()

    for ext in settings._DATAFLOW_EXTENSIONS:
        try:
            importlib.import_module(ext)
            logger.info(f"Loaded DataFlow extension: {ext}")
        except ImportError as e:
            logger.warning(f"Failed to load DataFlow extension '{ext}': {e}")
        except Exception as e:
            logger.error(f"Error loading DataFlow extension '{ext}': {e}")

    # API-created modules are not listed in the static extension configuration.
    # Check source hashes on each task so reused Ray workers also see updates.
    from app.services import operator_registration as registration
    import hashlib
    import json

    with registration.REGISTRATION_LOCK:
        manifest_path = os.path.join(_EXTENSIONS_ROOT, registration.MANIFEST_NAME)
        if not os.path.exists(manifest_path):
            return
        with open(manifest_path, encoding="utf-8") as source:
            manifest = json.load(source)
        for module_name, entry in manifest.items():
            package, _, module_path = module_name.partition(".")
            package, module_path = registration._validate_target(package, module_path.replace(".", "/"))
            target = registration._safe_join(_EXTENSIONS_ROOT, package, module_path)
            with open(target, "rb") as source:
                digest = hashlib.sha256(source.read()).hexdigest()
            module = sys.modules.get(module_name)
            if getattr(module, "__dataflow_source_digest__", None) != digest:
                registration.hot_reload_operator(module_name, entry["name"], target)
