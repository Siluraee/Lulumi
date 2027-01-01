import discord
from discord import app_commands
from discord.ext import commands

from utils.permissions import OWNER_ID, guard_interaction
from utils.cooldowns import COOLDOWNS
from visuals import embed, safe, level_info


def timestamp(value, style="R"):
    return f"<t:{int(value)}:{style}>" if value else "Not recorded"


def expiry_text(value):
    return timestamp(value, "F") if value is not None else "Permanent"


def field(card, name, value, inline=True):
    card.add_field(name=name, value=str(value)[:1024], inline=inline)


def footer(card):
    card.set_footer(text="Private moderation panel · Owner access only")
    return card


class OwnerView(discord.ui.View):
    def __init__(self, db, timeout=120):
        super().__init__(timeout=timeout)
        self.db = db

    async def interaction_check(self, interaction):
        return await guard_interaction(
            interaction, self.db, owner_only=True
        )


class Confirmation(OwnerView):
    def __init__(self, db, operation, **values):
        super().__init__(db)
        self.operation = operation
        self.values = values
        self.completed = False

    @discord.ui.button(label="Confirm", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction, button):
        if not await guard_interaction(interaction, self.db, owner_only=True):
            return

        if self.completed:
            await interaction.response.send_message(
                "This confirmation has already been answered.",
                ephemeral=False
            )
            return

        self.completed = True
        await interaction.response.defer()
        v = self.values

        if self.operation == "ban":
            expiry = await self.db.ban_user(
                interaction.user.id, v["target"], v["reason"], v["minutes"]
            )

            card = embed(
                "୨୧  Bot access revoked",
                f"<@{v['target']}> can no longer use Lulumi."
            )
            field(card, "Reason", safe(v["reason"]), False)
            field(card, "Expires", expiry_text(expiry))

        elif self.operation == "unban":
            ok = await self.db.unban_user(
                interaction.user.id, v["target"], v["reason"]
            )
            card = embed(
                "୨୧  Access restored" if ok else "No active ban",
                f"<@{v['target']}>" + (
                    " can now use Lulumi." if ok else " has no active bot ban."
                )
            )

        elif self.operation == "reset":
            ok = await self.db.reset_cooldown(
                interaction.user.id, v["guild"], v["user"],
                v["target"], v["action"], v["reason"]
            )
            card = embed(
                "୨୧  Cooldown cleared" if ok else "No active cooldown",
                f"<@{v['user']}> → <@{v['target']}> · /{v['action']}"
            )

        else:
            card = embed("Unknown operation")

        await interaction.edit_original_response(
            embed=footer(card), view=None
        )
        self.stop()

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction, button):
        if self.completed:
            await interaction.response.send_message(
                "This confirmation has already been answered.",
                ephemeral=True
            )
            return

        self.completed = True
        await interaction.response.edit_message(
            embed=footer(embed("Cancelled")), view=None
        )
        self.stop()


