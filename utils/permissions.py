from discord import app_commands
from discord.ext import commands

OWNER_ID = 1363223817379385657

DENIED = "You do not have access to this command."
BLOCKED = "You are currently restricted from using this bot."


def is_owner(user_id):
    return int(user_id) == OWNER_ID


def require_owner(user_id):
    if not is_owner(user_id):
        raise PermissionError(
            "Only the configured owner may perform this operation."
        )


async def guard_interaction(
    interaction,
    db,
    owner_only=False
):
    if owner_only and not is_owner(interaction.user.id):
        message = DENIED

    elif await db.is_banned(interaction.user.id):
        message = BLOCKED

    else:
        name = (interaction.data or {}).get("name")

        message = await db.unavailable(
            interaction.user.id,
            name
        ) if hasattr(db, "unavailable") else None

        if message is None:
            return True

    if interaction.response.is_done():
        await interaction.followup.send(
            message,
            ephemeral=True
        )

    else:
        await interaction.response.send_message(
            message,
            ephemeral=True
        )

    return False


class GuardedTree(app_commands.CommandTree):

    async def interaction_check(self, interaction):
        name = (interaction.data or {}).get("name")

        return await guard_interaction(
            interaction,
            self.client.db,
            owner_only=name == "mod"
        )


class BotBlocked(commands.CheckFailure):
    pass


async def prefix_check(ctx):

    if await ctx.bot.db.is_banned(ctx.author.id):
        raise BotBlocked(BLOCKED)

    if hasattr(ctx.bot.db, "unavailable"):
        message = await ctx.bot.db.unavailable(
            ctx.author.id,
            ctx.command.name
        )

        if message:
            raise BotBlocked(message)

    return True
