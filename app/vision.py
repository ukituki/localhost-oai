import base64
import json
import re
from pathlib import Path

import httpx

from app.config import settings


def _count_prompt(target: str) -> str:
    return (
        f'Count how many "{target}" items are visible in this image.\n'
        "If the image is too dark, blurry, or unclear to count reliably, return count 0 "
        'and confidence "low". Only count items you can clearly see.\n'
        "Reply with JSON only, no markdown:\n"
        "{"
        '"count": 0, '
        '"confidence": "high|medium|low", '
        '"details": "brief scene summary", '
        '"objects": ['
        '{"label": "item name", "confidence": "high", "x": 0.5, "y": 0.4}'
        "]"
        "}\n"
        "Only include objects in the list that you counted. "
        "x and y are normalized center coordinates from 0 to 1."
    )


def _detection_prompt(target: str, include_objects: bool = False) -> str:
    if include_objects:
        return (
            f'Analyze this image.\n'
            f'1. Is a "{target}" visible?\n'
            f'2. List every distinct object, person, or item you can identify.\n'
            'Reply with JSON only, no markdown:\n'
            '{'
            '"detected": true or false, '
            '"confidence": "high|medium|low", '
            '"details": "brief scene summary", '
            '"objects": ['
            '{"label": "person", "confidence": "high", "x": 0.5, "y": 0.4}'
            ']'
            '}\n'
            'x and y are normalized center coordinates from 0 to 1.'
        )
    return (
        f'Look at this image. Is there a "{target}" visible?\n'
        'Reply with JSON only, no markdown:\n'
        '{"detected": true or false, "confidence": "high|medium|low", "details": "brief explanation"}'
    )


def _parse_detection_response(text: str) -> dict:
    text = text.strip()
    parsed: dict | None = None
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match:
            try:
                parsed = json.loads(match.group())
            except json.JSONDecodeError:
                parsed = None

    if parsed is not None:
        parsed.setdefault("objects", [])
        if "count" in parsed:
            try:
                parsed["count"] = max(0, int(parsed["count"]))
            except (TypeError, ValueError):
                parsed["count"] = len(parsed["objects"])
        return parsed

    lowered = text.lower()
    return {
        "detected": "true" in lowered and "detected" in lowered,
        "confidence": "low",
        "details": text,
        "objects": [],
    }


def _normalize_count_result(result: dict) -> dict:
    objects = result.get("objects") or []
    confidence = str(result.get("confidence", "")).lower()

    count = result.get("count")
    try:
        count = max(0, int(count)) if count is not None else len(objects)
    except (TypeError, ValueError):
        count = len(objects)

    if confidence == "low":
        count = 0
        objects = []
    elif count == 0:
        objects = []
    elif len(objects) > count:
        objects = objects[:count]

    result["count"] = count
    result["objects"] = objects
    result["detected"] = count > 0
    return result


async def count_objects(
    image_path: Path,
    target: str | None = None,
) -> dict:
    target = target or settings.target_object
    with image_path.open("rb") as f:
        image_b64 = base64.b64encode(f.read()).decode("ascii")

    payload = {
        "model": settings.vision_model,
        "messages": [
            {
                "role": "user",
                "content": _count_prompt(target),
                "images": [image_b64],
            }
        ],
        "stream": False,
    }

    async with httpx.AsyncClient(timeout=120) as client:
        response = await client.post(
            f"{settings.ollama_url.rstrip('/')}/api/chat",
            json=payload,
        )
        response.raise_for_status()
        content = response.json()["message"]["content"]

    result = _parse_detection_response(content)
    result = _normalize_count_result(result)
    result["object"] = target
    return result


async def detect_object(
    image_path: Path,
    target: str | None = None,
    include_objects: bool = False,
) -> dict:
    target = target or settings.target_object
    with image_path.open("rb") as f:
        image_b64 = base64.b64encode(f.read()).decode("ascii")

    payload = {
        "model": settings.vision_model,
        "messages": [
            {
                "role": "user",
                "content": _detection_prompt(target, include_objects=include_objects),
                "images": [image_b64],
            }
        ],
        "stream": False,
    }

    async with httpx.AsyncClient(timeout=120) as client:
        response = await client.post(
            f"{settings.ollama_url.rstrip('/')}/api/chat",
            json=payload,
        )
        response.raise_for_status()
        content = response.json()["message"]["content"]

    result = _parse_detection_response(content)
    result["object"] = target
    return result
