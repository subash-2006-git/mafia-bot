import random
from collections import Counter

import pytest

from bot.engine import (Game, GameError, MafiaRule, NightResult, Phase, Role, Rules,
                        Team, TieRule, VoteResult, check_role_bands, deal_roles)


def make_game(players=7, **rules):
    """A game with known roles: mafia first, then doctor, detective, civilians."""
    game = Game(list(range(1, players + 1)), Rules(**rules), random.Random(0))
    mafia = {5: 1, 7: 2, 10: 3}[players]  # fixed for these tests, whatever gets dealt
    order = [Role.MAFIA] * mafia + [Role.DOCTOR, Role.DETECTIVE]
    order += [Role.CIVILIAN] * (players - len(order))
    for player, role in zip(game.players.values(), order):
        player.role = role
    return game


# 7 players: 1 and 2 mafia, 3 doctor, 4 detective, 5-7 civilians.

def to_day(game):
    game.resolve_night()


def end_day(game):
    game.start_vote()
    game.resolve_vote()


def to_second_night(game):
    to_vote(game)
    game.resolve_vote()  # nobody votes


def to_vote(game):
    to_day(game)
    game.start_vote()


@pytest.mark.parametrize("players, mafia, special", [
    (5, 1, 1), (9, 1, 1), (10, 2, 1), (15, 2, 1), (16, 3, 2), (20, 3, 2)])
def test_role_counts(players, mafia, special):
    counts = Counter(deal_roles(range(players)).values())
    assert counts[Role.MAFIA] == mafia
    assert counts[Role.DOCTOR] == counts[Role.DETECTIVE] == special
    assert sum(counts.values()) == players


@pytest.mark.parametrize("ids", [range(4), range(21), [1, 1, 2, 3, 4]])
def test_bad_player_lists(ids):
    with pytest.raises(ValueError):
        deal_roles(ids)


def test_mafia_can_kill_on_the_first_night():
    game = make_game()
    assert game.night_targets(1) == [3, 4, 5, 6, 7]
    assert not game.night_complete()
    game.night_action(1, 5)
    assert game.resolve_night() == NightResult(killed=5)
    assert game.phase is Phase.DAY


def test_night_targets():
    game = make_game()
    to_second_night(game)
    assert game.night_targets(1) == [3, 4, 5, 6, 7]  # not fellow mafia
    assert game.night_targets(3) == [1, 2, 3, 4, 5, 6, 7]  # doctor may self-save
    assert 4 not in game.night_targets(4)
    assert game.night_targets(5) == []


def test_kill_and_save():
    game = make_game()
    to_second_night(game)
    game.night_action(1, 5)
    game.night_action(2, 5)
    game.night_action(3, 6)
    assert game.resolve_night() == NightResult(killed=5)
    assert not game.players[5].alive

    end_day(game)
    game.night_action(1, 7)
    game.night_action(3, 7)
    assert game.resolve_night() == NightResult(saved=7)
    assert game.players[7].alive


@pytest.mark.parametrize("rule, choices, killed", [
    (MafiaRule.UNANIMOUS, {1: 5, 2: 6}, None),
    (MafiaRule.UNANIMOUS, {1: 5}, 5),  # the other abstained
    (MafiaRule.UNANIMOUS, {}, None),
    (MafiaRule.MAJORITY, {1: 5, 2: 6}, None),
    (MafiaRule.MAJORITY, {1: 5, 2: 5}, 5),
    (MafiaRule.MAJORITY, {1: 5}, 5),
])
def test_mafia_agreement(rule, choices, killed):
    game = make_game(mafia_rule=rule)
    to_second_night(game)
    for actor, target in choices.items():
        game.night_action(actor, target)
    assert game.resolve_night().killed == killed


