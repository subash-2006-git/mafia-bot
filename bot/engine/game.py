"""The game state machine.

NIGHT -> resolve_night() -> DAY -> start_vote() -> VOTE -> resolve_vote() -> NIGHT,
until one team wins (ENDED). Timers live outside the engine: whoever runs the game
decides when to call the resolve methods.
"""

import random
from dataclasses import dataclass
from enum import Enum
from typing import Sequence

from bot.engine.resolution import MafiaRule, SaveNotice, TieRule, leaders, mafia_target
from bot.engine.roles import Role, Team, deal_roles, RoleBands


class GameError(Exception):
    """A move that is not allowed. The message is safe to show to the player."""


class Phase(Enum):
    NIGHT = "night"
    DAY = "day"  # discussion
    VOTE = "vote"
    ENDED = "ended"


@dataclass(frozen=True)
class Rules:
    mafia_rule: MafiaRule = MafiaRule.MAJORITY
    tie_rule: TieRule = TieRule.NO_ELIMINATION
    reveal_roles: bool = False  # show a dead player's role
    role_bands: RoleBands | None = None  # None = the default table
    announce_saves: SaveNotice = SaveNotice.NAMED
    doctor_self_save: bool = True
    doctor_repeat_save: bool = False  # the same player two nights running
    anonymous_votes: bool = False  # show totals, not who voted for whom
    first_night_kill: bool = True


@dataclass
class Player:
    id: int
    role: Role
    alive: bool = True


@dataclass(frozen=True)
class NightResult:
    killed: int | None = None
    saved: int | None = None  # targeted by the mafia, saved by the doctor


@dataclass(frozen=True)
class VoteResult:
    eliminated: int | None = None
    revote: bool = False


