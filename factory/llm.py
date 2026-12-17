"""Shared Claude call: send a prompt, get back JSON that matches a schema."""

from __future__ import annotations

import json

MODEL = "claude-opus-5-5"


def call_json(system: str, user: str, schema: dict, effort: str = "medium") -> dict:
    import anthropic

    client = anthropic.Anthropic()
    response = client.beta.messages.create(
        model=MODEL,
        max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        thinking={"type": "adaptive"},
        output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
        system=system,
        messages=[{"role": "user", "content": user}],
    )
    if response.stop_reason == "refusal":
        raise RuntimeError("Claude declined this request.")
    if response.stop_reason == "max_tokens":
        raise RuntimeError("Response was cut off (max_tokens).")
    text = next(b.text for b in response.content if b.type == "text")
    return json.loads(text)
