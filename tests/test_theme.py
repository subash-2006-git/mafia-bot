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


def test_a_servers_own_picture_replaces_the_default(artwork):
    (artwork / "night.gif").write_bytes(b"GIF89a")
    message = theme.card("night", "Night", art={"night": ("night.png", b"\x89PNG")})
    assert message["file"].filename == "night.png"
    assert message["embed"].image.url == "attachment://night.png"
    message["file"].close()


def test_default_artwork_is_complete():
    assets = Path(__file__).parent.parent / "assets"
    assert all((assets / f"{moment}.gif").stat().st_size < theme.MAX_BYTES
               for moment in theme.MOMENTS)


def test_progress_bar():
    assert theme.bar(0, 4, 4) == "▱▱▱▱" and theme.bar(2, 4, 4) == "▰▰▱▱"


def test_a_small_picture_is_a_thumbnail(artwork):
    (artwork / "night.gif").write_bytes(b"GIF89a")
    card = theme.embed("night", "Night", small=True)
    assert card.thumbnail.url == "attachment://night.gif" and card.image.url is None
