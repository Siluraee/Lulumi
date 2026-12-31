import logging

import discord
from discord import app_commands
from discord.ext import commands

from visuals import embed
from utils.permissions import is_owner


class Help(commands.Cog):
    @app_commands.command(name="help", description="See all friendship bot commands.")
    @app_commands.guild_only()
    async def help(self, interaction: discord.Interaction):
        card = embed(
            "୨୧  Lulumi's little guide",
            "Make memories and grow your friendships, one day at a time."
        )

        card.add_field(
            name="Friendships",
            value=(
                "`/friend` · `/friend_accept` · `/friend_decline`\n"
                "`/friends` · `/friendship` · `/unfriend` · `/anniversary`"
            ),
            inline=False
        )

        card.add_field(
            name="Little actions",
            value=(
                "`/hug` · `/pat` · `/compliment` · `/gift` · `/coffee` · "
                "`/comfort` · `/flower` · `/hangout` · `/letter` · "
                "`/checkin` · `/highfive` · `/bake`"
            ),
            inline=False
        )

        card.add_field(
            name="Memory book",
            value=(
                "`/memory add` · `/memory view` · `/memory random` · "
                "`/memory search` · `/memory edit` · `/memory remove` · "
                "`/memory archive`"
            ),
            inline=False
        )

        card.add_field(
            name="Quote book",
            value=(
                "Reply to a friend's message with `!quote`.\n"
                "`/quote view` · `/quote random` · `/quote search` · "
                "`/quote remove`"
            ),
            inline=False
        )

        card.add_field(
            name="Cooldowns",
            value="15–60 minutes per action, per friend. 250 XP per pair per UTC day.",
            inline=False
        )

        if is_owner(interaction.user.id):
            card.add_field(
                name="Owner controls",
                value="`/mod help` · Private moderation panel",
                inline=False
            )

        card.set_footer(text="No XP decay • Shared books are private")
        await interaction.response.send_message(embed=card, ephemeral=True)


async def setup(bot):
    await bot.add_cog(Help())

    @bot.tree.error
    async def on_error(interaction, error):
        logging.error("Slash command failed: %s", error, exc_info=error)

        message = "Something went wrong. Please try again. ♡"

        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)
