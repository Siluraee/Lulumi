import time
from datetime import datetime, timezone

import discord
from discord import app_commands

from commands.actions import ACTIONS
from commands.moderation import OwnerPages
from utils.cooldowns import COOLDOWNS
from utils.permissions import guard_interaction
from visuals import LEVELS, embed, safe


ACTION_CHOICES = [
    app_commands.Choice(name=k, value=k)
    for k in ACTIONS
]

PUBLIC_NAMES = sorted(set(ACTIONS) | {
    "friend",
    "friend_accept",
    "friend_decline",
    "friends",
    "friendship",
    "unfriend",
    "anniversary",
    "memory",
    "quote",
    "help"
})

COMMAND_CHOICES = [
    app_commands.Choice(name=k, value=k)
    for k in PUBLIC_NAMES
]


class XPConfirm(discord.ui.View):

    def __init__(self, db, values, description):
        super().__init__(timeout=120)

        self.db = db
        self.values = values
        self.description = description
        self.done = False

    async def interaction_check(self, interaction):
        return await guard_interaction(
            interaction,
            self.db,
            owner_only=True
        )

    @discord.ui.button(
        label="Confirm",
        style=discord.ButtonStyle.danger
    )
    async def confirm(self, interaction, button):

        if self.done:
            await interaction.response.send_message(
                "Already answered.",
                ephemeral=False
            )
            return

        self.done = True

        await interaction.response.defer()

        result = await self.db.adjust_friendship(
            interaction.user.id,
            **self.values
        )

        if result is None:
            card = embed(
                "Friendship changed",
                "Nothing was changed. Run the command again."
            )

        else:
            before, after = result
            operation = self.values["operation"]

            if operation == "date":
                before = f"<t:{before}:D>"
                after = f"<t:{after}:D>"

            elif operation != "restore":
                before = f"{before:,} XP"
                after = f"{after:,} XP"

            card = embed(
                "୨୧  Friendship updated",
                self.description
            )

            card.add_field(
                name="Before",
                value=str(before)
            )

            card.add_field(
                name="After",
                value=str(after)
            )

            card.set_footer(
                text="Owner only · Recorded in audit log"
            )

        await interaction.edit_original_response(
            embed=card,
            view=None
        )

        self.stop()

    @discord.ui.button(
        label="Cancel",
        style=discord.ButtonStyle.secondary
    )
    async def cancel(self, interaction, button):

        if self.done:
            await interaction.response.send_message(
                "Already answered.",
                ephemeral=False
            )
            return

        self.done = True

        await interaction.response.edit_message(
            embed=embed("Cancelled"),
            view=None
        )

        self.stop()


