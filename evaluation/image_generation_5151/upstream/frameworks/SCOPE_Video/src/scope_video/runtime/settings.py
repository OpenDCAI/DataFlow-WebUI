from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path


_REPO_ROOT = Path(__file__).resolve().parents[3]


@dataclass(slots=True)
class ProxySettings:
    proxy_on: bool = False
    http_proxy: str = os.getenv("HTTP_PROXY", "http://127.0.0.1:7890")
    https_proxy: str = os.getenv("HTTPS_PROXY", "http://127.0.0.1:7890")


@dataclass(slots=True)
class ControllerSettings:
    owner: str = os.getenv("SCOPE_CONTROLLER", "outer_agent")
    agent_family: str = os.getenv("SCOPE_CONTROLLER_AGENT", "codex")


@dataclass(slots=True)
class VideoGenSettings:
    """Seedance text-to-video backend (relay /v1/video/generations).

    Defaults match the scored seedance baseline (854x480 / 5 s / 16:9 /
    no audio / no watermark) so runs stay comparable.
    """

    provider: str = os.getenv("SCOPE_VIDEO_PROVIDER", "seedance")
    api_key: str = field(default_factory=lambda: os.getenv("SCOPE_VIDEO_API_KEY", ""))
    base_url: str = os.getenv("SCOPE_VIDEO_BASE_URL", "")
    model: str = os.getenv("SCOPE_VIDEO_MODEL", "doubao-seedance-2-5-260628")
    duration: int = int(os.getenv("SCOPE_VIDEO_DURATION", "5"))
    resolution: str = os.getenv("SCOPE_VIDEO_RESOLUTION", "480p")
    ratio: str = os.getenv("SCOPE_VIDEO_RATIO", "16:9")
    generate_audio: bool = os.getenv("SCOPE_VIDEO_GENERATE_AUDIO", "false").lower() == "true"
    watermark: bool = os.getenv("SCOPE_VIDEO_WATERMARK", "false").lower() == "true"
    poll_interval: int = int(os.getenv("SCOPE_VIDEO_POLL_INTERVAL", "15"))
    request_timeout: int = int(os.getenv("SCOPE_VIDEO_TIMEOUT", "1800"))

    @property
    def configured(self) -> bool:
        return bool(self.api_key and self.base_url and self.model)

    def describe(self) -> dict:
        return {
            "provider": self.provider,
            "base_url": self.base_url,
            "model": self.model,
            "duration": self.duration,
            "resolution": self.resolution,
            "ratio": self.ratio,
            "generate_audio": self.generate_audio,
            "watermark": self.watermark,
            "configured": self.configured,
        }


@dataclass(slots=True)
class RuntimeSettings:
    controller: ControllerSettings = field(default_factory=ControllerSettings)
    video_gen: VideoGenSettings = field(default_factory=VideoGenSettings)
    proxy: ProxySettings = field(default_factory=ProxySettings)

    def setup_proxy(self) -> None:
        if self.proxy.proxy_on:
            os.environ["http_proxy"] = self.proxy.http_proxy
            os.environ["https_proxy"] = self.proxy.https_proxy
            os.environ["HTTP_PROXY"] = self.proxy.http_proxy
            os.environ["HTTPS_PROXY"] = self.proxy.https_proxy

    def describe(self) -> dict:
        return {
            "controller": {
                "owner": self.controller.owner,
                "agent_family": self.controller.agent_family,
            },
            "video_gen": self.video_gen.describe(),
            "proxy_on": self.proxy.proxy_on,
        }


@lru_cache(maxsize=1)
def get_runtime_settings() -> RuntimeSettings:
    settings = RuntimeSettings()
    settings.setup_proxy()
    return settings
