import logging
import os
from pathlib import Path

import discord
from discord.ext import commands
from dotenv import load_dotenv

from owner_database import ControlledDatabase as Database
from utils.permissions import GuardedTree, prefix_check, BotBlocked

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
    "commands.owner_controls",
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
            logging.info("Loaded %s", extension)

        synced = await self.tree.sync()

        logging.info(
            "Registered %s global slash commands",
            len(synced)
        )

        mod = self.tree.get_command("mod")

        if isinstance(mod, discord.app_commands.Group):
            logging.info(
                "Registered %s /mod entries",
                len(mod.commands)
            )

    async def on_ready(self):
        logging.info(
            "Connected as %s (%s)",
            self.user,
            self.user.id
        )

        status = await self.db.setting(
            "presence",
            "little moments together ♡"
        )

        await self.change_presence(
            activity=discord.Game(name=status)
        )

    async def on_command_error(self, ctx, error):

        if isinstance(error, commands.CommandNotFound):
            return

        if isinstance(error, BotBlocked):
            await ctx.reply(
                str(error),
                mention_author=False,
                delete_after=10
            )
            return

        logging.error(
            "Prefix command failed: %s",
            error,
            exc_info=error
        )

        await ctx.reply(
            "Something went wrong. Please try again.",
            mention_author=False
        )


if __name__ == "__main__":
    token = os.getenv("DISCORD_TOKEN", "").strip()

    if not token or token == "PASTE_YOUR_BOT_TOKEN_HERE":
        raise RuntimeError(
            "Add DISCORD_TOKEN to your .env file."
        )

    LulumiBot().run(
        token,
        log_handler=None
    )
