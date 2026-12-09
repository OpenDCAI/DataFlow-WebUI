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
class ImageGenSettings:
    """OpenAI-compatible image backend (relay /v1/images/generations).

    Same env names as upstream SCOPE, so a SCOPE .env works unchanged.
    """

    provider: str = os.getenv("SCOPE_IMAGE_PROVIDER", "openai")
    api_key: str = field(
        default_factory=lambda: (
            os.getenv("SCOPE_IMAGE_API_KEY")
            or os.getenv("OPENAI_API_KEY")
            or ""
        )
    )
    base_url: str = os.getenv("SCOPE_IMAGE_BASE_URL", "")
    gen_model: str = os.getenv("SCOPE_IMAGE_MODEL", "gpt-image-2.5")

    @property
    def size(self) -> str:
        return os.getenv("SCOPE_IMAGE_SIZE", "1024x1024").strip()

    @property
    def configured(self) -> bool:
        return bool(self.api_key and self.base_url and self.gen_model)


@dataclass(slots=True)
class RuntimeSettings:
    controller: ControllerSettings = field(default_factory=ControllerSettings)
    image_gen: ImageGenSettings = field(default_factory=ImageGenSettings)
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
            "image_gen": {
                "provider": self.image_gen.provider,
                "base_url": self.image_gen.base_url,
                "gen_model": self.image_gen.gen_model,
                "size": self.image_gen.size,
                "configured": self.image_gen.configured,
            },
            "proxy_on": self.proxy.proxy_on,
        }


@lru_cache(maxsize=1)
def get_runtime_settings() -> RuntimeSettings:
    settings = RuntimeSettings()
    settings.setup_proxy()
    return settings
