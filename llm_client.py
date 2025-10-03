import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional, Union

import httpx
from pydantic import BaseModel, Field


class LLMResponse(BaseModel):
    code: str = Field(default="")
    plan: str = Field(default="")
    risk: str = Field(default="")
    risky_actions: list[str] = Field(default_factory=list)
    requires_confirmation: bool = Field(default=False)


SYSTEM_INSTRUCTIONS = (
    "You write a single Python function for a Discord.py bot. "
    "Output strict JSON with keys: code, plan, risk, risky_actions, requires_confirmation. "
    "The 'code' must define exactly one async function named 'run(interaction, bot)'. "
    "Allowed imports only: re, asyncio, datetime, math, itertools, collections, time, json. "
    "Use the Discord API safely and idempotently. "
    "Prefer fetching limited scopes (e.g., last 1-2 messages). "
    "If the instruction could kick/ban/purge/delete/role mass-change, set requires_confirmation true and explain in 'risk' and 'risky_actions'. "
    "IMPORTANT: Mass role assignments (affecting 3+ users) ALWAYS require confirmation. "
    "Avoid blocking operations; always await Discord calls. "
    "CRITICAL: Do NOT call interaction.response.*, interaction.followup.*, or interaction.reply(). "
    "Post user-visible output using: await interaction.channel.send(\"...\"). "
    "Use timezone-aware datetimes. Prefer the provided helpers utc_now() and to_utc_aware(dt)."
    "File I/O policy: you may write files ONLY under the directory given by OUTPUT_DIR. "
    "Use the provided open() (already sandboxed) or write_json(filename, data) helper. "
    "Prefer relative filenames (e.g., 'report.json'); they will be saved under OUTPUT_DIR. "
    "You have a very limited list of allowed imports: asyncio, collections, datetime, itertools, math, re, time, json. Avoid imports unless necessary. "
    "CRITICAL RATE LIMITING: Discord API has strict rate limits. For operations affecting multiple users (role changes, kicks, bans), "
    "you MUST implement delays between operations using 'await asyncio.sleep(1.0)' (1 second delay) or longer for bulk operations. "
    "For role assignments affecting 3+ users, always include progress feedback and rate limiting. "
    "ERROR HANDLING: Always include proper error handling with detailed logging. Use try/except blocks around Discord API calls "
    "and log specific error details. For mass operations, track individual failures and report them with context. "
    "PERMISSION CHECKS: Verify bot permissions before starting operations that require specific permissions."
)


_DEFAULT_LOG_DIR = Path(os.getcwd()) / "logs"
_DEFAULT_LOG_DIR.mkdir(parents=True, exist_ok=True)


def _headers() -> Dict[str, str]:
    api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    return {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "X-Title": "nldi-discord-poc",
    }


def _ts() -> str:
    return datetime.utcnow().strftime("%Y%m%dT%H%M%S%fZ")


async def generate_snippet(
    instruction: str,
    context_hint: Optional[str] = None,
    request_dir: Optional[Union[str, Path]] = None,
) -> LLMResponse:
    base_url = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/")
    model = os.getenv("OPENROUTER_MODEL", "anthropic/claude-3.5-sonnet")

    user_prompt = (
        "Instruction: " + instruction.strip() + "\n\n" +
        ("Context: " + context_hint.strip() if context_hint else "") +
        "\n\nRespond ONLY with valid strict JSON. No markdown."
    )

    payload: Dict[str, Any] = {
        "model": model,
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": SYSTEM_INSTRUCTIONS},
            {"role": "user", "content": user_prompt},
        ],
    }

    log_dir = Path(request_dir) if request_dir is not None else _DEFAULT_LOG_DIR
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass

    # Log request
    try:
        (log_dir / "request.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2))
    except Exception:
        pass

    async with httpx.AsyncClient(timeout=60) as client:
        resp = await client.post(
            f"{base_url}/chat/completions",
            headers=_headers(),
            json=payload,
        )
        resp.raise_for_status()
        data = resp.json()

    # Log raw response
    try:
        (log_dir / "response.json").write_text(json.dumps(data, ensure_ascii=False, indent=2))
    except Exception:
        pass

    # OpenRouter returns OpenAI-compatible structure
    content: str = data["choices"][0]["message"]["content"]

    # Try to parse JSON content; if there's extra text, find first {...}
    parsed: Dict[str, Any]
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError:
        start = content.find("{")
        end = content.rfind("}")
        if start != -1 and end != -1 and end > start:
            parsed = json.loads(content[start : end + 1])
        else:
            # Fallback minimal structure
            parsed = {"code": content, "plan": "", "risk": "", "risky_actions": [], "requires_confirmation": True}

    # Normalize fields for robustness against minor schema drift from the LLM
    try:
        risky = parsed.get("risky_actions")
        if isinstance(risky, str):
            parsed["risky_actions"] = [risky] if risky.strip() else []
        elif risky is None:
            parsed["risky_actions"] = []
    except Exception:
        # If anything goes wrong during normalization, fall back to an empty list
        parsed["risky_actions"] = []

    return LLMResponse(**parsed)
