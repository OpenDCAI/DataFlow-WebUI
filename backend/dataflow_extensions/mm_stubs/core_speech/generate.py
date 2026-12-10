"""Stub speech operators (speech-to-text and text-to-speech)."""
from __future__ import annotations

import os

from dataflow.core import OperatorABC  # type: ignore[import]
from dataflow.utils.registry import OPERATOR_REGISTRY  # type: ignore[import]
from dataflow.utils.storage import DataFlowStorage  # type: ignore[import]

# Minimal valid RIFF/WAVE header (44 bytes, mono, 16-bit, 16000 Hz, 0 samples).
_STUB_WAV = (
    b"RIFF$\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00"
    b"\x01\x00\x80>\x00\x00\x00}\x00\x00\x02\x00\x10\x00"
    b"data\x00\x00\x00\x00"
)


@OPERATOR_REGISTRY.register()
class AudioTranscribeStub(OperatorABC):
    """Reads audio file-path fields and writes placeholder transcripts.

    Compatible with ASR operators that follow the
    ``run(storage, input_audio_key, output_key)`` convention.
    """

    def __init__(self, system_prompt: str = "stub"):
        self.system_prompt = system_prompt

    @staticmethod
    def get_desc(lang: str = "zh") -> str:
        if lang == "zh":
            return (
                "[Stub] 读取音频路径字段，写入占位转录文本。仅用于多模态管线兼容性验证，不调用真实 ASR 模型。\n"
                "输入参数：\n"
                "- input_audio_key：输入音频路径字段名（默认 audio_path）\n"
                "- output_key：输出转录字段名（默认 transcript）"
            )
        if lang == "en":
            return (
                "[Stub] Reads audio file-path fields and writes placeholder transcripts. "
                "For multimodal pipeline compatibility testing only — no real ASR model is called.\n"
                "Parameters:\n"
                "- input_audio_key: input audio-path column (default audio_path)\n"
                "- output_key: output transcript column (default transcript)"
            )
        return "[Stub] AudioTranscribeStub writes placeholder transcripts for audio-path columns."

    def run(
        self,
        storage: DataFlowStorage,
        input_audio_key: str = "audio_path",
        output_key: str = "transcript",
    ) -> str:
        self.input_audio_key, self.output_key = input_audio_key, output_key
        df = storage.read("dataframe")
        transcripts = []
        for _, row in df.iterrows():
            val = row.get(input_audio_key, "")
            filename = os.path.basename(str(val)) if val else "(none)"
            transcripts.append(f"[stub transcript of {filename}]")
        df[output_key] = transcripts
        storage.write(df)
        return output_key


@OPERATOR_REGISTRY.register()
class TextToSpeechStub(OperatorABC):
    """Reads a text field and writes placeholder audio file paths.

    Compatible with TTS operators that follow the
    ``run(storage, input_key, output_key)`` convention.
    The generated stub WAV files are written to the storage cache directory.
    """

    def __init__(self, system_prompt: str = "stub"):
        self.system_prompt = system_prompt

    @staticmethod
    def get_desc(lang: str = "zh") -> str:
        if lang == "zh":
            return (
                "[Stub] 读取文本字段，写入占位音频文件的绝对路径。"
                "仅用于多模态管线兼容性验证，不调用真实 TTS 模型。\n"
                "输入参数：\n"
                "- input_key：输入文本字段名（默认 text）\n"
                "- output_key：输出音频路径字段名（默认 audio_path）"
            )
        if lang == "en":
            return (
                "[Stub] Reads text fields and writes absolute paths to placeholder WAV files. "
                "For multimodal pipeline compatibility testing only — no real TTS model is called.\n"
                "Parameters:\n"
                "- input_key: input text column (default text)\n"
                "- output_key: output audio-path column (default audio_path)"
            )
        return "[Stub] TextToSpeechStub writes placeholder WAV files for text columns."

    def run(
        self,
        storage: DataFlowStorage,
        input_key: str = "text",
        output_key: str = "audio_path",
    ) -> str:
        self.input_key, self.output_key = input_key, output_key
        df = storage.read("dataframe")
        media_dir = os.path.join(storage.cache_path, "media")
        os.makedirs(media_dir, exist_ok=True)
        paths = []
        for i, _ in df.iterrows():
            wav_path = os.path.abspath(os.path.join(media_dir, f"tts_{i}.wav"))
            with open(wav_path, "wb") as f:
                f.write(_STUB_WAV)
            paths.append(wav_path)
        df[output_key] = paths
        storage.write(df)
        return output_key
