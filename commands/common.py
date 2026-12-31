import io
import random
import discord

from visuals import embed, safe
from utils.permissions import guard_interaction


async def reject_target(
    interaction, user, block_target=False
):
    if interaction.guild_id is None:
        await interaction.response.send_message(
            "Use this command in a server.",
            ephemeral=True,
        )
        return True

    if user.id == interaction.user.id or user.bot:
        await interaction.response.send_message(
            "Choose another human member. ♡",
            ephemeral=True,
        )
        return True

    if block_target and await interaction.client.db.is_banned(
        user.id
    ):
        await interaction.response.send_message(
            "This person cannot receive new friendship actions right now.",
            ephemeral=True,
        )
        return True

    return False


def entry_page(kind, row, guild, page, total):
    if kind == "memories":
        card = embed(
            "୨୧  " + safe(row["title"])[:245],
            safe(row["body"])[:4096],
        )

        if row["memory_date"]:
            card.add_field(
                name="Memory date",
                value=row["memory_date"],
            )

        card.add_field(
            name="Saved by",
            value=f"<@{row['creator_id']}>",
        )

        files = []

        if row["image"]:
            files = [
                discord.File(
                    io.BytesIO(row["image"]),
                    filename="memory.jpg",
                )
            ]

            card.set_image(url="attachment://memory.jpg")

    else:
        content = safe(row["content"])

        card = embed(
            "୨୧  A little moment worth keeping",
            content
            if len(content) <= 4096
            else content[:3900] + "\n\n(Full quote attached.)",
        )

        card.add_field(
            name="Said by",
            value=f"<@{row['author_id']}>",
        )

        card.add_field(
            name="Originally sent",
            value=f"<t:{row['quoted_at']}:D>",
        )

        card.add_field(
            name="Original message",
            value=(
                f"[Jump to message]"
                f"(https://discord.com/channels/"
                f"{guild}/{row['channel_id']}/{row['message_id']})"
            ),
            inline=False,
        )

        files = []

        if len(content) > 4096:
            files = [
                discord.File(
                    io.BytesIO(row["content"].encode("utf-8")),
                    filename="quote.txt",
                )
            ]

    card.set_footer(
        text=(
            f"{'Memory' if kind == 'memories' else 'Quote'} "
            f"#{row['id']}  •  Page {page + 1}/{total}"
        )
    )

    return card, files


class BookView(discord.ui.View):
    def __init__(
        self,
        db,
        guild,
        owner,
        target,
        kind,
        ids,
        index=0,
        archived=False,
    ):
        super().__init__(timeout=180)

        self.db = db
        self.guild = guild
        self.owner = owner
        self.target = target
        self.kind = kind
        self.ids = ids
        self.index = index
        self.archived = archived

        self._buttons()

    def _buttons(self):
        self.previous.disabled = self.index <= 0

        self.next.disabled = (
            self.index >= len(self.ids) - 1
        )

    async def interaction_check(self, interaction):
        if interaction.user.id != self.owner:
            await interaction.response.send_message(
                "This is someone else's book.",
                ephemeral=True,
            )

            return False

        return await guard_interaction(
            interaction,
            self.db,
        )

    async def change(self, interaction, direction):
        self.index = max(
            0,
            min(
                len(self.ids) - 1,
                self.index + direction,
            ),
        )

        kind, entry_id = (
            self.ids[self.index]
            if self.kind == "combined"
            else (self.kind, self.ids[self.index])
        )

        row = await self.db.book_entry(
            self.guild,
            self.owner,
            self.target,
            kind,
            entry_id,
            self.archived,
        )

        if row is None:
            await interaction.response.edit_message(
                content=(
                    "This entry is no longer available. "
                    "Reopen your book."
                ),
                embed=None,
                attachments=[],
                view=None,
            )

            self.stop()
            return

        card, files = entry_page(
            kind,
            row,
            self.guild,
            self.index,
            len(self.ids),
        )

        self._buttons()

        await interaction.response.edit_message(
            embed=card,
            attachments=files,
            view=self,
        )

    @discord.ui.button(
        label="Previous",
        style=discord.ButtonStyle.secondary,
        emoji="◀️",
    )
    async def previous(self, interaction, button):
        await self.change(interaction, -1)

    @discord.ui.button(
        label="Next",
        style=discord.ButtonStyle.secondary,
        emoji="▶️",
    )
    async def next(self, interaction, button):
        await self.change(interaction, 1)


async def open_book(
    interaction,
    db,
    user,
    kind,
    search=None,
    random_page=False,
    archived=False,
):
    if await reject_target(interaction, user):
        return

    await interaction.response.defer(ephemeral=True)

    ids = await db.book_ids(
        interaction.guild_id,
        interaction.user.id,
        user.id,
        kind,
        search,
        archived,
    )

    if ids is None:
        await interaction.followup.send(
            "No archived friendship found."
            if archived
            else "You need to become friends first. Use /friend. ♡",
            ephemeral=True,
        )

        return

    if not ids:
        await interaction.followup.send(
            "Nothing in this book yet."
            if not search
            else "No matching entries.",
            ephemeral=True,
        )

        return

    index = random.randrange(len(ids)) if random_page else 0

    entry_kind, entry_id = (
        ids[index]
        if kind == "combined"
        else (kind, ids[index])
    )

    row = await db.book_entry(
        interaction.guild_id,
        interaction.user.id,
        user.id,
        entry_kind,
        entry_id,
        archived,
    )

    if not row:
        await interaction.followup.send(
            "This entry is no longer available. Reopen the book.",
            ephemeral=True,
        )

        return

    card, files = entry_page(
        entry_kind,
        row,
        interaction.guild_id,
        index,
        len(ids),
    )

    view = BookView(
        db,
        interaction.guild_id,
        interaction.user.id,
        user.id,
        kind,
        ids,
        index,
        archived,
    )

    await interaction.followup.send(
        embed=card,
        files=files,
        view=view,
        ephemeral=True,
    )
