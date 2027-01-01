import random
from typing import TYPE_CHECKING

import discord
from discord.ui import Item, TextDisplay

from ballsdex.core.discord import Container
from ballsdex.core.utils.formatting import format_command_mentions
from bd_models.models import GuildConfig
from settings.models import settings

if TYPE_CHECKING:
    from ballsdex.core.bot import BallsDexBot

# Discord limits a message to 4000 characters, longer tips would not leave enough space to the command's output
MAX_COMMAND_TIP_LENGTH = 1000


async def roll_tip(bot: "BallsDexBot", chance: int, guild_id: int | None = None) -> str | None:
    """
    Roll for a random tip.

    Parameters
    ----------
    bot: BallsDexBot
        The bot, used to resolve command mentions.
    chance: int
        The percentage of chances to get a tip.
    guild_id: int | None
        The guild where the tip is displayed. If set, its configuration is checked, as server
        admins may opt out of tips.

    Returns
    -------
    str | None
        A formatted tip, or `None` if tips are disabled, no tip is configured, or the roll failed.
    """
    if not chance or random.randint(1, 100) > chance:
        return None
    if guild_id is not None:
        # a missing guild config means the default value, which is enabled
        enabled = await GuildConfig.objects.filter(guild_id=guild_id).values_list("tips_enabled", flat=True).afirst()
        if enabled is False:
            return None
    tip = settings.get_formatted_tip()
    return format_command_mentions(tip, bot) if tip else None


def build_tip_item(tip: str) -> Item:
    """
    Build the component displaying a tip, following the configured appearance.
    """
    text = TextDisplay(f"-# \N{ELECTRIC LIGHT BULB} {tip}")
    return Container(text) if settings.tip_container else text


async def get_command_tip(interaction: discord.Interaction["BallsDexBot"]) -> str:
    """
    Roll for a tip to display below the output of a command.

    Returns
    -------
    str
        A formatted tip, or an empty string if there is nothing to display.
    """
    tip = await roll_tip(interaction.client, settings.command_tip_chance, interaction.guild_id)
    return tip if tip and len(tip) <= MAX_COMMAND_TIP_LENGTH else ""
