import random
import discord

from discord import app_commands
from discord.ext import commands

from commands.common import reject_target
from visuals import embed, level_info, friendship_image, safe
from database import DAILY_XP_CAP
from utils.cooldowns import COOLDOWNS, format_wait

ACTIONS = {
    "hug": (
        15,
        "🤍",
        "Give a warm hug.",
        [
            "{a} wrapped {b} in the warmest little hug.",
            "{a} gave {b} a hug that made the world feel a little softer.",
        ],
    ),

    "pat": (
        5,
        "🐾",
        "Give a little head pat.",
        [
            "{a} gave {b} the sweetest little head pats.",
            "{a} gently patted {b}'s head.",
        ],
    ),

    "compliment": (
        15,
        "🌷",
        "Give a sweet compliment.",
        [
            "{a} reminded {b} of how wonderful they are.",
            "{a} gave {b} a little confidence boost.",
        ],
    ),

    "gift": (
        25,
        "🎁",
        "Give a virtual gift.",
        [
            "{a} surprised {b} with a beautifully wrapped little gift.",
            "{a} picked out a thoughtful present for {b}.",
        ],
    ),

    "coffee": (
        20,
        "☕",
        "Share a cozy coffee.",
        [
            "{a} and {b} shared a cozy cup of coffee.",
            "{a} saved {b} a seat at their favorite little café.",
        ],
    ),

    "comfort": (
        20,
        "🫶",
        "Offer your friend comfort.",
        [
            "{a} sat next to {b} and reminded them that they aren't alone.",
            "{a} made a little safe space for {b}.",
        ],
    ),

    "flower": (
        10,
        "🌼",
        "Give your friend a flower.",
        [
            "{a} picked a little flower especially for {b}.",
            "{a} left a flower by {b}'s side.",
        ],
    ),

    "hangout": (
        30,
        "🌙",
        "Spend some virtual time together.",
        [
            "{a} and {b} spent a lovely evening talking about everything and nothing.",
            "{a} made a little time just for {b}.",
        ],
    ),

    "letter": (
        25,
        "💌",
        "Send a kind little letter.",
        [
            "{a} sealed a little letter with a heart for {b}.",
            "{a} sent {b} a handwritten note.",
        ],
    ),

    "checkin": (
        15,
        "🧸",
        "Check on your friend.",
        [
            "{a} checked in on {b} and asked how their day was going.",
            "{a} reminded {b} that someone is thinking of them.",
        ],
    ),

    "highfive": (
        5,
        "🙌",
        "Give a tiny high five.",
        [
            "{a} gave {b} a celebratory high five.",
            "{a} and {b} shared a little victory.",
        ],
    ),

    "bake": (
        20,
        "🍪",
        "Bake something together.",
        [
            "{a} and {b} baked cookies together in a cozy little kitchen.",
            "{a} and {b} shared a freshly baked treat.",
        ],
    ),
}


class Actions(commands.Cog):
    def __init__(self, bot):
        self.bot = bot


def make_action(bot, name, data):
    amount, emoji, description, messages = data

    async def run(
        interaction: discord.Interaction,
        user: discord.Member,
        note: str = None,
    ):
        if await reject_target(
            interaction,
            user,
            block_target=True,
        ):
            return

        if note and len(note) > 300:
            await interaction.response.send_message(
                "Keep your note under 300 characters.",
                ephemeral=True,
            )

            return

        result = await bot.db.action(
            interaction.guild_id,
            interaction.user.id,
            user.id,
            name,
            amount,
        )

        if result["status"] == "not_friends":
            await interaction.response.send_message(
                "Become friends with /friend before using friendship actions. ♡",
                ephemeral=True,
            )

            return

        if result["status"] == "blocked":
            await interaction.response.send_message(
                "This friendship action is unavailable.",
                ephemeral=True,
            )

            return

        if result["status"] == "cooldown":
            card = embed(
                "୨୧  A little patience",
                f"You recently used **/{name}** with {user.mention}.\n"
                f"Available again <t:{result['ready_at']}:R> "
                f"(**{format_wait(result['seconds'])}**).",
            )

            await interaction.response.send_message(
                embed=card,
                ephemeral=True,
            )

            return

        text = random.choice(messages).format(
            a=interaction.user.mention,
            b=user.mention,
        )

        if note:
            text += "\n\n" + safe(note)

        card = embed(
            f"{emoji}  {name.capitalize()}  ·  A little moment together",
            text,
        )

        card.add_field(
            name="Friendship XP",
            value=(
                f"+{result['gain']} XP"
                if result["gain"]
                else "Daily XP cap reached"
            ),
        )

        old_level, *_ = level_info(result["old_xp"])
        level, title, fraction, *_ = level_info(result["xp"])

        card.add_field(
            name="Friendship level",
            value=f"{level} · {title}",
        )

        card.set_footer(
            text=(
                f"{result['xp']:,} total XP  •  "
                f"{result['daily_earned']}/{DAILY_XP_CAP} earned today"
            )
        )

        if level > old_level:
            await interaction.response.defer()

            card.title = "୨୧  Your friendship has blossomed!"

            card.add_field(
                name="Level up!",
                value=(
                    f"Level {old_level} → {level}\n"
                    f"You've unlocked **{title}**."
                ),
                inline=False,
            )

            file = await friendship_image(
                interaction.user,
                user,
                result["xp"],
            )

            card.set_image(
                url="attachment://friendship.png"
            )

            await interaction.followup.send(
                embed=card,
                file=file,
            )

        else:
            await interaction.response.send_message(
                embed=card
            )

    return app_commands.guild_only()(
        app_commands.Command(
            name=name,
            description=(
                f"{description} "
                f"({COOLDOWNS[name] // 60}m cooldown)"
            ),
            callback=run,
        )
    )


async def setup(bot):
    cog = Actions(bot)
    cog.registered = []

    for name, data in ACTIONS.items():
        command = make_action(bot, name, data)

        bot.tree.add_command(command)
        cog.registered.append(name)

    await bot.add_cog(cog)


async def teardown(bot):
    for name in ACTIONS:
        bot.tree.remove_command(name)
