import discord
from discord import app_commands
from discord.ext import commands

from commands.common import open_book
from visuals import embed


class Quotes(
    commands.GroupCog,
    group_name="quote",
    group_description="Your shared quote book"
):
    def __init__(self, bot):
        self.db = bot.db
        super().__init__()

    @commands.command(name="quote")
    @commands.guild_only()
    async def save_quote(self, ctx):
        reference = ctx.message.reference

        if not reference or not reference.message_id:
            await ctx.reply(
                "Reply to your friend's message with `!quote` to save it. ♡",
                mention_author=False
            )
            return

        if reference.channel_id != ctx.channel.id:
            await ctx.reply(
                "Please reply to a message in this channel.",
                mention_author=False
            )
            return

        message = reference.resolved

        if not isinstance(message, discord.Message):
            try:
                message = await ctx.channel.fetch_message(reference.message_id)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                await ctx.reply(
                    "I couldn't find that message.", mention_author=False
                )
                return

        if message.author.id == ctx.author.id or message.author.bot:
            await ctx.reply(
                "Choose a message written by one of your registered friends.",
                mention_author=False
            )
            return

        if not message.content.strip():
            await ctx.reply(
                "Only text quotes can be saved. Use /memory add to save a photo.",
                mention_author=False
            )
            return

        status, entry_id = await self.db.add_quote(
            ctx.guild.id,
            ctx.author.id,
            message.author.id,
            message.id,
            message.channel.id,
            message.content,
            int(message.created_at.timestamp())
        )

        if status == "blocked":
            text = "Quote saving is unavailable for this pair."

        elif status == "not_friends":
            text = "You must be registered friends with the author first. Use /friend. ♡"

        elif status == "duplicate":
            text = "That little moment is already in your shared book."

        else:
            card = embed(
                "୨୧  A little moment worth keeping",
                "Saved to your shared memory book. Open it privately "
                "with /memory view or /quote view."
            )
            card.set_footer(
                text=f"Quote #{entry_id}  •  Saved by {ctx.author.display_name}"
            )
            await ctx.reply(embed=card, mention_author=False)
            return

        await ctx.reply(text, mention_author=False)

    @app_commands.command(name="view", description="Browse your saved quotes privately.")
    @app_commands.guild_only()
    async def view(self, interaction: discord.Interaction, user: discord.Member):
        await open_book(interaction, self.db, user, "quotes")

    @app_commands.command(name="random", description="Show a random saved quote.")
    @app_commands.guild_only()
    async def random(self, interaction: discord.Interaction, user: discord.Member):
        await open_book(interaction, self.db, user, "quotes", random_page=True)

    @app_commands.command(name="search", description="Search through your friend's saved quotes.")
    @app_commands.guild_only()
    async def search(self, interaction: discord.Interaction, user: discord.Member, words: str):
        await open_book(interaction, self.db, user, "quotes", search=words[:200])

    @app_commands.command(name="remove", description="Remove a saved quote by its displayed ID.")
    @app_commands.guild_only()
    async def remove(self, interaction: discord.Interaction, quote_id: int):
        ok = await self.db.remove_entry(
            interaction.guild_id, interaction.user.id, "quotes", quote_id
        )
        await interaction.response.send_message(
            "Quote removed." if ok else "Quote not found.",
            ephemeral=True
        )


async def setup(bot):
    cog = Quotes(bot)
    cog.app_command.guild_only = True
    await bot.add_cog(cog)
