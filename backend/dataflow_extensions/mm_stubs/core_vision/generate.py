"""Stub vision operators (image captioning, text-to-image, video captioning, text-to-video).

These return deterministic placeholder values without calling any model.
Their purpose is to make the harness verifiably compatible with operators
that read and write file-path-valued columns.
"""
from __future__ import annotations

import os

from dataflow.core import OperatorABC  # type: ignore[import]
from dataflow.utils.registry import OPERATOR_REGISTRY  # type: ignore[import]
from dataflow.utils.storage import DataFlowStorage  # type: ignore[import]

_STUB_PNG = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    b"\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)

# Minimal valid RIFF/WAVE header (44 bytes, mono, 16-bit, 16000 Hz, 0 samples).
_STUB_WAV = (
    b"RIFF$\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00"
    b"\x01\x00\x80>\x00\x00\x00}\x00\x00\x02\x00\x10\x00"
    b"data\x00\x00\x00\x00"
)

# Stub MP4: smallest valid ftyp + mdat box (not playable, just non-empty bytes).
_STUB_MP4 = (
    b"\x00\x00\x00\x14ftypisom\x00\x00\x00\x00isomavc1"
    b"\x00\x00\x00\x08mdat"
)


@OPERATOR_REGISTRY.register()
class ImageCaptionStub(OperatorABC):
    """Reads image paths and writes placeholder caption text.

    Compatible with VQA / image-to-text operators that follow the
    ``run(storage, input_image_key, output_key)`` convention.
    """

    def __init__(self, system_prompt: str = "stub"):
        self.system_prompt = system_prompt

    @staticmethod
    def get_desc(lang: str = "zh") -> str:
        if lang == "zh":
            return (
                "[Stub] 读取图像路径字段，写入占位标题文本。仅用于多模态管线兼容性验证，不调用真实模型。\n"
                "输入参数：\n"
                "- input_image_key：输入图像路径字段名（默认 image_path）\n"
                "- output_key：输出标题字段名（默认 caption）\n"
                "输出：为每行写入 '[stub caption for <文件名>]' 和 caption_model 字段"
            )
        if lang == "en":
            return (
                "[Stub] Reads image path fields and writes placeholder caption text. "
                "For multimodal pipeline compatibility testing only — no real model is called.\n"
                "Parameters:\n"
                "- input_image_key: input image-path column (default image_path)\n"
                "- output_key: output caption column (default caption)"
            )
        return "[Stub] ImageCaptionStub writes placeholder captions for image-path columns."

    def run(
        self,
        storage: DataFlowStorage,
        input_image_key: str = "image_path",
        output_key: str = "caption",
    ) -> str:
        self.input_image_key, self.output_key = input_image_key, output_key
        df = storage.read("dataframe")
        captions = []
        for _, row in df.iterrows():
            val = row.get(input_image_key, "")
            filename = os.path.basename(str(val)) if val else "(none)"
            captions.append(f"[stub caption for {filename}]")
        df[output_key] = captions
        df["caption_model"] = "ImageCaptionStub/0.1"
        storage.write(df)
        return output_key


@OPERATOR_REGISTRY.register()
class ImageGenStub(OperatorABC):
    """Reads a text prompt field and writes placeholder 1×1 PNG paths.

    Compatible with text-to-image operators that follow the
    ``run(storage, input_key, output_key)`` convention.
    The generated PNG files are written to the storage cache directory.
    """

    def __init__(self, system_prompt: str = "stub"):
        self.system_prompt = system_prompt

    @staticmethod
    def get_desc(lang: str = "zh") -> str:
        if lang == "zh":
            return (
                "[Stub] 读取文本提示字段，写入 1×1 占位 PNG 文件的绝对路径。"
                "仅用于多模态管线兼容性验证，不调用真实生图模型。\n"
                "输入参数：\n"
                "- input_key：输入提示字段名（默认 prompt）\n"
                "- output_key：输出图像路径字段名（默认 generated_image_path）"
            )
        if lang == "en":
            return (
                "[Stub] Reads text prompt fields and writes absolute paths to 1×1 placeholder PNG files. "
                "For multimodal pipeline compatibility testing only — no real image generation is done.\n"
                "Parameters:\n"
                "- input_key: input prompt column (default prompt)\n"
                "- output_key: output image-path column (default generated_image_path)"
            )
        return "[Stub] ImageGenStub writes 1×1 PNG placeholder files for prompt columns."

    def run(
        self,
        storage: DataFlowStorage,
        input_key: str = "prompt",
        output_key: str = "generated_image_path",
    ) -> str:
        self.input_key, self.output_key = input_key, output_key
        df = storage.read("dataframe")
        media_dir = os.path.join(storage.cache_path, "media")
        os.makedirs(media_dir, exist_ok=True)
        paths = []
        for i, _ in df.iterrows():
            png_path = os.path.abspath(os.path.join(media_dir, f"gen_{i}.png"))
            with open(png_path, "wb") as f:
                f.write(_STUB_PNG)
            paths.append(png_path)
        df[output_key] = paths
        storage.write(df)
        return output_key


