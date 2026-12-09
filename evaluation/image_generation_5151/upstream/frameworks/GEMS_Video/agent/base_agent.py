import abc
import base64
import os
import time
from pathlib import Path
from urllib.parse import urlsplit

import requests
from openai import OpenAI

from agent.skill_manager import SkillManager

ROOT = Path(__file__).resolve().parent.parent


def load_env():
    """Minimal .env loader (KEY=VALUE lines) that does not override the shell."""
    env_path = ROOT / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip())


class SeedanceVideoClient:
    """Async text-to-video client for the relay's /v1/video/generations endpoint.

    Mirrors showvi's gen_baseline.py: submit a task, poll until SUCCESS, then
    download the mp4. Transient HTTP errors (429/5xx) are retried with backoff.
    """

    def __init__(self, api_base, api_key, model,
                 duration=5, resolution="480p", ratio="16:9",
                 generate_audio=False, watermark=False,
                 poll_interval=15, timeout=1800):
        self.base = api_base.rstrip("/")
        self.model = model
        self.metadata = {
            "duration": int(duration),
            "resolution": resolution,
            "ratio": ratio,
            "generate_audio": bool(generate_audio),
            "watermark": bool(watermark),
        }
        self.poll_interval = poll_interval
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"Authorization": f"Bearer {api_key}"})

    def _request(self, method, path, **kw):
        # 中转偶发 503（CPU 过载）等瞬态错误：指数退避重试
        last_err = None
        for attempt in range(5):
            resp = self.session.request(method, f"{self.base}{path}", timeout=120, **kw)
            if resp.status_code < 400:
                return resp.json()
            last_err = RuntimeError(f"HTTP {resp.status_code}: {resp.text[:200]}")
            if resp.status_code not in (429, 500, 502, 503, 504):
                raise last_err
            time.sleep(10 * (attempt + 1))
        raise last_err

    def generate(self, prompt: str) -> bytes:
        """Submit one generation task and return the finished video bytes."""
        submitted = self._request("POST", "/v1/video/generations", json={
            "model": self.model,
            "prompt": prompt,
            "metadata": dict(self.metadata),
        })
        task_id = submitted.get("task_id") or submitted.get("id")
        if not task_id:
            raise RuntimeError(f"no task_id in submit response: {submitted}")

        deadline = time.time() + self.timeout
        while time.time() < deadline:
            time.sleep(self.poll_interval)
            data = self._request("GET", f"/v1/video/generations/{task_id}").get("data") or {}
            status = str(data.get("status", "")).upper()
            if status in ("SUCCESS", "SUCCEEDED"):
                url = data.get("result_url") or data.get("video_url")
                if not url:
                    raise RuntimeError(f"SUCCESS without video url: {data}")
                getter = self.session.get if urlsplit(url)[:2] == urlsplit(self.base)[:2] else requests.get
                with getter(url, stream=True, timeout=600) as r:
                    r.raise_for_status()
                    chunks = []
                    for chunk in r.iter_content(1 << 20):
                        chunks.append(chunk)
                return b"".join(chunks)
            if status in ("FAILED", "ERROR"):
                raise RuntimeError(f"task failed: {data.get('fail_reason') or status}")
        raise TimeoutError(f"task {task_id} did not finish in {self.timeout}s")


class BaseAgent(metaclass=abc.ABCMeta):
    def __init__(self, video_api_base=None, video_api_key=None, video_model=None,
                 video_duration=None, video_resolution=None, video_ratio=None,
                 mllm_url=None, mllm_model=None, mllm_api_key=None):
        load_env()
        self.video_client = SeedanceVideoClient(
            api_base=video_api_base or os.getenv("GEMS_VIDEO_API_BASE", ""),
            api_key=video_api_key or os.getenv("GEMS_VIDEO_API_KEY", ""),
            model=video_model or os.getenv("GEMS_VIDEO_MODEL", "doubao-seedance-2-5-260628"),
            duration=video_duration or os.getenv("GEMS_VIDEO_DURATION", 5),
            resolution=video_resolution or os.getenv("GEMS_VIDEO_RESOLUTION", "480p"),
            ratio=video_ratio or os.getenv("GEMS_VIDEO_RATIO", "16:9"),
            generate_audio=os.getenv("GEMS_VIDEO_GENERATE_AUDIO", "false").lower() == "true",
            watermark=os.getenv("GEMS_VIDEO_WATERMARK", "false").lower() == "true",
        )

        mllm_url = mllm_url or os.getenv("GEMS_MLLM_BASE_URL", "")
        self.mllm_model = mllm_model or os.getenv("GEMS_MLLM_MODEL", "gpt-6-sol")
        self.mllm_api_key = mllm_api_key or os.getenv("GEMS_MLLM_API_KEY", "none")
        if not mllm_url:
            raise ValueError("mllm_url is required (OpenAI-compatible /v1 endpoint)")
        self.client = OpenAI(api_key=self.mllm_api_key, base_url=mllm_url)
        self.skill_manager = SkillManager()

    def generate(self, prompt: str) -> bytes:
        """Generate one video for the prompt (single chance, no retries here)."""
        return self.video_client.generate(prompt)

    def think(self, prompt: str, images: list = None) -> str:
        if images is None:
            images = []

        segments = prompt.split("<image>")
        content = []

        for i in range(len(segments)):
            if segments[i]:
                content.append({"type": "text", "text": segments[i]})

            if i < len(images):
                base64_image = base64.b64encode(images[i]).decode('utf-8')
                content.append({
                    "type": "image_url",
                    "image_url": {
                        "url": f"data:image/png;base64,{base64_image}"
                    }
                })

        try:
            response = self.client.chat.completions.create(
                model=self.mllm_model,
                messages=[{"role": "user", "content": content}],
                max_tokens=16384,
            )
            return response.choices[0].message.content
        except Exception as e:
            raise Exception(f"MLLM : {e}")

    def run(self, item: dict) -> dict:
        pass