class Game:
    def __init__(self, player_ids: Sequence[int], rules: Rules = Rules(),
                 rng: random.Random | None = None) -> None:
        roles = deal_roles(player_ids, rng, rules.role_bands)
        self.players = {pid: Player(pid, role) for pid, role in roles.items()}
        self.rules = rules
        self.phase = Phase.NIGHT
        self.round = 1  # night N is followed by day N
        self.winner: Team | None = None
        self._last_protected: dict[int, int] = {}  # doctor -> who they saved
        # detective -> (night, target, role) for every check so far
        self.checks: dict[int, list[tuple[int, int, Role]]] = {}
        # (round, result) of every night and day, for the recap
        self.history: list[tuple[int, NightResult | VoteResult]] = []
        self._reset_night()
        self._reset_day()

    def _reset_night(self) -> None:
        self.mafia_votes: dict[int, int] = {}
        self._protected: dict[int, int] = {}  # doctor -> target
        self._investigated: set[int] = set()  # detectives who have checked

    def _reset_day(self) -> None:
        self.nominees: list[int] = []  # who can be voted for
        self.ballots: dict[int, int | None] = {}  # voter -> nominee, None = skip
        self._revoted = False

    # -- queries ---------------------------------------------------------

    def living(self, role: Role | None = None) -> list[Player]:
        return [p for p in self.players.values()
                if p.alive and (role is None or p.role is role)]

    def mafia_sleeps(self) -> bool:
        """True on a first night without a kill."""
        return self.round == 1 and not self.rules.first_night_kill

    def night_targets(self, actor_id: int) -> list[int]:
        """Who this player may target tonight. Empty means they just sleep."""
        actor = self._living_player(actor_id, Phase.NIGHT)
        if actor.role is Role.CIVILIAN:
            return []
        if actor_id in self._investigated:
            return []
        if actor.role is Role.MAFIA and self.mafia_sleeps():
            return []
        barred = set()  # who the doctor may not save
        if not self.rules.doctor_repeat_save:
            barred.add(self._last_protected.get(actor_id))
        if not self.rules.doctor_self_save:
            barred.add(actor_id)
        excluded = {
            Role.MAFIA: {p.id for p in self.living(Role.MAFIA)},
            Role.DOCTOR: barred,
            Role.DETECTIVE: {actor_id},
        }[actor.role]
        return [p.id for p in self.living() if p.id not in excluded]

    def has_protected(self, doctor_id: int) -> bool:
        return doctor_id in self._protected

    def turn_done(self, role: Role) -> bool:
        """True when nobody with this role is left to act tonight."""
        self._require(Phase.NIGHT)
        if role is Role.MAFIA:
            return self.mafia_sleeps() or all(p.id in self.mafia_votes for p in self.living(Role.MAFIA))
        if role is Role.DOCTOR:
            return all(p.id in self._protected for p in self.living(Role.DOCTOR))
        if role is Role.DETECTIVE:
            return all(p.id in self._investigated for p in self.living(Role.DETECTIVE))
        return True

    def night_complete(self) -> bool:
        """True when nobody is left to act."""
        return all(self.turn_done(role) for role in Role)

    def all_voted(self) -> bool:
        self._require(Phase.VOTE)
        return len(self.ballots) == len(self.living())

    # -- night -----------------------------------------------------------

    def night_action(self, actor_id: int, target_id: int) -> Role | None:
        """Record a kill vote, protection or check.

        Mafia and doctor may change their choice until the night ends. The
        detective gets one check, answered at once with the target's role.
        """
        if target_id not in self.night_targets(actor_id):
            raise GameError("You can't choose that player tonight.")
        role = self.players[actor_id].role
        if role is Role.MAFIA:
            self.mafia_votes[actor_id] = target_id
        elif role is Role.DOCTOR:
            self._protected[actor_id] = target_id
        else:
            self._investigated.add(actor_id)
            found = self.players[target_id].role
            self.checks.setdefault(actor_id, []).append((self.round, target_id, found))
            return found
        return None

    def resolve_night(self) -> NightResult:
        self._require(Phase.NIGHT)
        result = NightResult()
        target = mafia_target(self.mafia_votes.values(), self.rules.mafia_rule)
        if target is not None:
            if target in self._protected.values():
                result = NightResult(saved=target)
            else:
                self.players[target].alive = False
                result = NightResult(killed=target)
        self._last_protected = dict(self._protected)
        self.history.append((self.round, result))
        self._reset_night()
        if not self._check_win():
            self._reset_day()
            self.phase = Phase.DAY
        return result

    # -- day -------------------------------------------------------------

    def start_vote(self) -> list[int]:
        """End the discussion: every living player can be voted for."""
        self._require(Phase.DAY)
        self.phase = Phase.VOTE
        self.nominees = [p.id for p in self.living()]
        return list(self.nominees)

    def cast_vote(self, voter_id: int, choice: int | None) -> None:
        """Vote for another player, or None to skip. Voting again replaces the vote."""
        self._living_player(voter_id, Phase.VOTE)
        if choice == voter_id:
            raise GameError("You can't vote for yourself.")
        if choice is not None and choice not in self.nominees:
            raise GameError("You can't vote for that player.")
        self.ballots[voter_id] = choice

    def resolve_vote(self) -> VoteResult:
        """Most votes is eliminated. A tie, or skip on top, eliminates nobody."""
        self._require(Phase.VOTE)
        top = leaders(self.ballots.values())
        eliminated = top[0] if len(top) == 1 else None
        if eliminated is None:
            tied = [c for c in top if c is not None] if len(top) > 1 else []
            if tied and self.rules.tie_rule is TieRule.REVOTE and not self._revoted:
                self._revoted = True
                self.nominees = tied
                self.ballots = {}
                return VoteResult(revote=True)
        else:
            self.players[eliminated].alive = False
        self.history.append((self.round, VoteResult(eliminated=eliminated)))
        if not self._check_win():
            self._next_night()
        return VoteResult(eliminated=eliminated)

    # -- internals -------------------------------------------------------

    def _next_night(self) -> None:
        self.round += 1
        self.phase = Phase.NIGHT
        self._reset_night()

    def _check_win(self) -> bool:
        mafia = len(self.living(Role.MAFIA))
        if mafia == 0:
            self.winner = Team.TOWN
        elif mafia >= len(self.living()) - mafia:
            self.winner = Team.MAFIA
        else:
            return False
        self.phase = Phase.ENDED
        return True

    def _require(self, phase: Phase) -> None:
        if self.phase is not phase:
            raise GameError("You can't do that right now.")

    def _living_player(self, player_id: int, phase: Phase,
                       message: str = "You are not a living player in this game.") -> Player:
        self._require(phase)
        player = self.players.get(player_id)
        if player is None or not player.alive:
            raise GameError(message)
        return player
