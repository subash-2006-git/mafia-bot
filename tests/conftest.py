import pytest
from fakes import Target

from bot.client import MafiaBot
from bot.views import theme


@pytest.fixture(autouse=True)
def logged_in_user(monkeypatch):
    """Tests never log in, so give the bot a user ID."""
    monkeypatch.setattr(MafiaBot, "user", property(lambda self: Target(999)))


@pytest.fixture(autouse=True)
def artwork(monkeypatch, tmp_path):
    """Tests start with no artwork, whatever is in assets/."""
    monkeypatch.setattr(theme, "ASSETS", tmp_path)
    return tmp_path