@OPERATOR_REGISTRY.register()
class VideoCaptionStub(OperatorABC):
    """Reads video file-path fields and writes placeholder description text.

    Compatible with video-to-text operators that follow the
    ``run(storage, input_video_key, output_key)`` convention.
    """

    def __init__(self, system_prompt: str = "stub"):
        self.system_prompt = system_prompt

    @staticmethod
    def get_desc(lang: str = "zh") -> str:
        if lang == "zh":
            return (
                "[Stub] 读取视频路径字段，写入占位描述文本。仅用于多模态管线兼容性验证，不调用真实模型。\n"
                "输入参数：\n"
                "- input_video_key：输入视频路径字段名（默认 video_path）\n"
                "- output_key：输出描述字段名（默认 video_caption）"
            )
        if lang == "en":
            return (
                "[Stub] Reads video file-path fields and writes placeholder description text. "
                "For multimodal pipeline compatibility testing only — no real model is called.\n"
                "Parameters:\n"
                "- input_video_key: input video-path column (default video_path)\n"
                "- output_key: output description column (default video_caption)"
            )
        return "[Stub] VideoCaptionStub writes placeholder descriptions for video-path columns."

    def run(
        self,
        storage: DataFlowStorage,
        input_video_key: str = "video_path",
        output_key: str = "video_caption",
    ) -> str:
        self.input_video_key, self.output_key = input_video_key, output_key
        df = storage.read("dataframe")
        captions = []
        for _, row in df.iterrows():
            val = row.get(input_video_key, "")
            filename = os.path.basename(str(val)) if val else "(none)"
            captions.append(f"[stub video caption for {filename}]")
        df[output_key] = captions
        df["video_caption_model"] = "VideoCaptionStub/0.1"
        storage.write(df)
        return output_key


@OPERATOR_REGISTRY.register()
class VideoGenStub(OperatorABC):
    """Reads a text prompt field and writes placeholder stub video file paths.

    Compatible with text-to-video operators that follow the
    ``run(storage, input_key, output_key)`` convention.
    The generated stub MP4 files are written to the storage cache directory.
    """

    def __init__(self, system_prompt: str = "stub"):
        self.system_prompt = system_prompt

    @staticmethod
    def get_desc(lang: str = "zh") -> str:
        if lang == "zh":
            return (
                "[Stub] 读取文本提示字段，写入占位视频文件的绝对路径。"
                "仅用于多模态管线兼容性验证，不调用真实生视频模型。\n"
                "输入参数：\n"
                "- input_key：输入提示字段名（默认 prompt）\n"
                "- output_key：输出视频路径字段名（默认 generated_video_path）"
            )
        if lang == "en":
            return (
                "[Stub] Reads text prompt fields and writes absolute paths to placeholder stub MP4 files. "
                "For multimodal pipeline compatibility testing only — no real video generation is done.\n"
                "Parameters:\n"
                "- input_key: input prompt column (default prompt)\n"
                "- output_key: output video-path column (default generated_video_path)"
            )
        return "[Stub] VideoGenStub writes stub MP4 placeholder files for prompt columns."

    def run(
        self,
        storage: DataFlowStorage,
        input_key: str = "prompt",
        output_key: str = "generated_video_path",
    ) -> str:
        self.input_key, self.output_key = input_key, output_key
        df = storage.read("dataframe")
        media_dir = os.path.join(storage.cache_path, "media")
        os.makedirs(media_dir, exist_ok=True)
        paths = []
        for i, _ in df.iterrows():
            mp4_path = os.path.abspath(os.path.join(media_dir, f"gen_{i}.mp4"))
            with open(mp4_path, "wb") as f:
                f.write(_STUB_MP4)
            paths.append(mp4_path)
        df[output_key] = paths
        storage.write(df)
        return output_key
