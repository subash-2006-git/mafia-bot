import pytest
from fakes import Target

from bot.client import MafiaBot


@pytest.fixture(autouse=True)
def logged_in_user(monkeypatch):
    """Tests never log in, so give the bot a user ID."""
    monkeypatch.setattr(MafiaBot, "user", property(lambda self: Target(999)))
