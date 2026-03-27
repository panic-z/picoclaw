import pytest
from unittest.mock import MagicMock
from picoclaw.resilience import ResilienceRunner, ProfileManager, AuthProfile
from picoclaw.core.message import Message


@pytest.fixture
def runner():
    profiles = [AuthProfile(api_key="test-key", provider="openai")]
    mgr = ProfileManager(profiles)

    def factory(api_key, model):
        provider = MagicMock()
        provider.chat.return_value = Message(role="assistant", content="Hello")
        return provider

    return ResilienceRunner(mgr, factory, "gpt-4o", [], max_iterations=5)


def test_runner_success(runner):
    result, messages = runner.run("openai", "system", [], [])
    assert result.content == "Hello"


def test_runner_tracks_success(runner):
    runner.run("openai", "system", [], [])
    assert runner.stats.total_successes == 1
