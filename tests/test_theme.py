from pathlib import Path

from bot.views import theme


def test_without_art_there_is_only_a_coloured_card():
    message = theme.card("night", "Night", "sleep")
    assert set(message) == {"embed"}
    assert message["embed"].colour.value == theme.COLOURS["night"]
    assert message["embed"].image.url is None


def test_art_is_attached_and_shown(artwork):
    (artwork / "night.gif").write_bytes(b"GIF89a")
    message = theme.card("night", "Night")
    assert message["file"].filename == "night.gif"
    assert message["embed"].image.url == "attachment://night.gif"
    assert theme.embed("night", "Night").image.url == "attachment://night.gif"
    message["file"].close()


def test_oversized_art_is_ignored(artwork, monkeypatch):
    monkeypatch.setattr(theme, "MAX_BYTES", 3)
    (artwork / "vote.png").write_bytes(b"too big")
    assert "file" not in theme.card("vote", "Vote")


def test_every_moment_is_documented():
    guide = (Path(__file__).parent.parent / "assets" / "README.md").read_text(encoding="utf-8")
    assert all(f"`{moment}`" in guide for moment in theme.COLOURS if moment != "info")
