"""Standalone NVIDIA Nemotron API test using the official OpenAI-compatible SDK pattern."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from dotenv import load_dotenv
from openai import (
    APIConnectionError,
    APIError,
    APIStatusError,
    AuthenticationError,
    OpenAI,
    RateLimitError,
)

NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"
NVIDIA_MODEL = "nvidia/nemotron-3.5-super-vl-120b-a12b"
MAX_TOKENS = 3000
TEMPERATURE = 0.2
TEST_PROMPT = (
    "You are an industrial maintenance AI assistant. Explain three possible causes "
    "of abnormal machine vibration in a CNC machine and suggest preventive "
    "maintenance actions."
)


def sanitize_error_message(message: str, api_key: str) -> str:
    """Redact credentials or bearer tokens before printing any API error message."""
    sanitized = str(message)
    if api_key:
        sanitized = sanitized.replace(api_key, "[REDACTED]")
    sanitized = re.sub(r"nvapi-[A-Za-z0-9_-]+", "[REDACTED_NVIDIA_KEY]", sanitized)
    sanitized = re.sub(
        r"(Bearer\s+)[A-Za-z0-9._~+/=-]+",
        r"\1[REDACTED]",
        sanitized,
        flags=re.IGNORECASE,
    )
    return sanitized


def main() -> int:
    """Load NVIDIA_API_KEY from root .env and run a non-streaming text-only completion."""
    env_path = Path(__file__).resolve().parent / ".env"
    load_dotenv(dotenv_path=env_path, override=False)

    api_key = os.getenv("NVIDIA_API_KEY", "").strip()
    if not api_key:
        print(
            "ERROR [Config]: NVIDIA_API_KEY is missing or empty in root .env.",
            file=sys.stderr,
        )
        return 1

    print(f"Base URL : {NVIDIA_BASE_URL}")
    print(f"Model    : {NVIDIA_MODEL}")
    print("Stream   : False")
    print(f"Max Toks : {MAX_TOKENS}")
    print("Sending text-only test prompt to NVIDIA API...\n")

    try:
        client = OpenAI(
            base_url=NVIDIA_BASE_URL,
            api_key=api_key,
            timeout=60.0,
        )
        completion = client.chat.completions.create(
            model=NVIDIA_MODEL,
            messages=[
                {
                    "role": "user",
                    "content": TEST_PROMPT,
                }
            ],
            temperature=TEMPERATURE,
            max_tokens=MAX_TOKENS,
            stream=False,
            extra_body={"chat_template_kwargs": {"enable_thinking": False}},
        )
    except AuthenticationError as exc:
        status_code = getattr(exc, "status_code", 401)
        safe_msg = sanitize_error_message(getattr(exc, "message", str(exc)), api_key)
        print(
            f"ERROR [AuthenticationError | HTTP {status_code}]: {safe_msg}",
            file=sys.stderr,
        )
        return 2
    except RateLimitError as exc:
        status_code = getattr(exc, "status_code", 429)
        safe_msg = sanitize_error_message(getattr(exc, "message", str(exc)), api_key)
        print(
            f"ERROR [RateLimitError | HTTP {status_code}]: {safe_msg}",
            file=sys.stderr,
        )
        return 3
    except APIConnectionError as exc:
        safe_msg = sanitize_error_message(str(exc), api_key)
        print(
            f"ERROR [APIConnectionError]: Unable to reach {NVIDIA_BASE_URL} — {safe_msg}",
            file=sys.stderr,
        )
        return 4
    except APIStatusError as exc:
        safe_msg = sanitize_error_message(getattr(exc, "message", str(exc)), api_key)
        print(
            f"ERROR [APIStatusError | HTTP {exc.status_code}]: {safe_msg}",
            file=sys.stderr,
        )
        return 5
    except APIError as exc:
        safe_msg = sanitize_error_message(str(exc), api_key)
        print(f"ERROR [APIError]: {safe_msg}", file=sys.stderr)
        return 6
    except Exception as exc:
        safe_msg = sanitize_error_message(str(exc), api_key)
        print(f"ERROR [{type(exc).__name__}]: {safe_msg}", file=sys.stderr)
        return 7

    if not completion.choices:
        print("ERROR: API returned no completion choices.", file=sys.stderr)
        return 8

    choice = completion.choices[0]
    message = choice.message
    content = (message.content or "").strip()

    if not content:
        reasoning = getattr(message, "reasoning_content", None)
        print(
            "DIAGNOSTIC: NVIDIA API responded, but message.content is empty.\n"
            f"  finish_reason     : {choice.finish_reason}\n"
            f"  max_tokens        : {MAX_TOKENS}\n"
            f"  has_reasoning     : {bool(reasoning)}",
            file=sys.stderr,
        )
        if choice.finish_reason == "length":
            print(
                "  hint              : Generation stopped at max_tokens before final content was emitted.",
                file=sys.stderr,
            )
        if reasoning:
            print("=== Reasoning Content (partial/truncated) ===")
            print(reasoning)
            print("=============================================")
        if completion.usage:
            print(
                "\n=== Token Usage ===\n"
                f"Prompt tokens     : {completion.usage.prompt_tokens}\n"
                f"Completion tokens : {completion.usage.completion_tokens}\n"
                f"Total tokens      : {completion.usage.total_tokens}"
            )
        return 9

    print("=== NVIDIA Nemotron Response ===")
    print(content)
    print("================================")

    if completion.usage:
        print(
            "\n=== Token Usage ===\n"
            f"Prompt tokens     : {completion.usage.prompt_tokens}\n"
            f"Completion tokens : {completion.usage.completion_tokens}\n"
            f"Total tokens      : {completion.usage.total_tokens}"
        )
    else:
        print("\nToken usage: not returned by API.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
