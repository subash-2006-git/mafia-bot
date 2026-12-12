"""Replying when something has gone wrong."""

import discord


async def tell_user(interaction: discord.Interaction, text: str) -> None:
    """Send a private message, whether or not the interaction was already answered."""
    try:
        if interaction.response.is_done():
            await interaction.followup.send(text, ephemeral=True)
        else:
            await interaction.response.send_message(text, ephemeral=True)
    except discord.HTTPException:
        pass  # the interaction has expired; the error is already logged
