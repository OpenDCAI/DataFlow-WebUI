"""Relative path params are anchored to the node cache dir / dataset dir."""
import inspect
import os

from app.services import media_assets
from app.services.path_params import anchor_operator_params, anchor_path_param, path_param_kind

NODE = "/cache/t1_output/nodes/gen"
DATA = "/data/ds"


class ImageGen:
    def __init__(self, llm_serving, save_dir: str = "./dataflow_output/skill_route_image", image_root: str = "."):
        pass

    def run(self, storage, input_key="prompt", output_key="image_path", progress_dir=None):
        pass


class Segmenter:
    def __init__(self, output_dir, model_cache_dir="./dataflow_cache"):
        pass


def test_kinds():
    assert path_param_kind("save_dir") == "output"
    assert path_param_kind("output_window_dir") == "output"
    assert path_param_kind("output_window_dir") == "output"
    assert path_param_kind("image_root") == "input"
    assert path_param_kind("input_frames_dir") == "input"
    # file paths shared with servings (index files, summaries) are not rewritten
    assert path_param_kind("output_index_path") is None
    assert path_param_kind("input_index_path") is None
    # column-name params and shared model caches are not paths to rewrite
    for name in ("output_key", "input_image_key", "model_cache_dir", "tokenizer_cache_dir"):
        assert path_param_kind(name) is None


def test_output_relative_goes_under_node_dir_and_cannot_escape():
    assert anchor_path_param("save_dir", "./out/img", NODE, DATA) == f"{NODE}/out/img"
    assert anchor_path_param("save_dir", "../../etc", NODE, DATA) == NODE + "/etc"
    assert anchor_path_param("save_dir", "/abs/dir", NODE, DATA) == "/abs/dir"
    assert anchor_path_param("save_dir", "s3://bucket/x", NODE, DATA) == "s3://bucket/x"
    assert anchor_path_param("save_dir", None, NODE, DATA) is None


def test_input_root_relative_to_dataset():
    assert anchor_path_param("image_root", ".", NODE, DATA) == DATA
    assert anchor_path_param("image_root", "imgs", NODE, DATA) == f"{DATA}/imgs"


def test_operator_defaults_are_anchored_even_when_not_configured():
    init = anchor_operator_params(ImageGen.__init__, {"llm_serving": object()}, NODE, DATA)
    assert init["save_dir"] == f"{NODE}/dataflow_output/skill_route_image"
    assert init["image_root"] == DATA
    run = anchor_operator_params(ImageGen.run, {"output_key": "image_path"}, NODE, DATA)
    assert "progress_dir" not in run  # None default means "feature off": untouched
    assert run["output_key"] == "image_path"


def test_required_output_dir_gets_node_dir():
    init = anchor_operator_params(Segmenter.__init__, {}, NODE, DATA)
    assert init == {"output_dir": os.path.join(NODE, "output_dir")}
    init = anchor_operator_params(Segmenter.__init__, {"output_dir": ""}, NODE, DATA)
    assert init["output_dir"] == os.path.join(NODE, "output_dir")


def test_param_modality_from_default_column_name():
    assert media_assets.infer_param_modality("input_key", "audio_path") == media_assets.AUDIO
    assert media_assets.infer_param_modality("input_key", "image_path") == media_assets.IMAGE
    assert media_assets.infer_param_modality("input_key", "prompt") == media_assets.TEXT
    assert media_assets.infer_param_modality("output_key", "image_path") == media_assets.TEXT
    assert media_assets.infer_param_modality("input_image_key", None) == media_assets.IMAGE


def test_async_operator_run_is_awaited():
    import asyncio
    from app.services.operator_call import call_operator_run

    class AsyncOp:
        ran = False

        async def run(self, storage=None, output_key="x"):
            await asyncio.sleep(0)
            AsyncOp.ran = True
            return output_key

    class SyncOp:
        def run(self, storage=None):
            return "sync"

    assert call_operator_run(AsyncOp(), output_key="y") == "y" and AsyncOp.ran
    assert call_operator_run(SyncOp()) == "sync"

    async def inside_loop():
        return call_operator_run(AsyncOp(), output_key="z")
    assert asyncio.run(inside_loop()) == "z"
