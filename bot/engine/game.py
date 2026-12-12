"""The game state machine.

NIGHT -> resolve_night() -> DAY -> start_vote() -> VOTE -> resolve_vote() -> NIGHT,
until one team wins (ENDED). Timers live outside the engine: whoever runs the game
decides when to call the resolve methods.
"""

import random
from dataclasses import dataclass
from enum import Enum
from typing import Sequence

from bot.engine.resolution import MafiaRule, TieRule, mafia_target, majority_choice
from bot.engine.roles import Role, Team, deal_roles

MAX_NOMINEES = 2


class GameError(Exception):
    """A move that is not allowed. The message is safe to show to the player."""


class Phase(Enum):
    NIGHT = "night"
    DAY = "day"  # discussion and nominations
    VOTE = "vote"
    ENDED = "ended"


@dataclass(frozen=True)
class Rules:
    mafia_rule: MafiaRule = MafiaRule.MAJORITY
    tie_rule: TieRule = TieRule.NO_ELIMINATION
    reveal_roles: bool = False  # show a dead player's role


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
        roles = deal_roles(player_ids, rng)
        self.players = {pid: Player(pid, role) for pid, role in roles.items()}
        self.rules = rules
        self.phase = Phase.NIGHT
        self.round = 1  # night N is followed by day N
        self.winner: Team | None = None
        self._last_protected: int | None = None
        self._reset_night()
        self._reset_day()

    def _reset_night(self) -> None:
        self.mafia_votes: dict[int, int] = {}
        self._protected: int | None = None
        self._investigated = False

    def _reset_day(self) -> None:
        self.nominations: dict[int, int] = {}  # nominee -> nominator
        self.nominees: list[int] = []  # seconded, in order
        self._seconders: set[int] = set()
        self.ballots: dict[int, int | None] = {}  # voter -> nominee, None = skip
        self._revoted = False

    # -- queries ---------------------------------------------------------

    def living(self, role: Role | None = None) -> list[Player]:
        return [p for p in self.players.values()
                if p.alive and (role is None or p.role is role)]

    def night_targets(self, actor_id: int) -> list[int]:
        """Who this player may target tonight. Empty means they just sleep."""
        actor = self._living_player(actor_id, Phase.NIGHT)
        if actor.role is Role.CIVILIAN:
            return []
        if actor.role is Role.DETECTIVE and self._investigated:
            return []
        excluded = {
            Role.MAFIA: {p.id for p in self.living(Role.MAFIA)},
            Role.DOCTOR: {self._last_protected},  # may save themself
            Role.DETECTIVE: {actor_id},
        }[actor.role]
        return [p.id for p in self.living() if p.id not in excluded]

    @property
    def doctor_has_chosen(self) -> bool:
        return self._protected is not None

    def turn_done(self, role: Role) -> bool:
        """True when nobody with this role is left to act tonight."""
        self._require(Phase.NIGHT)
        if role is Role.MAFIA:
            return all(p.id in self.mafia_votes for p in self.living(Role.MAFIA))
        if role is Role.DOCTOR:
            return not self.living(Role.DOCTOR) or self._protected is not None
        if role is Role.DETECTIVE:
            return not self.living(Role.DETECTIVE) or self._investigated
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
            self._protected = target_id
        else:
            self._investigated = True
            return self.players[target_id].role
        return None

    def resolve_night(self) -> NightResult:
        self._require(Phase.NIGHT)
        result = NightResult()
        target = mafia_target(self.mafia_votes.values(), self.rules.mafia_rule)
        if target is not None:
            if target == self._protected:
                result = NightResult(saved=target)
            else:
                self.players[target].alive = False
                result = NightResult(killed=target)
        self._last_protected = self._protected
        self._reset_night()
        if not self._check_win():
            self._reset_day()
            self.phase = Phase.DAY
        return result

    # -- day -------------------------------------------------------------

    def nominate(self, actor_id: int, target_id: int) -> None:
        self._living_player(actor_id, Phase.DAY)
        self._living_player(target_id, Phase.DAY, "That player is not alive in this game.")
        if actor_id == target_id:
            raise GameError("You can't nominate yourself.")
        if len(self.nominees) >= MAX_NOMINEES:
            raise GameError("Nominations are closed.")
        if actor_id in self.nominations.values():
            raise GameError("You have already nominated someone today.")
        if target_id in self.nominations:
            raise GameError("That player is already nominated. You can second it.")
        self.nominations[target_id] = actor_id

    def second(self, actor_id: int, target_id: int) -> None:
        self._living_player(actor_id, Phase.DAY)
        if target_id not in self.nominations:
            raise GameError("That player hasn't been nominated.")
        if target_id in self.nominees:
            raise GameError("That nomination is already seconded.")
        if len(self.nominees) >= MAX_NOMINEES:
            raise GameError("Nominations are closed.")
        if actor_id in (target_id, self.nominations[target_id]):
            raise GameError("Someone other than the nominator and nominee must second it.")
        if actor_id in self._seconders:
            raise GameError("You have already seconded a nomination today.")
        self._seconders.add(actor_id)
        self.nominees.append(target_id)

    def start_vote(self) -> list[int]:
        """Close nominations. With no seconded nominee, the day ends in night."""
        self._require(Phase.DAY)
        if self.nominees:
            self.phase = Phase.VOTE
        else:
            self._next_night()
        return list(self.nominees)

    def cast_vote(self, voter_id: int, choice: int | None) -> None:
        """Vote for a nominee, or None to skip. Voting again replaces the vote."""
        self._living_player(voter_id, Phase.VOTE)
        if choice is not None and choice not in self.nominees:
            raise GameError("You can only vote for a nominee or skip.")
        self.ballots[voter_id] = choice

    def resolve_vote(self) -> VoteResult:
        self._require(Phase.VOTE)
        eliminated = majority_choice(self.ballots.values())
        if eliminated is None:
            if self.rules.tie_rule is TieRule.REVOTE and not self._revoted:
                self._revoted = True
                self.ballots = {}
                return VoteResult(revote=True)
        else:
            self.players[eliminated].alive = False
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
