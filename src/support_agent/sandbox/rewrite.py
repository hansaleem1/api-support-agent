"""Point requests for real LLM API hosts at the local mock, keeping the path intact.

Keeping the path matters: a customer whose base URL is missing ``/v1`` must still
get the 404 they reported, so only the scheme and host are swapped.
"""

from __future__ import annotations

import re

REAL_HOSTS = ("api.openai.com", "api.mistral.ai")

_HOST_RE = re.compile(r"https?://(?:" + "|".join(re.escape(h) for h in REAL_HOSTS) + r")")


def rewrite_hosts(text: str, mock_url: str) -> str:
    """Replace ``https://api.openai.com`` (and friends) with ``mock_url``."""
    return _HOST_RE.sub(mock_url.rstrip("/"), text)
