from datetime import datetime, timezone
import time

import discord
from discord import app_commands
from discord.ext import commands

from commands.common import reject_target
from utils.permissions import guard_interaction
from visuals import duration, embed, friendship_image, level_info


def resolution(result, requester, recipient):
    if result is None:
        return embed(
            "No pending request",
            "This request has expired or already been answered."
        )

    if result.get("blocked"):
        return embed(
            "Friendship request unavailable",
            "A participant is restricted from using the bot."
        )

    if result.get("declined"):
        return embed(
            "Friendship request declined",
            "No friendship was created."
        )

    if result.get("already"):
        return embed(
            "Already friends",
            "Your friendship already exists."
        )

    card = embed(
        "୨୧  A new friendship has blossomed!",
        f"{requester.mention} and {recipient.mention} are now friends. ♡"
    )

    card.add_field(
        name="Friends since",
        value=f"<t:{result['started_at']}:D>"
    )

    card.add_field(
        name="Friendship level",
        value="1 · Little Strangers"
    )

    card.set_footer(
        text="Your friendship clock starts now."
    )

    return card


class RequestView(discord.ui.View):

    def __init__(self, db, guild, requester, recipient):
        super().__init__(timeout=600)
        self.db = db
        self.guild = guild
        self.requester = requester
        self.recipient = recipient

    async def interaction_check(self, interaction):
        if interaction.user.id != self.recipient.id:
            await interaction.response.send_message(
                "Only the recipient can answer this request.",
                ephemeral=True
            )
            return False

        return await guard_interaction(
            interaction, self.db
        )

    async def decide(self, interaction, accept):
        result = await self.db.resolve_request(
            self.guild,
            self.requester.id,
            self.recipient.id,
            accept
        )

        await interaction.response.edit_message(
            embed=resolution(
                result, self.requester, self.recipient
            ),
            view=None
        )

        self.stop()

    @discord.ui.button(
        label="Accept",
        emoji="🤍",
        style=discord.ButtonStyle.success
    )
    async def accept(self, interaction, button):
        await self.decide(interaction, True)

    @discord.ui.button(
        label="Decline",
        style=discord.ButtonStyle.secondary
    )
    async def decline(self, interaction, button):
        await self.decide(interaction, False)


