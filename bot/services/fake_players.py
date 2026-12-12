"""Moves made by test players. No Discord calls."""

import random

from bot.engine import GameError, Phase, Role
from bot.services.lobby import Lobby


def fake_actions(lobby: Lobby, role: Role) -> None:
    """Let the fake players with this role act. Fake mafia side with a real teammate if there is one."""
    game = lobby.game
    if not lobby.fakes or game.phase is not Phase.NIGHT:
        return
    real_mafia = [p for p in game.living(Role.MAFIA) if p.id not in lobby.fakes]
    choice = next((game.mafia_votes[p.id] for p in real_mafia if p.id in game.mafia_votes), None)
    for player in game.living(role):
        if player.id not in lobby.fakes:
            continue
        targets = game.night_targets(player.id)
        if not targets:
            continue
        if player.role is Role.MAFIA:
            if choice is None:
                if real_mafia:
                    continue  # wait for the real players to choose
                choice = next(iter(game.mafia_votes.values()), None) or random.choice(targets)
            game.night_action(player.id, choice)
        elif player.role is not Role.DOCTOR or not game.doctor_has_chosen:
            game.night_action(player.id, random.choice(targets))


def _living_fakes(lobby: Lobby) -> list[int]:
    return [p.id for p in lobby.game.living() if p.id in lobby.fakes]


def fake_nomination(lobby: Lobby) -> int | None:
    """One fake nominates someone, leaving the other nomination slot to real players."""
    fakes = _living_fakes(lobby)
    if len(fakes) < 2:
        return None
    nominator = random.choice(fakes)
    target = random.choice([p.id for p in lobby.game.living() if p.id != nominator])
    lobby.game.nominate(nominator, target)
    return target


def fake_second(lobby: Lobby, nominee: int) -> bool:
    for fake in _living_fakes(lobby):
        try:
            lobby.game.second(fake, nominee)
            return True
        except GameError:
            continue
    return False


def fake_votes(lobby: Lobby) -> None:
    for fake in _living_fakes(lobby):
        lobby.game.cast_vote(fake, random.choice([*lobby.game.nominees, None]))
