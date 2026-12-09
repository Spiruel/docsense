"""Optional Layer 2/3 LLM semantic and counterfactual documentation reviewer.

Uses stdlib `urllib.request` so no extra HTTP dependency is required. Activated
only when explicitly requested via `--llm` and an API key is configured via
`OPENAI_API_KEY` (or `DOCSENSE_LLM_API_KEY`).
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

_SYSTEM_PROMPT = """You are DocSense, a technical documentation reviewer grounded in psycholinguistics (arXiv:2610.29162).
Optimize for human comprehension speed, not token density or brevity for its own sake.
Given a documentation excerpt (and optional source code), return valid JSON with:
{
  "summary": "1-2 sentence assessment of comprehension quality",
  "findings": [
    {
      "quote": "exact problematic sentence or phrase",
      "issue": "concrete comprehension problem",
      "rewrite": "clearer, direct replacement preserving all technical detail",
      "why": "brief psycholinguistic or usability reason"
    }
  ],
  "missing_contract_items": ["important assumptions, edge cases, or failure modes not explained"]
}
Return at most 5 highest-impact findings. Do not invent behaviour not in the text."""


def review_file_with_llm(
    path: Path,
    model: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    max_chars: int = 12000,
) -> dict[str, Any]:
    """Run an optional LLM semantic review on a single documentation or code file."""
    key = api_key or os.environ.get("DOCSENSE_LLM_API_KEY") or os.environ.get("OPENAI_API_KEY")
    if not key:
        raise RuntimeError(
            "No API key found. Set OPENAI_API_KEY or DOCSENSE_LLM_API_KEY to use --llm."
        )

    endpoint_base = (
        base_url
        or os.environ.get("DOCSENSE_LLM_BASE_URL")
        or os.environ.get("OPENAI_BASE_URL")
        or "https://api.openai.com/v1"
    ).rstrip("/")
    chosen_model = model or os.environ.get("DOCSENSE_LLM_MODEL") or "gpt-4o-mini"

    content = path.read_text(encoding="utf-8", errors="replace")[:max_chars]
    payload = {
        "model": chosen_model,
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {
                "role": "user",
                "content": f"File: {path.name}\n\n```text\n{content}\n```",
            },
        ],
    }

    req = urllib.request.Request(
        f"{endpoint_base}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"LLM API error ({exc.code}): {body[:300]}") from exc

    raw_msg = data["choices"][0]["message"]["content"]
    return json.loads(raw_msg)