async def setup(bot):

    group = bot.tree.get_command("mod")

    if not isinstance(group, app_commands.Group):
        raise RuntimeError(
            "Load commands.moderation before owner_controls"
        )

    db = bot.db
    started = time.monotonic()

    settings = app_commands.Group(
        name="settings",
        description="Extra owner controls"
    )

    group.add_command(settings)

    async def private(interaction, title, body):
        await interaction.followup.send(
            embed=embed(title, body),
            ephemeral=False
        )

    async def begin(interaction):

        if not await guard_interaction(
            interaction, db, owner_only=True
        ):
            return False

        await interaction.response.defer(ephemeral=False)

        return True

    async def pair(
        interaction, first, second,
        operation, value, reason
    ):
        if not await begin(interaction):
            return

        if first.id == second.id or first.bot or second.bot:
            await private(
                interaction,
                "Choose two different people",
                "Bot accounts are not supported."
            )
            return

        row = await db.friendship(
            interaction.guild_id,
            first.id,
            second.id
        )

        if operation == "restore":
            fid = None if row else await db.archived_id(
                interaction.user.id,
                interaction.guild_id,
                first.id,
                second.id
            )

        else:
            fid = row["id"] if row else None

        if fid is None:
            await private(
                interaction,
                "No matching friendship",
                "A matching active or archived friendship is required."
            )
            return

        text = f"{first.mention} & {second.mention}"

        card = embed(
            "୨୧  Confirm friendship adjustment",
            text
        )

        card.add_field(
            name="Operation",
            value=operation.capitalize()
        )

        card.add_field(
            name="Value",
            value=(
                f"<t:{value}:D>"
                if operation == "date"
                else "Restore latest archive"
                if operation == "restore"
                else f"{value:,} XP"
            )
        )

        if row:
            card.add_field(
                name="Current XP",
                value=f"{row['xp']:,}"
            )

        card.add_field(
            name="Reason",
            value=safe(reason[:300]),
            inline=False
        )

        values = dict(
            guild=interaction.guild_id,
            first=first.id,
            second=second.id,
            expected_id=fid,
            operation=operation,
            value=value,
            reason=reason
        )

        await interaction.followup.send(
            embed=card,
            view=XPConfirm(db, values, text),
            ephemeral=False
        )

    # FRIENDSHIP ADMINISTRATION

    @group.command(
        name="addxp",
        description="Add XP to an existing friendship."
    )
    async def addxp(
        i: discord.Interaction,
        first: discord.Member,
        second: discord.Member,
        amount: app_commands.Range[int, 1, 1000000],
        reason: str = "Owner adjustment"
    ):
        await pair(
            i, first, second, "add", amount, reason
        )

    @group.command(
        name="removexp",
        description="Remove XP from an existing friendship."
    )
    async def removexp(
        i: discord.Interaction,
        first: discord.Member,
        second: discord.Member,
        amount: app_commands.Range[int, 1, 1000000],
        reason: str = "Owner adjustment"
    ):
        await pair(
            i, first, second, "remove", amount, reason
        )

    @group.command(
        name="setxp",
        description="Set an existing friendship's exact XP."
    )
    async def setxp(
        i: discord.Interaction,
        first: discord.Member,
        second: discord.Member,
        amount: app_commands.Range[int, 0, 1000000],
        reason: str = "Owner adjustment"
    ):
        await pair(
            i, first, second, "set", amount, reason
        )

    @group.command(
        name="setlevel",
        description="Set XP to the start of a friendship level."
    )
    async def setlevel(
        i: discord.Interaction,
        first: discord.Member,
        second: discord.Member,
        level: app_commands.Range[int, 1, 10],
        reason: str = "Owner adjustment"
    ):
        await pair(
            i, first, second,
            "set", LEVELS[level - 1][0], reason
        )

    @group.command(
        name="setdate",
        description="Change the friendship start date (YYYY-MM-DD, UTC)."
    )
    async def setdate(
        i: discord.Interaction,
        first: discord.Member,
        second: discord.Member,
        date: str,
        reason: str = "Owner adjustment"
    ):
        try:
            timestamp = int(
                datetime.strptime(
                    date, "%Y-%m-%d"
                ).replace(
                    tzinfo=timezone.utc
                ).timestamp()
            )

            if not 0 <= timestamp <= time.time():
                raise ValueError

        except ValueError:
            if await begin(i):
                await private(
                    i,
                    "Invalid date",
                    "Use YYYY-MM-DD, between 1970 and today."
                )
            return

        await pair(
            i, first, second,
            "date", timestamp, reason
        )

    @group.command(
        name="resetfriendship",
        description="Reset XP to zero, retaining all memories and history."
    )
    async def resetfriendship(
        i: discord.Interaction,
        first: discord.Member,
        second: discord.Member,
        reason: str = "Owner reset"
    ):
        await pair(
            i, first, second, "reset", 0, reason
        )

    @group.command(
        name="restorefriendship",
        description="Restore the most recent archived friendship."
    )
    async def restorefriendship(
        i: discord.Interaction,
        first: discord.Member,
        second: discord.Member,
        reason: str = "Owner restoration"
    ):
        await pair(
            i, first, second, "restore", 0, reason
        )

    # GENERAL BOT ADMINISTRATION

    @group.command(
        name="maintenance",
        description="Turn bot-wide maintenance on or off."
    )
    async def maintenance(
        i: discord.Interaction,
        enabled: bool,
        reason: str = "Maintenance"
    ):
        if not await begin(i):
            return

        await db.set_setting(
            i.user.id,
            "maintenance",
            enabled,
            reason
        )

        await private(
            i,
            "୨୧  Maintenance mode",
            "Enabled. Owner commands still work."
            if enabled
            else "Disabled. Lulumi is back!"
        )

    @group.command(
        name="disable",
        description="Disable a regular command across all servers."
    )
    @app_commands.choices(command=COMMAND_CHOICES)
    async def disable(
        i: discord.Interaction,
        command: app_commands.Choice[str],
        reason: str = "Owner setting"
    ):
        if not await begin(i):
            return

        await db.set_setting(
            i.user.id,
            "disabled:" + command.value,
            True,
            reason
        )

        await private(
            i,
            "୨୧  Command disabled",
            f"/{command.value} is disabled globally."
        )

    @group.command(
        name="enable",
        description="Re-enable a regular command across all servers."
    )
    @app_commands.choices(command=COMMAND_CHOICES)
    async def enable(
        i: discord.Interaction,
        command: app_commands.Choice[str],
        reason: str = "Owner setting"
    ):
        if not await begin(i):
            return

        await db.set_setting(
            i.user.id,
            "disabled:" + command.value,
            False,
            reason
        )

        await private(
            i,
            "୨୧  Command enabled",
            f"/{command.value} is available again."
        )

    @group.command(
        name="multiplier",
        description="Start a temporary global XP event; 1 cancels the event."
    )
    async def multiplier(
        i: discord.Interaction,
        amount: app_commands.Range[int, 1, 10],
        hours: app_commands.Range[int, 1, 168] = 24
    ):
        if not await begin(i):
            return

        until = (
            int(time.time()) + hours * 3600
            if amount > 1 else 0
        )

        await db.set_setting(
            i.user.id,
            "multiplier",
            {
                "amount": amount,
                "until": until
            },
            "XP event"
        )

        await private(
            i,
            "୨୧  Friendship XP event",
            f"{amount}× XP until <t:{until}:F>. "
            "The daily cap still applies."
            if amount > 1
            else "XP event ended."
        )

    # EXTRA SETTINGS

    @settings.command(
        name="cooldown",
        description="Set an action's future cooldown in minutes."
    )
    @app_commands.choices(action=ACTION_CHOICES)
    async def cooldown(
        i: discord.Interaction,
        action: app_commands.Choice[str],
        minutes: app_commands.Range[int, 1, 1440]
    ):
        if not await begin(i):
            return

        await db.set_setting(
            i.user.id,
            "cooldown:" + action.value,
            minutes * 60,
            "Cooldown update"
        )

        await private(
            i,
            "୨୧  Cooldown updated",
            f"/{action.value}: {minutes} minutes. "
            "Existing timers are unchanged."
        )

    @settings.command(
        name="reward",
        description="Set an action's base XP reward."
    )
    @app_commands.choices(action=ACTION_CHOICES)
    async def reward(
        i: discord.Interaction,
        action: app_commands.Choice[str],
        xp: app_commands.Range[int, 0, 250]
    ):
        if not await begin(i):
            return

        await db.set_setting(
            i.user.id,
            "reward:" + action.value,
            xp,
            "Reward update"
        )

        await private(
            i,
            "୨୧  Reward updated",
            f"/{action.value}: {xp} base XP per action."
        )

    @settings.command(
        name="show",
        description="View current global settings, rewards and cooldowns."
    )
    async def show(i: discord.Interaction):
        if not await begin(i):
            return

        s = await db.settings(i.user.id)

        event = s.get("multiplier", {})

        multiplier = (
            event.get("amount", 1)
            if event.get("until", 0) > time.time()
            else 1
        )

        disabled = [
            k for k in PUBLIC_NAMES
            if s.get("disabled:" + k)
        ]

        text = (
            f"Maintenance: {'On' if s.get('maintenance') else 'Off'}\n"
            f"XP multiplier: {multiplier}×\n"
            f"Disabled: {', '.join('/' + k for k in disabled) or 'None'}\n\n"
            + "\n".join(
                f"/{k}: {s.get('reward:' + k, ACTIONS[k][0])} XP · "
                f"{s.get('cooldown:' + k, COOLDOWNS[k]) // 60} min"
                for k in ACTIONS
            )
        )

        await private(
            i,
            "୨୧  Global settings",
            text
        )

    # SERVER ANALYTICS

    @settings.command(
        name="servers",
        description="Browse servers currently using Lulumi."
    )
    async def servers(i: discord.Interaction):
        if not await begin(i):
            return

        rows = [
            f"**{safe(g.name)[:200]}**\n"
            f"ID: `{g.id}` · {g.member_count or 0:,} members"
            for g in sorted(
                bot.guilds,
                key=lambda g: g.name.lower()
            )
        ]

        view = OwnerPages(
            db,
            "୨୧  Lulumi's servers",
            rows
        )

        await i.followup.send(
            embed=view.page(),
            view=view,
            ephemeral=False
        )

    @settings.command(
        name="serverinfo",
        description="View friendship statistics for a server."
    )
    async def serverinfo(
        i: discord.Interaction,
        server_id: str = None
    ):
        if not await begin(i):
            return

        try:
            guild_id = (
                int(server_id)
                if server_id
                else i.guild_id
            )

            if guild_id is None or not 0 < guild_id < 2**63:
                raise ValueError

        except ValueError:
            await private(
                i,
                "Invalid server ID",
                "Use a numeric Discord server ID."
            )
            return

        guild = bot.get_guild(guild_id)

        if not guild:
            await private(
                i,
                "Server not found",
                "Lulumi is not currently in that server."
            )
            return

        stats = await db.server_stats(
            i.user.id,
            guild_id
        )

        card = embed(
            "୨୧  Server insights",
            f"{safe(guild.name)} · `{guild.id}`"
        )

        for title, count in stats.items():
            card.add_field(
                name=title,
                value=f"{count:,}"
            )

        await i.followup.send(
            embed=card,
            ephemeral=False
        )

    # BOT PRESENCE AND HEALTH

    @settings.command(
        name="status",
        description="Set Lulumi's persistent playing status."
    )
    async def status(
        i: discord.Interaction,
        text: str
    ):
        if not await begin(i):
            return

        text = text.strip()[:100]

        if not text:
            await private(
                i,
                "Enter a status",
                "Status text cannot be empty."
            )
            return

        await db.set_setting(
            i.user.id,
            "presence",
            text,
            "Presence update"
        )

        await bot.change_presence(
            activity=discord.Game(name=text)
        )

        await private(
            i,
            "୨୧  Status updated",
            safe(text)
        )

    @settings.command(
        name="health",
        description="Check uptime, latency and database integrity."
    )
    async def health(i: discord.Interaction):
        if not await begin(i):
            return

        info = await db.database_health(i.user.id)

        healthy = (
            info["integrity"] == "ok"
            and info["foreign_keys_ok"]
        )

        uptime = int(time.monotonic() - started)

        await private(
            i,
            "୨୧  Lulumi health",
            f"Uptime: {uptime // 3600}h {(uptime % 3600) // 60}m\n"
            f"Latency: {bot.latency * 1000:.0f} ms\n"
            f"Servers: {len(bot.guilds):,}\n"
            f"Database: {'Healthy' if healthy else 'Check required'}"
        )

    @settings.command(
        name="help",
        description="Show the new owner commands."
    )
    async def help_settings(i: discord.Interaction):
        if not await begin(i):
            return

        await private(
            i,
            "୨୧  Extended owner controls",
            "`/mod addxp` · `/mod removexp` · `/mod setxp` · `/mod setlevel`\n"
            "`/mod setdate` · `/mod resetfriendship` · `/mod restorefriendship`\n"
            "`/mod maintenance` · `/mod disable` · `/mod enable` · `/mod multiplier`\n"
            "`/mod settings cooldown` · `/mod settings reward` · `/mod settings show`\n"
            "`/mod settings servers` · `/mod settings serverinfo` · "
            "`/mod settings status` · `/mod settings health`"
        )
