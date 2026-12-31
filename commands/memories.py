import asyncio
import io
from datetime import date
import warnings

import discord
from discord import app_commands
from discord.ext import commands
from PIL import Image, ImageOps

from commands.common import reject_target, open_book
from visuals import embed, safe
from utils.permissions import guard_interaction

MAX_IMAGE_BYTES = 5 * 1024 * 1024


def make_jpeg(data):
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)

        with Image.open(io.BytesIO(data)) as pic:
            if pic.width * pic.height > 25_000_000:
                raise ValueError("Too many pixels")

            img = ImageOps.exif_transpose(pic).convert("RGB")
            img.thumbnail((1400, 1400))

            out = io.BytesIO()
            img.save(out, format="JPEG", quality=88, optimize=True)
            return out.getvalue()


class MemoryModal(discord.ui.Modal):
    def __init__(self, db, friend_id=None, image=None, entry_id=None, existing=None):
        super().__init__(
            title="Write a little memory" if entry_id is None else "Edit your memory"
        )

        self.db = db
        self.friend_id = friend_id
        self.image = image
        self.entry_id = entry_id

        self.heading = discord.ui.TextInput(
            label="Title",
            max_length=100,
            placeholder="Our late-night conversations"
        )
        self.body = discord.ui.TextInput(
            label="Memory",
            style=discord.TextStyle.paragraph,
            max_length=1800,
            placeholder="Something worth remembering..."
        )
        self.when = discord.ui.TextInput(
            label="Date (YYYY-MM-DD, optional)",
            required=False,
            max_length=10
        )

        if existing:
            self.heading.default = existing["title"]
            self.body.default = existing["body"]
            self.when.default = existing["memory_date"] or ""

        for field in (self.heading, self.body, self.when):
            self.add_item(field)

    async def interaction_check(self, interaction):
        return await guard_interaction(interaction, self.db)

    async def on_submit(self, interaction):
        if not await guard_interaction(interaction, self.db):
            return

        await interaction.response.defer(ephemeral=True)

        title = self.heading.value.strip()
        body = self.body.value.strip()

        if not title or not body:
            await interaction.followup.send(
                "Please enter a title and a memory.", ephemeral=True
            )
            return

        raw_date = self.when.value.strip()

        try:
            memory_date = date.fromisoformat(raw_date).isoformat() if raw_date else None
        except ValueError:
            await interaction.followup.send(
                "Use the date format YYYY-MM-DD.", ephemeral=True
            )
            return

        if self.entry_id is not None:
            ok = await self.db.edit_memory(
                interaction.guild_id, interaction.user.id,
                self.entry_id, title, body, memory_date
            )
            await interaction.followup.send(
                "Memory updated. ♡" if ok else "Memory not found, or you aren't its creator.",
                ephemeral=True
            )
            return

        image_bytes = None

        if self.image:
            try:
                raw = await self.image.read()

                if len(raw) > MAX_IMAGE_BYTES:
                    raise ValueError("File is too big")

                image_bytes = await asyncio.to_thread(make_jpeg, raw)

            except (
                discord.HTTPException, OSError, ValueError,
                Image.DecompressionBombError, Image.DecompressionBombWarning
            ):
                await interaction.followup.send(
                    "Couldn't save this picture. Try a smaller JPEG or PNG.",
                    ephemeral=True
                )
                return

        entry = await self.db.add_memory(
            interaction.guild_id, interaction.user.id,
            self.friend_id, title, body, memory_date, image_bytes
        )

        if entry is None:
            await interaction.followup.send(
                "This friendship is no longer active.", ephemeral=True
            )
            return

        card = embed(
            "୨୧  Memory tucked away",
            f"**{safe(title)}**\nSaved to your shared memory book."
        )
        card.set_footer(text=f"Memory #{entry}")
        await interaction.followup.send(embed=card, ephemeral=True)


class Memories(
    commands.GroupCog,
    group_name="memory",
    group_description="Your shared friendship scrapbook"
):
    def __init__(self, bot):
        self.db = bot.db
        super().__init__()

    @app_commands.command(name="add", description="Add a memory with an optional picture.")
    @app_commands.guild_only()
    async def add(
        self, interaction: discord.Interaction,
        user: discord.Member, image: discord.Attachment = None
    ):
        if await reject_target(interaction, user, block_target=True):
            return

        if not await self.db.friendship(
            interaction.guild_id, interaction.user.id, user.id
        ):
            await interaction.response.send_message(
                "Become friends with /friend first. ♡", ephemeral=True
            )
            return

        if image and image.size > MAX_IMAGE_BYTES:
            await interaction.response.send_message(
                "Please choose a picture under 5 MB.", ephemeral=True
            )
            return

        modal = MemoryModal(self.db, friend_id=user.id, image=image)
        await interaction.response.send_modal(modal)

    @app_commands.command(name="view", description="Browse memories and saved quotes together.")
    @app_commands.guild_only()
    async def view(self, interaction: discord.Interaction, user: discord.Member):
        await open_book(interaction, self.db, user, "combined")

    @app_commands.command(name="random", description="Revisit a random memory or quote.")
    @app_commands.guild_only()
    async def random(self, interaction: discord.Interaction, user: discord.Member):
        await open_book(interaction, self.db, user, "combined", random_page=True)

    @app_commands.command(name="search", description="Find memories or quotes by words.")
    @app_commands.guild_only()
    async def search(self, interaction: discord.Interaction, user: discord.Member, words: str):
        await open_book(interaction, self.db, user, "combined", search=words[:200])

    @app_commands.command(name="archive", description="Revisit an archived friendship's memories and quotes.")
    @app_commands.guild_only()
    async def archive(self, interaction: discord.Interaction, user: discord.Member):
        await open_book(interaction, self.db, user, "combined", archived=True)

    @app_commands.command(name="edit", description="Edit a memory you created using its displayed ID.")
    @app_commands.guild_only()
    async def edit(self, interaction: discord.Interaction, memory_id: int):
        existing = await self.db.editable_memory(
            interaction.guild_id, interaction.user.id, memory_id
        )

        if not existing:
            await interaction.response.send_message(
                "Memory not found, or you aren't its creator.", ephemeral=True
            )
            return

        await interaction.response.send_modal(
            MemoryModal(self.db, entry_id=memory_id, existing=existing)
        )

    @app_commands.command(name="remove", description="Remove a shared memory by its ID.")
    @app_commands.guild_only()
    async def remove(self, interaction: discord.Interaction, memory_id: int):
        ok = await self.db.remove_entry(
            interaction.guild_id, interaction.user.id, "memories", memory_id
        )
        await interaction.response.send_message(
            "Memory removed." if ok else "Memory not found.",
            ephemeral=True
        )


async def setup(bot):
    cog = Memories(bot)
    cog.app_command.guild_only = True
    await bot.add_cog(cog)
