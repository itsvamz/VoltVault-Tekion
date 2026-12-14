"""Optional vision-model reader over any OpenAI-compatible endpoint.

Works with Qwen3-VL on a local Ollama (http://127.0.0.1:11434/v1) or a hosted
open model. The model only transcribes the screen; extraction.candidates()
decides what is battery health. In testing, a small model asked to classify
directly reported a charge-level-only screen as 80% health, while its plain
transcription parsed correctly as ambiguous.
"""

import base64
import os

import httpx

PROMPT = "Transcribe all text in this image exactly, line by line. Output only the text."


def _settings():
    base = os.getenv("AI_BASE_URL", "").strip().rstrip("/")
    model = os.getenv("AI_VISION_MODEL", "").strip()
    return base, model


def timeout_seconds():
    """AI_TIMEOUT_SECONDS, else 25 s on Vercel (inside the 60 s function limit), else 90 s."""
    value = os.getenv("AI_TIMEOUT_SECONDS", "").strip()
    return float(value or ("25" if os.getenv("VERCEL") == "1" else "90"))


def configured():
    base, model = _settings()
    return bool(base and model)


def model_name():
    return _settings()[1] or None


def transcribe(jpeg: bytes) -> str:
    base, model = _settings()
    headers = {}
    if os.getenv("AI_API_KEY", "").strip():
        headers["Authorization"] = "Bearer " + os.getenv("AI_API_KEY", "").strip()
    image = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
    body = {
        "model": model,
        "temperature": 0,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": PROMPT},
                    {"type": "image_url", "image_url": {"url": image}},
                ],
            }
        ],
    }
    with httpx.Client(timeout=timeout_seconds()) as client:
        response = client.post(base + "/chat/completions", json=body, headers=headers)
        response.raise_for_status()
        text = response.json()["choices"][0]["message"]["content"] or ""
    lines = [line for line in text.strip().splitlines() if not line.strip().startswith("```")]
    return "\n".join(lines)[:10000]
