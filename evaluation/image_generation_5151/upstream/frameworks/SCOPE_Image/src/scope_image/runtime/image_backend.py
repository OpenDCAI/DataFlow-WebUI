"""OpenAI-compatible image backend, trimmed from SCOPE for the single-shot fork.

Prompt-only text-to-image via the relay's /v1/images/generations endpoint
(upstream's edit mode, reference grids, and the jdcloud-gemini provider were
dropped — this fork always generates from the synthesized prompt alone).
"""
from __future__ import annotations

import base64
import json

import requests

from scope_image.runtime.http_retry import request_with_retry
from scope_image.runtime.settings import ImageGenSettings

OPENAI_IMAGE_GENERATIONS_ENDPOINT = "/images/generations"
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_JPEG_SIGNATURE = b"\xff\xd8\xff"
_WEBP_SIGNATURE = b"RIFF"
_GIF_SIGNATURE = b"GIF8"


def generate_image_bytes(*, prompt: str, settings: ImageGenSettings) -> bytes:
    if not settings.configured:
        raise RuntimeError("SCOPE image backend is not configured (api_key/base_url/gen_model)")

    payload: dict[str, object] = {"model": settings.gen_model, "prompt": prompt, "n": 1}
    if settings.size:
        payload["size"] = settings.size
    response = request_with_retry(
        lambda: requests.post(
            f"{settings.base_url.rstrip('/')}{OPENAI_IMAGE_GENERATIONS_ENDPOINT}",
            headers={
                "Authorization": f"Bearer {settings.api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=300,
        )
    )
    try:
        response.raise_for_status()
    except Exception as exc:
        raise RuntimeError(
            f"SCOPE image backend request failed with status {response.status_code}: {response.text[:500]}"
        ) from exc

    try:
        response_json = response.json()
    except json.JSONDecodeError as exc:
        raise RuntimeError("SCOPE image backend returned non-JSON response.") from exc

    decoded = _decode_openai_image_response(response_json)
    if decoded is None:
        raise RuntimeError(
            "SCOPE image backend returned no image data. "
            f"Response excerpt: {json.dumps(response_json, ensure_ascii=False)[:1000]}"
        )
    return decoded


def guess_image_extension(image_bytes: bytes) -> str:
    if image_bytes.startswith(_PNG_SIGNATURE):
        return ".png"
    if image_bytes.startswith(_JPEG_SIGNATURE):
        return ".jpg"
    if image_bytes.startswith(_WEBP_SIGNATURE) and image_bytes[8:12] == b"WEBP":
        return ".webp"
    if image_bytes.startswith(_GIF_SIGNATURE):
        return ".gif"
    return ".txt"


def _decode_openai_image_response(response_json: dict) -> bytes | None:
    items = response_json.get("data", [])
    if not isinstance(items, list):
        return None
    for item in items:
        if not isinstance(item, dict):
            continue
        b64_data = str(item.get("b64_json", "")).strip()
        if b64_data:
            try:
                return base64.b64decode(b64_data)
            except Exception as exc:
                raise RuntimeError("SCOPE image backend returned invalid base64 image payload.") from exc
        url = str(item.get("url", "")).strip()
        if url:
            download = requests.get(url, timeout=180)
            try:
                download.raise_for_status()
            except Exception as exc:
                raise RuntimeError(f"SCOPE image backend failed to download image from {url[:200]}") from exc
            return download.content
    return None
