"""The night, one role at a time: each chooses from a private button grid."""

import logging

import discord

from bot.engine import Phase, Role
from bot.services.fake_players import fake_actions
from bot.views.picker import Decision, Picker

log = logging.getLogger(__name__)

TURNS = (Role.MAFIA, Role.DOCTOR, Role.DETECTIVE)
PROMPTS = {
    Role.MAFIA: "🔪 Who do you want to kill?",
    Role.DOCTOR: "💉 Who do you want to save?",
    Role.DETECTIVE: "🔍 Whose role do you want to see?",
}
QUESTIONS = {
    Role.MAFIA: "Kill **{}**?",
    Role.DOCTOR: "Save **{}**?",
    Role.DETECTIVE: "See **{}**'s role?",
}
WAITING = {
    Role.MAFIA: "🔪 The Mafia are choosing…",
    Role.DOCTOR: "💉 The Doctor is choosing…",
    Role.DETECTIVE: "🔍 The Detective is checking…",
}
ROLE_ANSWER = {
    Role.MAFIA: "the **Mafia**",
    Role.DOCTOR: "the **Doctor**",
    Role.DETECTIVE: "the **Detective**",
    Role.CIVILIAN: "a **Civilian**",
}


class NightTurn(Decision):
    phase = Phase.NIGHT

    def __init__(self, bot, lobby, role: Role, deadline: str) -> None:
        super().__init__(bot, lobby)
        self.role = role
        self.deadline = deadline

    def actors(self) -> list[int]:
        return [p.id for p in self.lobby.game.living(self.role)]

    def refusal(self, user_id: int) -> str | None:
        refusal = super().refusal(user_id)
        if refusal is None and self.lobby.game.players[user_id].role is not self.role:
            return "It isn't your turn. 💤"
        return refusal

    def picker(self, user_id: int) -> Picker:
        targets = self.lobby.game.night_targets(user_id)
        return Picker(
            [(t, self.lobby.name(t)) for t in targets],
            prompt=f"{PROMPTS[self.role]} ⏳ Ends {self.deadline}.",
            question=QUESTIONS[self.role].format,
            commit=lambda target: self.choose(user_id, target),
            refusal=lambda: self.refusal(user_id),
            after=lambda target: self.tell_team(user_id, target))

    def choose(self, user_id: int, target: int) -> str:
        found = self.lobby.game.night_action(user_id, target)
        self.confirmed.add(user_id)
        fake_actions(self.lobby, self.role)
        self.check()
        name = discord.utils.escape_markdown(self.lobby.name(target))
        if self.role is Role.DETECTIVE:
            return f"🔍 **{name}** is {ROLE_ANSWER[found]}."
        verb = "kill" if self.role is Role.MAFIA else "save"
        return f"✅ You chose to {verb} **{name}**."

    def check(self) -> None:
        if self.lobby.game.turn_done(self.role):
            self.done.set()

    async def tell_team(self, user_id: int, target: int) -> None:
        """Mafia see each other's choices in their private thread."""
        if self.role is not Role.MAFIA or len(self.actors()) < 2:
            return
        lobby = self.lobby
        try:
            await lobby.channels.mafia_thread.send(
                f"🔪 {discord.utils.escape_markdown(lobby.name(user_id))} chose "
                f"**{discord.utils.escape_markdown(lobby.name(target))}**.")
        except discord.HTTPException as error:
            log.warning("Could not tell the Mafia about a choice: %s", error)
