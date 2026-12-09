"""Seedance text-to-video backend.

Talks to the relay's async /v1/video/generations endpoint: submit a task,
poll until SUCCESS, then download the mp4 bytes. Transient HTTP errors
(429/5xx, timeouts) are retried via runtime.http_retry.
"""
from __future__ import annotations

import time
from urllib.parse import urlsplit

import requests

from scope_video.runtime.http_retry import request_with_retry
from scope_video.runtime.settings import VideoGenSettings


class VideoGenerationError(RuntimeError):
    """Raised when submit, polling, or download fails."""


def generate_video_bytes(*, prompt: str, settings: VideoGenSettings) -> bytes:
    session = requests.Session()
    session.headers.update({"Authorization": f"Bearer {settings.api_key}"})
    base = settings.base_url.rstrip("/")

    def submit():
        return session.post(
            f"{base}/v1/video/generations",
            json={
                "model": settings.model,
                "prompt": prompt,
                "metadata": {
                    "duration": settings.duration,
                    "resolution": settings.resolution,
                    "ratio": settings.ratio,
                    "generate_audio": settings.generate_audio,
                    "watermark": settings.watermark,
                },
            },
            timeout=120,
        )

    response = request_with_retry(submit)
    if not response.ok:
        raise VideoGenerationError(
            f"video submit failed: HTTP {response.status_code}: {response.text[:200]}"
        )
    payload = response.json()
    task_id = payload.get("task_id") or payload.get("id")
    if not task_id:
        raise VideoGenerationError(f"video submit returned no task id: {payload}")

    deadline = time.time() + settings.request_timeout
    while time.time() < deadline:
        time.sleep(settings.poll_interval)

        def poll():
            return session.get(f"{base}/v1/video/generations/{task_id}", timeout=120)

        response = request_with_retry(poll)
        if not response.ok:
            raise VideoGenerationError(
                f"video poll failed: HTTP {response.status_code}: {response.text[:200]}"
            )
        data = response.json().get("data") or {}
        status = str(data.get("status", "")).upper()
        if status in ("SUCCESS", "SUCCEEDED"):
            url = data.get("result_url") or data.get("video_url")
            if not url:
                raise VideoGenerationError(f"video task succeeded without a video url: {data}")
            getter = session.get if urlsplit(url)[:2] == urlsplit(base)[:2] else requests.get
            download = request_with_retry(lambda: getter(url, timeout=600))
            if not download.ok:
                raise VideoGenerationError(
                    f"video download failed: HTTP {download.status_code}"
                )
            if not download.content:
                raise VideoGenerationError("video download returned empty body")
            return download.content
        if status in ("FAILED", "ERROR"):
            raise VideoGenerationError(
                f"video task failed: {data.get('fail_reason') or status}"
            )
    raise VideoGenerationError(
        f"video task {task_id} did not finish within {settings.request_timeout}s"
    )
