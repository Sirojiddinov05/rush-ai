"""Startup probe shared by the LIVE launcher and credential validation."""
import os
import re

def probe(client, model):
    response = client.responses.create(model=model, input="Reply OK.", max_output_tokens=128, store=False)
    if not (response.output_text or "").strip():
        raise ValueError("Проверка вернула пустой ответ.")

def diagnostic(exc, secret=None):
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        body = body.get("error", body)
    fields = body if isinstance(body, dict) else {}
    parts = [type(exc).__name__, f"HTTP {getattr(exc, 'status_code', None) or '—'}"]
    for key in ("message", "code", "param"):
        if isinstance(fields.get(key), (str, int)):
            parts.append(f"{key}={fields[key]}")
    if not fields.get("message"):
        parts.append(str(exc))
    request_id = getattr(exc, "request_id", None)
    if request_id:
        parts.append(f"Request ID={request_id}")
    text = " | ".join(parts)
    for value in (secret, os.getenv("OPENAI_API_KEY")):
        if value:
            text = text.replace(value, "[скрыто]")
    return re.sub(r"sk-[A-Za-z0-9_-]+", "[скрыто]", " ".join(text.split()))[:1000]
