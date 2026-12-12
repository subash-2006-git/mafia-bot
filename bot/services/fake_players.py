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
        elif player.role is not Role.DOCTOR or not game.has_protected(player.id):
            game.night_action(player.id, random.choice(targets))


def fake_votes(lobby: Lobby) -> None:
    game = lobby.game
    for player in game.living():
        if player.id in lobby.fakes:
            game.cast_vote(player.id, random.choice(
                [*(n for n in game.nominees if n != player.id), None]))