def test_doctor_cannot_repeat_target_next_night():
    game = make_game()
    to_second_night(game)
    game.night_action(3, 5)
    game.resolve_night()
    end_day(game)
    assert 5 not in game.night_targets(3)
    game.resolve_night()  # abstains, so 5 is allowed again
    end_day(game)
    assert 5 in game.night_targets(3)


def test_detective_checks_once():
    game = make_game()
    to_second_night(game)
    assert game.night_action(4, 1) is Role.MAFIA
    assert game.night_targets(4) == []
    with pytest.raises(GameError):
        game.night_action(4, 5)
    game.resolve_night()
    end_day(game)
    assert game.night_action(4, 5) is Role.CIVILIAN


def test_night_complete():
    game = make_game()
    to_second_night(game)
    for actor, target in [(1, 5), (2, 5), (3, 6)]:
        game.night_action(actor, target)
        assert not game.night_complete()
    game.night_action(4, 1)
    assert game.night_complete()


@pytest.mark.parametrize("ballots, eliminated", [
    ({1: 5, 2: 5, 3: 5, 4: None}, 5),
    ({1: 5, 2: 5, 3: 6, 4: None}, 5),  # most votes is enough
    ({1: 5, 2: 5, 3: 6, 4: 6}, None),  # tie
    ({1: 5, 2: 5, 3: None, 4: None}, None),  # tied with skip
    ({1: None, 2: None, 3: 5}, None),  # skip wins
    ({1: 5}, 5),
    ({}, None),
])
def test_day_vote(ballots, eliminated):
    game = make_game()
    to_vote(game)
    for voter, choice in ballots.items():
        game.cast_vote(voter, choice)
    assert game.resolve_vote() == VoteResult(eliminated=eliminated)
    assert game.phase is Phase.NIGHT


def test_one_revote_between_the_tied():
    game = make_game(tie_rule=TieRule.REVOTE)
    to_vote(game)
    for voter, choice in {1: 5, 2: 6}.items():
        game.cast_vote(voter, choice)
    assert game.resolve_vote() == VoteResult(revote=True)
    assert game.nominees == [5, 6] and game.ballots == {}
    with pytest.raises(GameError):
        game.cast_vote(1, 7)
    game.cast_vote(1, 5)
    game.cast_vote(2, 6)
    assert game.resolve_vote() == VoteResult()  # only one revote
    assert game.phase is Phase.NIGHT


def test_skip_on_top_is_not_revoted():
    game = make_game(tie_rule=TieRule.REVOTE)
    to_vote(game)
    game.cast_vote(1, None)
    assert game.resolve_vote() == VoteResult()


def test_vote_changes_and_validation():
    game = make_game()
    to_vote(game)
    for voter, choice in [(1, 1), (1, 99), (99, 5)]:  # self, stranger, not playing
        with pytest.raises(GameError):
            game.cast_vote(voter, choice)
    game.cast_vote(1, 5)
    game.cast_vote(1, None)
    assert game.ballots == {1: None}
    for voter in range(2, 8):
        game.cast_vote(voter, None)
    assert game.all_voted()


def test_doctor_self_save_but_not_twice_running():
    game = make_game()
    game.night_action(1, 3)
    game.night_action(3, 3)
    assert game.resolve_night() == NightResult(saved=3)
    end_day(game)
    assert 3 not in game.night_targets(3)


def test_most_picked_victim_wins():
    game = make_game(10)  # 3 mafia
    for actor, target in [(1, 6), (2, 6), (3, 7)]:
        game.night_action(actor, target)
    assert game.resolve_night().killed == 6


def test_dead_cannot_act():
    game = make_game()
    to_second_night(game)
    game.night_action(1, 5)
    game.resolve_night()
    game.start_vote()
    for voter, choice in [(5, 1), (1, 5)]:
        with pytest.raises(GameError):
            game.cast_vote(voter, choice)


def test_town_wins_by_voting_out_mafia():
    game = make_game(5)
    to_vote(game)
    for voter in (2, 3, 4):
        game.cast_vote(voter, 1)
    game.resolve_vote()
    assert (game.phase, game.winner) == (Phase.ENDED, Team.TOWN)
    with pytest.raises(GameError):
        game.resolve_night()


