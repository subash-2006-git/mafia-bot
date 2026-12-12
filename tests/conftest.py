import pytest
from fakes import Target

from bot.client import MafiaBot
from bot.engine import roles
from bot.services import game_runner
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


@pytest.fixture(autouse=True)
def no_wait_before_first_night(monkeypatch):
    monkeypatch.setattr(game_runner, "FIRST_NIGHT_DELAY_SECONDS", 0)


@pytest.fixture
def two_mafia_at_seven(monkeypatch):
    """A second mafioso without needing ten players."""
    monkeypatch.setattr(roles, "_ROLES_BY_SIZE", ((6, 1, 1), (9, 2, 1), (20, 3, 2)))
