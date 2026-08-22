"""Environment configuration for Jinx integrations."""

from __future__ import annotations

import logging
import os

logger = logging.getLogger("agent-Jinx_3932")

COMPOSIO_API_KEY = os.getenv("COMPOSIO_API_KEY")
COMPOSIO_USER_ID = os.getenv("COMPOSIO_USER_ID", "derri-main")
COMPOSIO_MCP_URL = os.getenv("COMPOSIO_MCP_URL")

# Phase 6 — permissioned computer access (local opt-in; off by default).
COMPUTER_ENABLED = os.getenv("JINX_COMPUTER_ENABLED", "false")
ALLOWED_PATHS = os.getenv("JINX_ALLOWED_PATHS", "")
ALLOWED_APPS = os.getenv("JINX_ALLOWED_APPS", "")

if not COMPOSIO_MCP_URL:
    logger.warning(
        "COMPOSIO_MCP_URL is not configured. Composio tools will not be available."
    )

if not COMPOSIO_API_KEY:
    logger.warning(
        "COMPOSIO_API_KEY is not configured. Composio authentication may fail."
    )
