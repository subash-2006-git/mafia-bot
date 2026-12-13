"""The optional rules."""

from test_day import bot, started  # noqa: F401 (fixture)

from bot.engine import NightResult, Role, SaveNotice
from bot.services import game_runner
from bot.views.role import role_text


def one(game, role):
    return game.living(role)[0].id


async def test_doctor_rules(bot):
    game = (await started(bot, doctor_self_save=False, doctor_repeat_save=True)).game
    doctor, other = one(game, Role.DOCTOR), one(game, Role.CIVILIAN)
    assert doctor not in game.night_targets(doctor)
    game.night_action(doctor, other)
    game.resolve_night()
    game.start_vote()
    game.resolve_vote()
    assert other in game.night_targets(doctor)


async def test_doctor_card_describes_the_rules(bot):
    lobby = await started(bot)
    doctor = one(lobby.game, Role.DOCTOR)
    assert "yourself included. Not the same one twice" in role_text(lobby, doctor)


async def test_no_kill_on_the_first_night(bot):
    lobby = await started(bot, first_night_kill=False, night_seconds=0)
    game = lobby.game
    mafia = one(game, Role.MAFIA)
    assert game.night_targets(mafia) == [] and game.turn_done(Role.MAFIA)
    assert await game_runner.play_night(bot, lobby) == NightResult()
    assert game.living(Role.MAFIA) and len(game.living()) == 7
    game.start_vote()
    game.resolve_vote()
    assert game.night_targets(mafia)  # from the second night on


async def test_how_a_save_is_announced(bot):
    lobby = await started(bot)
    result = NightResult(saved=101)
    for notice, expected, named in ((SaveNotice.NAMED, "Doctor saved", True),
                                    (SaveNotice.UNNAMED, "saved them", False),
                                    (SaveNotice.SILENT, "obody died", False)):
        lobby.settings = type(lobby.settings)(announce_saves=notice)
        card = game_runner.morning_card(lobby, result)["embed"]
        first_line = card.description.split("\n")[0]
        assert expected in first_line and ("<@101>" in first_line) is named


async def test_anonymous_votes_show_totals_only(bot):
    lobby = await started(bot, anonymous_votes=True)
    tally = game_runner.vote_tally(lobby, {101: 103, 102: 103}, [101, 102, 104])
    assert "**2** " + lobby.name(103) in tally and "←" not in tally
    assert lobby.name(101) not in tally and "Didn't vote: 1" in tally
