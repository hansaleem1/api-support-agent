import os

import pytest

from support_agent.mock_api.runner import MockServer


@pytest.fixture(scope="session")
def mock():
    with MockServer() as server:
        yield server


@pytest.fixture(autouse=True)
def _no_real_keys(monkeypatch):
    """Tests must never see a real key, even if the developer has one exported."""
    for var in (
        "OPENAI_API_KEY",
        "MISTRAL_API_KEY",
        "ANTHROPIC_API_KEY",
        "SUPPORT_AGENT_PROVIDER",
        "OPENAI_BASE_URL",
    ):
        monkeypatch.delenv(var, raising=False)
    yield
    assert "ANTHROPIC_API_KEY" not in os.environ or os.environ["ANTHROPIC_API_KEY"].startswith("sk-test")