class OwnerPages(OwnerView):
    def __init__(self, db, title, rows):
        super().__init__(db, timeout=180)
        self.title = title
        self.rows = rows
        self.index = 0
        self.pages = max(1, (len(rows) + 5) // 6)
        self.update_buttons()

    def update_buttons(self):
        self.previous.disabled = self.index <= 0
        self.next.disabled = self.index >= self.pages - 1

    def page(self):
        content = self.rows[self.index * 6:self.index * 6 + 6]

        card = embed(
            self.title,
            "\n\n".join(content) if content else "Nothing to display."
        )
        card.set_footer(
            text=f"Owner only · Page {self.index + 1}/{self.pages} "
                 f"· {len(self.rows)} records"
        )
        return card

    @discord.ui.button(label="Previous", style=discord.ButtonStyle.secondary)
    async def previous(self, interaction, button):
        self.index = max(0, self.index - 1)
        self.update_buttons()
        await interaction.response.edit_message(
            embed=self.page(), view=self
        )

    @discord.ui.button(label="Next", style=discord.ButtonStyle.secondary)
    async def next(self, interaction, button):
        self.index = min(self.pages - 1, self.index + 1)
        self.update_buttons()
        await interaction.response.edit_message(
            embed=self.page(), view=self
        )


class Moderation(
    commands.GroupCog,
    group_name="mod",
    group_description="Owner-only bot moderation"
):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db
        super().__init__()

    async def interaction_check(self, interaction):
        return await guard_interaction(
            interaction, self.db, owner_only=True
        )

    async def begin(self, interaction):
        if not await guard_interaction(interaction, self.db, owner_only=True):
            return False

        await interaction.response.defer(ephemeral=True)
        return True

    async def send(self, interaction, card):
        await interaction.followup.send(
            embed=footer(card), ephemeral=True
        )

    async def pages(self, interaction, title, rows):
        view = OwnerPages(self.db, title, rows)
        await interaction.followup.send(
            embed=view.page(), view=view, ephemeral=True
        )

    @app_commands.command(name="ban", description="Ban a user from this bot, not the server.")
    @app_commands.describe(
        minutes="Optional ban length in minutes. Omit for a permanent ban."
    )
    async def ban(
        self, interaction: discord.Interaction,
        user: discord.User, reason: str,
        minutes: app_commands.Range[int, 1, 525600] = None
    ):
        if not await guard_interaction(interaction, self.db, owner_only=True):
            return

        if user.id == OWNER_ID or user.bot:
            await interaction.response.send_message(
                "You cannot ban the owner or a bot account.",
                ephemeral=True
            )
            return

        reason = reason.strip()[:500]

        if not reason:
            await interaction.response.send_message(
                "Enter a reason.", ephemeral=True
            )
            return

        card = embed(
            "୨୧  Confirm bot ban",
            f"Revoke bot access for {user.mention}?"
        )
        field(card, "Reason", safe(reason), False)
        field(card, "Duration", f"{minutes:,} minutes" if minutes else "Permanent")
        field(card, "Scope", "All servers where Lulumi is installed")
        card.set_footer(text="Existing friendship data will be preserved.")

        await interaction.response.send_message(
            embed=card,
            view=Confirmation(
                self.db, "ban",
                target=user.id, reason=reason, minutes=minutes
            ),
            ephemeral=True
        )

    @app_commands.command(name="unban", description="Restore a user's access to the bot.")
    async def unban(
        self, interaction: discord.Interaction,
        user: discord.User, reason: str = "Access restored"
    ):
        if not await guard_interaction(interaction, self.db, owner_only=True):
            return

        if not await self.db.is_banned(user.id):
            await interaction.response.send_message(
                embed=footer(embed("No active ban", user.mention)),
                ephemeral=True
            )
            return

        card = embed(
            "୨୧  Restore bot access", f"Unban {user.mention}?"
        )
        field(card, "Reason", safe(reason[:500]), False)

        await interaction.response.send_message(
            embed=footer(card),
            view=Confirmation(
                self.db, "unban", target=user.id, reason=reason[:500]
            ),
            ephemeral=True
        )

    @app_commands.command(name="banlist", description="Browse all active bot-wide bans.")
    async def banlist(self, interaction: discord.Interaction):
        if not await self.begin(interaction):
            return

        rows = await self.db.ban_list(interaction.user.id)

        await self.pages(interaction, "୨୧  Active bot bans", [
            f"**<@{r['user_id']}>** · `{r['user_id']}`\n"
            f"{safe(r['reason'])[:250]}\n"
            f"Expires: {expiry_text(r['expires_at'])}"
            for r in rows
        ])

    @app_commands.command(name="insights", description="View bot-wide friendship and usage statistics.")
    async def insights(self, interaction: discord.Interaction):
        if not await self.begin(interaction):
            return

        s = await self.db.insights(interaction.user.id)
        card = embed(
            "୨୧  Bot insights",
            "All servers · Live database statistics"
        )

        for key, title in (
            ("registered_users", "Registered users"),
            ("active_friendships", "Active friendships"),
            ("archived_friendships", "Archived friendships"),
            ("interactions", "Interactions"),
            ("xp", "Total awarded XP"),
            ("memories", "Saved memories"),
            ("quotes", "Saved quotes"),
            ("active_users_today", "Active users today (UTC)"),
            ("bans", "Active bans")
        ):
            field(card, title, f"{s[key]:,}")

        popular = "\n".join(
            f"**/{safe(r['action'])}** — {r['amount']:,}"
            for r in s["actions"]
        )

        field(card, "Most popular actions", popular or "No actions yet", False)
        await self.send(interaction, card)

    @app_commands.command(name="user", description="Inspect a user's bot activity and status.")
    async def user(self, interaction: discord.Interaction, user: discord.User):
        if not await self.begin(interaction):
            return

        s = await self.db.inspect_user(interaction.user.id, user.id)

        card = embed(
            "୨୧  User inspection",
            f"{user.mention} · `{user.id}`"
        )
        card.set_thumbnail(url=user.display_avatar.url)

        field(card, "Bot status", "Banned" if s["banned"] else "Active")

        for key, label in (
            ("friends", "Active friendships"),
            ("interactions", "Actions performed"),
            ("xp", "XP personally earned"),
            ("memories", "Memories created"),
            ("quotes", "Quotes saved")
        ):
            field(card, label, f"{s[key]:,}")

        field(card, "First friendship", timestamp(s["first"], "D"))
        field(card, "Last recorded activity", timestamp(s["last"]))
        await self.send(interaction, card)

    @app_commands.command(name="friendship", description="Inspect two users' active friendship in this server.")
    async def friendship(
        self, interaction: discord.Interaction,
        first: discord.User, second: discord.User
    ):
        if not await self.begin(interaction):
            return

        if first.id == second.id:
            await self.send(interaction, embed("Choose two different users"))
            return

        r = await self.db.friendship(
            interaction.guild_id, first.id, second.id
        )

        if r is None:
            await self.send(
                interaction,
                embed("No active friendship", "No matching pair in this server.")
            )
            return

        level, title, fraction, current, goal = level_info(r["xp"])

        card = embed(
            "୨୧  Friendship inspection",
            f"{first.mention} & {second.mention}"
        )
        field(card, "Status", "Active")
        field(card, "Level", f"{level} · {title}")
        field(card, "Total XP", f"{r['xp']:,}")
        field(card, "Friends since", timestamp(r["started_at"], "D"))
        field(card, "Interactions", f"{r['interactions']:,}")
        field(card, "Memories", f"{r['memories']:,}")
        field(card, "Quotes", f"{r['quotes']:,}")

        field(
            card, "Next level",
            "Maximum level" if goal is None else
            f"{current:,}/{goal:,} XP · {fraction:.0%}",
            False
        )
        await self.send(interaction, card)

    @app_commands.command(name="cooldowns", description="Inspect a user's active cooldowns in this server.")
    async def cooldowns(
        self, interaction: discord.Interaction,
        user: discord.User, friend: discord.User = None
    ):
        if not await self.begin(interaction):
            return

        rows = await self.db.cooldown_list(
            interaction.user.id,
            user.id,
            interaction.guild_id,
            friend.id if friend else None
        )

        await self.pages(interaction, "୨୧  Active cooldowns", [
            f"**/{safe(r['action'])}** · "
            f"<@{user.id}> → <@{r['target_id']}>\n"
            f"Available {timestamp(r['ready_at'])}"
            for r in rows
        ])

    @app_commands.command(name="resetcooldown", description="Reset one exact action cooldown, without changing XP.")
    @app_commands.choices(
        action=[app_commands.Choice(name=k, value=k) for k in COOLDOWNS]
    )
    async def resetcooldown(
        self, interaction: discord.Interaction,
        user: discord.User, friend: discord.User,
        action: app_commands.Choice[str],
        reason: str = "Owner reset"
    ):
        if not await guard_interaction(interaction, self.db, owner_only=True):
            return

        if user.id == friend.id:
            await interaction.response.send_message(
                "Choose two different users.", ephemeral=True
            )
            return

        card = embed(
            "୨୧  Reset cooldown",
            f"{user.mention} → {friend.mention} · /{action.value}"
        )

        field(card, "Reason", safe(reason[:300]), False)
        field(
            card, "Effect",
            "Only this cooldown is cleared; XP and history stay unchanged.",
            False
        )

        await interaction.response.send_message(
            embed=footer(card),
            view=Confirmation(
                self.db, "reset",
                guild=interaction.guild_id,
                user=user.id,
                target=friend.id,
                action=action.value,
                reason=reason[:300]
            ),
            ephemeral=True
        )

    @app_commands.command(name="activity", description="View recent saved activity metadata across servers.")
    async def activity(self, interaction: discord.Interaction):
        if not await self.begin(interaction):
            return

        rows = await self.db.recent_activity(interaction.user.id)

        await self.pages(interaction, "୨୧  Recent activity", [
            f"**<@{r['user_id']}> · {safe(r['event'].replace('_', ' '))}**"
            + (f" · +{r['xp']} XP" if r["xp"] else "")
            + f"\n{timestamp(r['moment'])} · Server `{r['guild_id']}`"
            for r in rows
        ])

    @app_commands.command(name="audit", description="Browse bot moderation audit events.")
    async def audit(self, interaction: discord.Interaction):
        if not await self.begin(interaction):
            return

        rows = await self.db.audit_log(interaction.user.id, 100)

        await self.pages(interaction, "୨୧  Moderation audit log", [
            f"**{safe(r['action'])}**"
            + (f" · <@{r['target_id']}>" if r["target_id"] else "")
            + f"\n{safe(r['detail'])[:300]}\n"
            + f"{timestamp(r['created_at'])} · Owner `{r['moderator_id']}`"
            for r in rows
        ])

    @app_commands.command(name="database", description="Check the private database's schema and integrity.")
    async def database(self, interaction: discord.Interaction):
        if not await self.begin(interaction):
            return

        s = await self.db.database_health(interaction.user.id)
        ok = s["integrity"] == "ok" and s["foreign_keys_ok"]

        card = embed(
            "୨୧  Database inspection",
            "Healthy" if ok else "Integrity check requires attention"
        )

        field(card, "Database", f"SQLite · {s['journal'].upper()}")
        field(card, "Schema version", s["version"])
        field(card, "Integrity check", "Passed" if ok else "Failed")
        field(card, "Footprint (including WAL)", f"{s['bytes'] / 1024 / 1024:.2f} MB")
        field(card, "Friendship records", f"{s['friendships']:,}")
        field(card, "Interaction records", f"{s['interactions']:,}")
        field(card, "Last recorded backup", timestamp(s["last_backup"]), False)

        await self.send(interaction, card)

    @app_commands.command(name="backup", description="Save a private, consistent SQLite backup on the bot host.")
    @app_commands.checks.cooldown(1, 60, key=lambda i: i.user.id)
    async def backup(self, interaction: discord.Interaction):
        if not await self.begin(interaction):
            return

        name = await self.db.moderated_backup(interaction.user.id)

        card = embed(
            "୨୧  Database backup completed",
            f"Saved privately on the bot host.\n"
            f"`backups/{name}` (relative to the database's directory)."
        )
        await self.send(interaction, card)

    @app_commands.command(name="help", description="Display the private owner command directory.")
    async def help(self, interaction: discord.Interaction):
        if not await self.begin(interaction):
            return

        card = embed(
            "୨୧  Lulumi · Owner controls",
            f"Authorized owner: `{OWNER_ID}`"
        )

        field(
            card, "Moderation",
            "`/mod ban` · `/mod unban` · `/mod banlist`",
            False
        )
        field(
            card, "Analytics",
            "`/mod insights` · `/mod user` · `/mod friendship` · `/mod activity`",
            False
        )
        field(
            card, "Administration",
            "`/mod cooldowns` · `/mod resetcooldown` · `/mod audit` · "
            "`/mod database` · `/mod backup`",
            False
        )

        await self.send(interaction, card)


async def setup(bot):
    cog = Moderation(bot)
    cog.app_command.guild_only = True
    cog.app_command.default_permissions = discord.Permissions.none()
    await bot.add_cog(cog)