class ArchiveView(discord.ui.View):

    def __init__(self, db, guild, owner, target, fid):
        super().__init__(timeout=90)

        self.db = db
        self.guild = guild
        self.owner = owner
        self.target = target
        self.fid = fid
        self.completed = False

    async def interaction_check(self, interaction):
        if interaction.user.id != self.owner:
            await interaction.response.send_message(
                "Only the person who requested this can respond.",
                ephemeral=True
            )
            return False

        return await guard_interaction(
            interaction, self.db
        )

    @discord.ui.button(
        label="Yes, unfriend",
        style=discord.ButtonStyle.danger
    )
    async def confirm(self, interaction, button):

        if self.completed:
            await interaction.response.send_message(
                "This request has already been answered.",
                ephemeral=True
            )
            return

        self.completed = True

        await interaction.response.defer()

        ok = await self.db.archive(
            self.guild,
            self.owner,
            self.target,
            self.fid
        )

        if ok:
            card = embed(
                "୨୧  Friendship ended :(",
                f"<@{self.owner}> and <@{self.target}> "
                "are no longer registered friends.\n\n"
                "Your little memories will remain archived."
            )

            card.set_footer(
                text="Thank you for the memories. ♡"
            )

        else:
            card = embed(
                "No active friendship",
                "This friendship may have already ended."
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

        if self.completed:
            await interaction.response.send_message(
                "This request has already been answered.",
                ephemeral=True
            )
            return

        self.completed = True

        card = embed(
            "୨୧  Friendship saved! ♡",
            "Your friendship will continue growing together."
        )

        await interaction.response.edit_message(
            embed=card,
            view=None
        )

        self.stop()


class FriendList(discord.ui.View):

    def __init__(self, owner, rows):
        super().__init__(timeout=180)

        self.owner = owner
        self.rows = rows
        self.index = 0

        self.update_buttons()

    def update_buttons(self):
        self.previous.disabled = self.index == 0

        self.next.disabled = (
            (self.index + 1) * 10 >= len(self.rows)
        )

    def make_embed(self):
        lines = []

        for r in self.rows[
            self.index * 10:self.index * 10 + 10
        ]:
            other = (
                r["user_b"]
                if r["user_a"] == self.owner
                else r["user_a"]
            )

            level, title, *_ = level_info(r["xp"])

            lines.append(
                f"<@{other}> — Level {level} · {title}\n"
                f"{duration(r['started_at'], time.time())} · "
                f"{r['xp']:,} total XP"
            )

        card = embed(
            "୨୧  Your little circle",
            "\n\n".join(lines)
        )

        card.set_footer(
            text=f"{len(self.rows)} friends  •  "
                 f"Page {self.index + 1}/"
                 f"{(len(self.rows) + 9) // 10}"
        )

        return card

    async def interaction_check(self, interaction):
        if interaction.user.id != self.owner:
            await interaction.response.send_message(
                "Only the person who opened this list can navigate it.",
                ephemeral=True
            )
            return False

        return await guard_interaction(
            interaction, interaction.client.db
        )

    @discord.ui.button(
        label="Previous",
        style=discord.ButtonStyle.secondary
    )
    async def previous(self, interaction, button):
        self.index = max(0, self.index - 1)

        self.update_buttons()

        await interaction.response.edit_message(
            embed=self.make_embed(),
            view=self
        )

    @discord.ui.button(
        label="Next",
        style=discord.ButtonStyle.secondary
    )
    async def next(self, interaction, button):
        self.index = min(
            (len(self.rows) - 1) // 10,
            self.index + 1
        )

        self.update_buttons()

        await interaction.response.edit_message(
            embed=self.make_embed(),
            view=self
        )


class Friendship(commands.Cog):

    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db

    @app_commands.command(
        name="friend",
        description="Send someone a friendship request."
    )
    @app_commands.guild_only()
    async def friend(
        self,
        interaction: discord.Interaction,
        user: discord.Member
    ):
        if await reject_target(
            interaction, user, block_target=True
        ):
            return

        status = await self.db.request(
            interaction.guild_id,
            interaction.user.id,
            user.id
        )

        messages = {
            "blocked": (
                "Friendship requests are unavailable for this pair."
            ),
            "pending": (
                "Your request is already pending. ♡"
            ),
            "friends": (
                "You are already friends! Try /friendship. ♡"
            ),
            "incoming": (
                "They already sent you a request. Use /friend_accept."
            )
        }

        if status in messages:
            await interaction.response.send_message(
                messages[status],
                ephemeral=False
            )
            return

        card = embed(
            "୨୧  Let's make memories together!",
            f"{user.mention}, {interaction.user.mention} "
            "would like to become your friend."
        )

        card.set_footer(
            text="Accept or decline • Request lasts 24 hours"
        )

        view = RequestView(
            self.db,
            interaction.guild_id,
            interaction.user,
            user
        )

        await interaction.response.send_message(
            content=user.mention,
            embed=card,
            view=view,
            ephemeral=False,
            allowed_mentions=discord.AllowedMentions(
                users=[user],
                roles=False,
                everyone=False,
                replied_user=False
            )
        )

    @app_commands.command(
        name="friend_accept",
        description="Accept a pending friendship request."
    )
    @app_commands.guild_only()
    async def friend_accept(
        self,
        interaction: discord.Interaction,
        user: discord.Member
    ):
        if await reject_target(
            interaction, user, block_target=True
        ):
            return

        result = await self.db.resolve_request(
            interaction.guild_id,
            user.id,
            interaction.user.id,
            True
        )

        await interaction.response.send_message(
            embed=resolution(
                result, user, interaction.user
            ),
            ephemeral=False
        )

    @app_commands.command(
        name="friend_decline",
        description="Decline a pending friendship request."
    )
    @app_commands.guild_only()
    async def friend_decline(
        self,
        interaction: discord.Interaction,
        user: discord.Member
    ):
        if await reject_target(interaction, user):
            return

        result = await self.db.resolve_request(
            interaction.guild_id,
            user.id,
            interaction.user.id,
            False
        )

        await interaction.response.send_message(
            embed=resolution(
                result, user, interaction.user
            ),
            ephemeral=False
        )

    @app_commands.command(
        name="friendship",
        description="Show your shared friendship card and progress."
    )
    @app_commands.guild_only()
    async def friendship(
        self,
        interaction: discord.Interaction,
        user: discord.Member
    ):
        if await reject_target(interaction, user):
            return

        await interaction.response.defer(
            ephemeral=False
        )

        row = await self.db.friendship(
            interaction.guild_id,
            interaction.user.id,
            user.id
        )

        if not row:
            await interaction.followup.send(
                "You aren't friends yet. Use /friend first. ♡",
                ephemeral=False
            )
            return

        file = await friendship_image(
            interaction.user,
            user,
            row["xp"]
        )

        level, title, *_ = level_info(row["xp"])

        card = embed(
            "୨୧  Our little friendship",
            f"{interaction.user.mention} & {user.mention}"
        )

        card.add_field(
            name="Friends since",
            value=f"<t:{row['started_at']}:D>"
        )

        card.add_field(
            name="Friendship length",
            value=duration(
                row["started_at"], time.time()
            )
        )

        card.add_field(
            name="Total XP",
            value=f"{row['xp']:,}"
        )

        card.add_field(
            name="Interactions",
            value=f"{row['interactions']:,}"
        )

        card.add_field(
            name="Memories",
            value=f"{row['memories']:,}"
        )

        card.add_field(
            name="Quotes",
            value=f"{row['quotes']:,}"
        )

        card.set_image(
            url="attachment://friendship.png"
        )

        card.set_footer(
            text=f"Level {level} · {title}"
        )

        await interaction.followup.send(
            embed=card,
            file=file,
            ephemeral=False
        )

    @app_commands.command(
        name="friends",
        description="See your current registered friends."
    )
    @app_commands.guild_only()
    async def friends(
        self,
        interaction: discord.Interaction
    ):
        rows = await self.db.friends(
            interaction.guild_id,
            interaction.user.id
        )

        if not rows:
            await interaction.response.send_message(
                embed=embed(
                    "Your little circle",
                    "No friends yet. Try /friend. ♡"
                ),
                ephemeral=False
            )
            return

        view = FriendList(
            interaction.user.id,
            rows
        )

        await interaction.response.send_message(
            embed=view.make_embed(),
            view=view,
            ephemeral=False
        )

    @app_commands.command(
        name="unfriend",
        description="End a friendship with confirmation."
    )
    @app_commands.guild_only()
    async def unfriend(
        self,
        interaction: discord.Interaction,
        user: discord.Member
    ):
        if await reject_target(interaction, user):
            return

        row = await self.db.friendship(
            interaction.guild_id,
            interaction.user.id,
            user.id
        )

        if not row:
            await interaction.response.send_message(
                embed=embed(
                    "No active friendship :(",
                    "You don't have an active friendship "
                    "with this person."
                ),
                ephemeral=False
            )
            return

        card = embed(
            "୨୧  Are you sure? :(",
            f"Are you sure you want to end your friendship "
            f"with {user.mention}?\n\n"
            "Your little memories will be archived, "
            "but your friendship progression will end."
        )

        card.set_footer(
            text="Some friendships are worth another chance. ♡"
        )

        view = ArchiveView(
            self.db,
            interaction.guild_id,
            interaction.user.id,
            user.id,
            row["id"]
        )

        await interaction.response.send_message(
            embed=card,
            view=view,
            ephemeral=False
        )

    @app_commands.command(
        name="anniversary",
        description="See your next friendship anniversary."
    )
    @app_commands.guild_only()
    async def anniversary(
        self,
        interaction: discord.Interaction,
        user: discord.Member
    ):
        if await reject_target(interaction, user):
            return

        row = await self.db.friendship(
            interaction.guild_id,
            interaction.user.id,
            user.id
        )

        if not row:
            await interaction.response.send_message(
                "Become friends first. ♡",
                ephemeral=False
            )
            return

        start = datetime.fromtimestamp(
            row["started_at"],
            timezone.utc
        )

        now = datetime.now(timezone.utc)

        year = max(
            start.year + 1,
            now.year
        )

        def for_year(y):
            try:
                return start.replace(year=y)
            except ValueError:
                return start.replace(year=y, day=28)

        upcoming = for_year(year)

        if upcoming <= now:
            upcoming = for_year(year + 1)

        card = embed(
            "୨୧  A day worth celebrating",
            f"{interaction.user.mention} & {user.mention}"
        )

        card.add_field(
            name="Friends since",
            value=f"<t:{row['started_at']}:D>"
        )

        card.add_field(
            name="Next anniversary",
            value=(
                f"<t:{int(upcoming.timestamp())}:D>\n"
                f"<t:{int(upcoming.timestamp())}:R>"
            )
        )

        await interaction.response.send_message(
            embed=card,
            ephemeral=False
        )


async def setup(bot):
    await bot.add_cog(Friendship(bot))
