import logging
import os
from pathlib import Path

import discord
from discord.ext import commands
from dotenv import load_dotenv

from database import Database
from utils.permissions import GuardedTree, prefix_check, BotBlocked, BLOCKED

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")
logging.basicConfig(level=logging.INFO)

EXTENSIONS = (
    "commands.friendship",
    "commands.actions",
    "commands.memories",
    "commands.quotes",
    "commands.help",
    "commands.moderation",
)


class FriendshipBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True  # required by !quote
        super().__init__(
            command_prefix="!",
            tree_cls=GuardedTree,
            intents=intents,
            help_command=None,
            allowed_mentions=discord.AllowedMentions.none(),
        )
        db_path = Path(os.getenv("DATABASE_PATH", "data/friendship.db"))
        if not db_path.is_absolute():
            db_path = ROOT / db_path
        self.db = Database(db_path)
        self.add_check(prefix_check)

    async def setup_hook(self):
        await self.db.initialize()
        for extension in EXTENSIONS:
            await self.load_extension(extension)

        test_guild = os.getenv("TEST_GUILD_ID", "").strip()
        if test_guild:
            guild = discord.Object(id=int(test_guild))
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
        else:
            synced = await self.tree.sync()
        logging.info("Synced %s slash commands", len(synced))

    async def on_ready(self):
        logging.info("Connected as %s (%s)", self.user, self.user.id)
        await self.change_presence(
            activity=discord.Game(name="little moments together ♡")
        )

    async def on_command_error(self, ctx, error):
        if isinstance(error, commands.CommandNotFound):
            return
        if isinstance(error, BotBlocked):
            await ctx.reply(BLOCKED, mention_author=False, delete_after=10)
            return
        logging.error("Prefix command failed: %s", error, exc_info=error)
        await ctx.reply("Something went wrong. Please try again.", mention_author=False)


if __name__ == "__main__":
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        raise RuntimeError("Add DISCORD_TOKEN to your .env file.")
    FriendshipBot().run(token, log_handler=None)