def test_mafia_wins_at_parity():
    game = make_game(5)
    to_second_night(game)
    for victim in (4, 5):
        game.night_action(1, victim)
        game.resolve_night()
        if game.phase is Phase.DAY:
            end_day(game)
    assert (game.phase, game.winner) == (Phase.NIGHT, None)  # 1 mafia vs 2
    game.night_action(1, 3)
    game.resolve_night()
    assert (game.phase, game.winner) == (Phase.ENDED, Team.MAFIA)


@pytest.mark.parametrize("players", range(5, 21))
@pytest.mark.parametrize("rules", [Rules(), Rules(MafiaRule.MAJORITY, TieRule.REVOTE)])
def test_random_games_finish(players, rules):
    for seed in range(50):
        rng = random.Random(seed)
        game = Game(list(range(players)), rules, rng)
        for _ in range(1000):
            if game.phase is Phase.ENDED:
                break
            living = [p.id for p in game.living()]
            if game.phase is Phase.NIGHT:
                for actor in living:
                    if targets := game.night_targets(actor):
                        game.night_action(actor, rng.choice(targets))
                game.resolve_night()
            elif game.phase is Phase.DAY:
                game.start_vote()
            else:
                for voter in living:
                    game.cast_vote(voter, rng.choice(
                        [*(n for n in game.nominees if n != voter), None]))
                game.resolve_vote()
        assert game.winner is not None, (players, seed)
        assert (game.winner is Team.TOWN) == (not game.living(Role.MAFIA))


def test_two_doctors_and_two_detectives():
    game = Game(list(range(16)), rng=random.Random(1))
    mafia = [p.id for p in game.living(Role.MAFIA)]
    first, second = [p.id for p in game.living(Role.DOCTOR)]
    checker, other = [p.id for p in game.living(Role.DETECTIVE)]
    victim = next(p.id for p in game.living(Role.CIVILIAN))

    for actor in mafia:
        game.night_action(actor, victim)
    game.night_action(first, victim)
    assert not game.turn_done(Role.DOCTOR)  # waits for both
    game.night_action(second, checker)
    assert game.turn_done(Role.DOCTOR)

    game.night_action(checker, mafia[0])
    assert game.night_targets(checker) == [] and game.night_targets(other)
    assert not game.turn_done(Role.DETECTIVE)
    game.night_action(other, mafia[0])
    assert game.turn_done(Role.DETECTIVE)

    assert game.resolve_night() == NightResult(saved=victim)  # either doctor's save counts
    game.start_vote()
    game.resolve_vote()
    assert victim not in game.night_targets(first) and checker in game.night_targets(first)
    assert checker not in game.night_targets(second) and victim in game.night_targets(second)


def test_custom_role_table():
    bands = ((1, 0, 2), (2, 1, 1), (3, 2, 2))
    check_role_bands(bands)
    counts = Counter(deal_roles(range(5), bands=bands).values())
    assert (counts[Role.MAFIA], counts[Role.DOCTOR], counts[Role.DETECTIVE]) == (1, 0, 2)
    assert Game(list(range(5)), Rules(role_bands=bands)).living(Role.DOCTOR) == []


@pytest.mark.parametrize("bands", [
    ((0, 1, 1), (2, 1, 1), (3, 2, 2)),   # no mafia
    ((3, 1, 1), (2, 1, 1), (3, 2, 2)),   # mafia would win at once
    ((1, 4, 1), (2, 1, 1), (3, 2, 2)),   # too many doctors
    ((2, 3, 3), (2, 1, 1), (3, 2, 2)),   # more roles than players
    ((1, 1, 1), (2, 1, 1)),
])
def test_bad_role_tables_are_refused(bands):
    with pytest.raises(ValueError):
        check_role_bands(bands)

