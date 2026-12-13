"""The day vote: every living player privately picks someone, or skips."""

import discord

from bot.engine import Phase
from bot.views.picker import Decision, Picker


def safe_name(lobby, user_id: int) -> str:
    return discord.utils.escape_markdown(lobby.name(user_id))


def vote_status(lobby) -> str:
    """Who has voted and who hasn't, never for whom."""
    game = lobby.game
    living = [p.id for p in game.living()]
    voted = [lobby.mention(n) for n in living if n in game.ballots]
    waiting = [lobby.mention(n) for n in living if n not in game.ballots]
    lines = [f"🗳️ {len(voted)} of {len(living)} have voted."]
    for label, names in (("✅ Voted", voted), ("⏳ Still to vote", waiting)):
        if names:
            lines.append(f"{label}: {', '.join(names)}")
    return "\n".join(lines)


class DayVote(Decision):
    phase = Phase.VOTE

    def __init__(self, bot, lobby, deadline: str, on_vote) -> None:
        super().__init__(bot, lobby)
        self.deadline = deadline
        self.on_vote = on_vote  # updates the count in the game channel

    def actors(self) -> list[int]:
        return [p.id for p in self.lobby.game.living()]

    def picker(self, user_id: int) -> Picker:
        return Picker(
            [(t, self.lobby.name(t)) for t in self.lobby.game.nominees if t != user_id],
            prompt=f"⚖️ Who should be eliminated? ⏳ Ends {self.deadline}.",
            question="Vote to eliminate **{}**?".format,
            commit=lambda choice: self.choose(user_id, choice),
            refusal=lambda: self.refusal(user_id),
            after=self.on_vote, skip=True)

    def choose(self, user_id: int, choice: int | None) -> str:
        self.lobby.game.cast_vote(user_id, choice)
        self.confirmed.add(user_id)
        if self.lobby.game.all_voted():
            self.done.set()
        picked = "to skip" if choice is None else f"for **{safe_name(self.lobby, choice)}**"
        return f"✅ You voted {picked}."
