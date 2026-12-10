"""Initialize the DataFlow files the backend reads at runtime."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from app.core.config import settings
from loguru import logger


_REQUIRED_CORE_DIRS = ("api_pipelines", "example_data")


def dataflow_core_ready(core_dir: Path) -> bool:
    """Return whether a core directory has the minimum usable DataFlow layout."""
    return all((core_dir / name).is_dir() for name in _REQUIRED_CORE_DIRS)


def setup_dataflow_core() -> None:
    """Create a usable core directory with the same interpreter as the backend.

    open-dataflow 1.0.10 registers ``dataflow`` as ``dataflow.cli:app`` and
    deliberately has no ``dataflow.__main__``.  ``python -m dataflow init`` is
    consequently invalid.  Avoiding ``os.system`` and process-wide ``chdir``
    also prevents a failed initialization from being mistaken for success.
    """
    core_dir = Path(settings.DATAFLOW_CORE_DIR)
    core_dir.mkdir(parents=True, exist_ok=True)

    if dataflow_core_ready(core_dir):
        logger.info(f"DataFlow core directory is ready at {core_dir}")
        sync_new_api_pipelines(core_dir)
        return

    if any(core_dir.iterdir()):
        raise RuntimeError(
            f"DataFlow core directory is incomplete at {core_dir}; refusing to merge into it. "
            f"Restore {', '.join(_REQUIRED_CORE_DIRS)} or move the incomplete directory aside."
        )

    logger.info(f"Initializing DataFlow core directory at {core_dir}")
    try:
        subprocess.run(
            [sys.executable, "-m", "dataflow.cli", "init"],
            cwd=core_dir,
            check=True,
        )
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(
            f"DataFlow core initialization failed in {core_dir}. "
            "Fix the active Python environment and retry."
        ) from exc

    if not dataflow_core_ready(core_dir):
        raise RuntimeError(
            f"DataFlow initialization completed but {core_dir} is incomplete; "
            f"expected: {', '.join(_REQUIRED_CORE_DIRS)}"
        )

    logger.info(f"DataFlow core directory initialized at {core_dir}")


def sync_new_api_pipelines(core_dir: Path) -> list[str]:
    """Copy API pipeline scripts that the installed DataFlow added since init.

    ``dataflow init`` runs once; upgrading DataFlow (e.g. to a fork with new
    multimodal pipelines) would otherwise never surface the new templates.
    Existing files are never overwritten, so local edits survive.
    """
    import shutil

    try:
        import dataflow
        source = Path(dataflow.__file__).resolve().parent / "statics" / "pipelines" / "api_pipelines"
    except Exception as exc:  # DataFlow missing: nothing to sync
        logger.warning(f"Skipping API pipeline sync: {exc}")
        return []
    target = core_dir / "api_pipelines"
    if not source.is_dir() or not target.is_dir():
        return []
    added = []
    for script in sorted(source.glob("*.py")):
        destination = target / script.name
        if destination.exists() or script.name.startswith("_"):
            continue
        shutil.copy2(script, destination)
        added.append(script.name)
    if added:
        logger.info(f"Added {len(added)} new API pipeline scripts to {target}: {', '.join(added)}")
    return added
