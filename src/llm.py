"""Shared helpers for talking to the LLM (Groq).

Every script that calls the LLM imports from here, so the model name,
the API key loading, rate limiting and JSON parsing live in ONE place.
"""
import base64
import io
import json
import time
from pathlib import Path

from dotenv import load_dotenv
from groq import Groq

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")  # explicit path: works from any folder

VISION_MODEL = "qwen/qwen3.8-27b"     # reads page images (splitting only)
TEXT_MODEL = "openai/gpt-oss-120b"    # everything else: tagging, agent, answers

# Each Groq model has its own quota and its own options.
# out_per_min / max_out: Qwen's free tier writes at most ~1000 tokens per minute.
SETTINGS = {
    VISION_MODEL: {"out_per_min": 1000, "total_per_min": 8000, "max_out": 1000,
                   "options": {"reasoning_format": "hidden"}},
    TEXT_MODEL: {"out_per_min": 8000, "total_per_min": 8000, "max_out": 3000,
                 "options": {"reasoning_effort": "low", "include_reasoning": False}},
}

_client = None
_next_call_at = {}  # model -> time.time() before which we must not call it again


def get_client():
    """Create the Groq client once and reuse it."""
    global _client
    if _client is None:
        _client = Groq()  # reads GROQ_API_KEY from the environment
    return _client


def image_to_data_url(pil_image, quality=80):
    """Encode a PIL image as a base64 JPEG 'data URL' that the API accepts."""
    buffer = io.BytesIO()
    pil_image.convert("RGB").save(buffer, format="JPEG", quality=quality)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{encoded}"


def _wait_for_rate_limit(model):
    """Sleep until the rate limiter says we may call this model again."""
    delay = _next_call_at.get(model, 0) - time.time()
    if delay > 0:
        time.sleep(delay)


def _record_usage(model, usage):
    """After a call, work out how long to wait to stay under the per-minute limits."""
    limits = SETTINGS[model]
    minutes = max(usage.completion_tokens / limits["out_per_min"],
                  usage.total_tokens / limits["total_per_min"])
    _next_call_at[model] = time.time() + minutes * 60 * 1.05  # 5% safety margin


def _call(model, messages, max_tokens, temperature, json_mode):
    """One rate-limited request. Returns the reply text."""
    _wait_for_rate_limit(model)
    limits = SETTINGS[model]
    extra = {"response_format": {"type": "json_object"}} if json_mode else {}
    response = get_client().chat.completions.create(
        model=model,
        messages=messages,
        temperature=temperature,
        max_completion_tokens=min(max_tokens, limits["max_out"]),
        **limits["options"],
        **extra,
    )
    _record_usage(model, response.usage)
    return response.choices[0].message.content


def chat_json(messages, max_tokens=3000, retries=3, model=TEXT_MODEL):
    """Send messages and return the reply parsed into a Python dict.

    json_mode forces syntactically valid JSON. temperature=0 makes answers as
    repeatable as possible. Failures (rate limit, timeout, bad JSON) are retried
    with a growing wait, but a used-up DAILY quota is raised at once: waiting a
    minute cannot fix it.
    """
    last_error = None
    for attempt in range(1, retries + 1):
        try:
            return json.loads(_call(model, messages, max_tokens, 0, json_mode=True))
        except Exception as error:
            last_error = error
            if "tokens per day" in str(error):
                break
            if attempt < retries:
                time.sleep(20 * attempt)
    raise RuntimeError(f"LLM call failed: {last_error}")


def chat_text(messages, max_tokens=2000, temperature=0.3, model=TEXT_MODEL):
    """Send messages and return the plain-text reply."""
    return (_call(model, messages, max_tokens, temperature, json_mode=False) or "").strip()
