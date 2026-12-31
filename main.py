import logging
import os
from pathlib import Path

import discord
from discord.ext import commands
from dotenv import load_dotenv

from database import Database
from utils.permissions import GuardedTree, prefix_check, BotBlocked, BLOCKED

ROOT = Path(__file__).resolve().parent
DATABASE_FILE = ROOT / "data" / "friendship.db"

load_dotenv(ROOT / ".env", override=False)
logging.basicConfig(level=logging.INFO)

EXTENSIONS = (
    "commands.friendship",
    "commands.actions",
    "commands.memories",
    "commands.quotes",
    "commands.help",
    "commands.moderation",
)


class LulumiBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True

        super().__init__(
            command_prefix="!",
            tree_cls=GuardedTree,
            intents=intents,
            help_command=None,
            allowed_mentions=discord.AllowedMentions.none(),
        )

        self.db = Database(DATABASE_FILE)
        self.add_check(prefix_check)

    async def setup_hook(self):
        await self.db.initialize()

        for extension in EXTENSIONS:
            await self.load_extension(extension)

        synced = await self.tree.sync()
        logging.info("Registered %s global slash commands", len(synced))

    async def on_ready(self):
        logging.info("Connected as %s (%s)", self.user, self.user.id)

        await self.change_presence(
            activity=discord.Game(name="little moments together ♡")
        )

    async def on_command_error(self, ctx, error):
        if isinstance(error, commands.CommandNotFound):
            return

        if isinstance(error, BotBlocked):
            await ctx.reply(
                BLOCKED,
                mention_author=False,
                delete_after=10,
            )
            return

        logging.error("Prefix command failed: %s", error, exc_info=error)

        await ctx.reply(
            "Something went wrong. Please try again.",
            mention_author=False,
        )


if __name__ == "__main__":
    token = os.getenv("DISCORD_TOKEN", "").strip()

    if not token or token == "PASTE_YOUR_BOT_TOKEN_HERE":
        raise RuntimeError("Add DISCORD_TOKEN to your .env file.")

    LulumiBot().run(token, log_handler=None)
