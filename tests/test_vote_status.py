"""The live count on the vote card."""

from types import SimpleNamespace

from bot.views.day import vote_status


def test_shows_who_has_voted_but_not_for_whom():
    game = SimpleNamespace(ballots={2: 3},
                           living=lambda: [SimpleNamespace(id=n) for n in (1, 2, 3)])
    lobby = SimpleNamespace(game=game, mention="<@{}>".format)
    assert vote_status(lobby).split("\n") == [
        "🗳️ 1 of 3 have voted.", "✅ Voted: <@2>", "⏳ Still to vote: <@1>, <@3>"]
