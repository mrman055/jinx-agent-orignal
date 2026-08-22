"""Build the LiveKit Cloud SECRET_LIST for GitHub deploys.

GitHub cannot invent a Postgres database. It *can* refuse to ship Jinx to
LiveKit Cloud without JINX_DATABASE_URL, then inject that URL (and the other
keys) as agent secrets on every deploy.

LiveKit Cloud injects LIVEKIT_URL / LIVEKIT_API_KEY / LIVEKIT_API_SECRET
itself. Those must not appear in SECRET_LIST.
https://docs.livekit.io/deploy/agents/secrets/
https://docs.livekit.io/deploy/agents/managing-deployments/
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping

REQUIRED_CLOUD_SECRETS = (
    "JINX_DATABASE_URL",
    "DEEPGRAM_API_KEY",
    "GOOGLE_API_KEY",
)

OPTIONAL_CLOUD_SECRETS = (
    "GROQ_API_KEY",
    "JINX_GROQ_MODEL",
    "COMPOSIO_API_KEY",
    "COMPOSIO_MCP_URL",
    "COMPOSIO_USER_ID",
    "COMPOSIO_ALLOWED_TOOLS",
    "JINX_LLM_FALLBACK_MODEL",
    "JINX_SAFETY_MODE",
    "JINX_MULTI_USER",
    "JINX_USER_ID",
    "JINX_SEMANTIC_MEMORY",
    "JINX_EMBEDDING_MODEL",
    "JINX_SEMANTIC_THRESHOLD",
    "JINX_COST_LLM_INPUT_PER_MILLION",
    "JINX_COST_LLM_OUTPUT_PER_MILLION",
)

# Cloud containers have no local desktop. Keep these off unless explicitly set.
CLOUD_DEFAULTS = {
    "JINX_COMPUTER_ENABLED": "false",
    "JINX_HA_ENABLED": "false",
}


class CloudSecretsError(ValueError):
    """Raised when a Cloud deploy would ship without durable storage or keys."""


def build_secret_list(env: Mapping[str, str] | None = None) -> str:
    """
    Return a LiveKit ``SECRET_LIST`` string.

    Values must not contain commas: the GitHub Action splits on commas.
    """

    source = env if env is not None else os.environ
    pairs: list[str] = []
    missing: list[str] = []

    for key in REQUIRED_CLOUD_SECRETS:
        value = str(source.get(key, "")).strip()
        if not value:
            missing.append(key)
            continue
        _reject_comma(key, value)
        pairs.append(f"{key}={value}")

    if missing:
        raise CloudSecretsError(
            "Cloud deploy refused. Missing required secrets: "
            + ", ".join(missing)
            + ". Add them under GitHub → Settings → Secrets and variables → "
            "Actions. JINX_DATABASE_URL must be a Postgres URL so memory "
            "survives LiveKit Cloud redeploys."
        )

    for key in OPTIONAL_CLOUD_SECRETS:
        value = str(source.get(key, "")).strip()
        if not value:
            continue
        _reject_comma(key, value)
        pairs.append(f"{key}={value}")

    for key, default in CLOUD_DEFAULTS.items():
        value = str(source.get(key, default)).strip() or default
        _reject_comma(key, value)
        pairs.append(f"{key}={value}")

    return ",".join(pairs)


def _reject_comma(key: str, value: str) -> None:
    if "," in value:
        raise CloudSecretsError(
            f"{key} contains a comma, which breaks LiveKit SECRET_LIST. "
            "Choose a password or URL without commas."
        )


def main() -> int:
    try:
        print(build_secret_list())
    except CloudSecretsError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
