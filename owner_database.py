import json
import time

from database import Database, DAILY_XP_CAP
from utils.cooldowns import COOLDOWNS
from utils.permissions import require_owner, OWNER_ID


class ControlledDatabase(Database):

    async def initialize(self):
        await super().initialize()

        await self._run(lambda c: c.execute("""
            CREATE TABLE IF NOT EXISTS owner_settings (
                name TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """), True)

    @staticmethod
    def _setting(c, name, default=None):
        row = c.execute(
            "SELECT value FROM owner_settings WHERE name=?",
            (name,)
        ).fetchone()

        return json.loads(row["value"]) if row else default

    async def setting(self, name, default=None):
        return await self._run(
            lambda c: self._setting(c, name, default)
        )

    async def settings(self, owner):
        require_owner(owner)

        return await self._run(lambda c: {
            r["name"]: json.loads(r["value"])
            for r in c.execute("SELECT * FROM owner_settings")
        })

    async def set_setting(self, owner, name, value, reason):
        require_owner(owner)

        def run(c):
            previous = self._setting(c, name)

            c.execute("""
                INSERT INTO owner_settings(name,value)
                VALUES(?,?)
                ON CONFLICT(name) DO UPDATE SET
                value=excluded.value
            """, (name, json.dumps(value)))

            self._audit(
                c, owner, "SETTING", None,
                f"{name}: {previous!s} -> {value!s} | {reason[:300]}"
            )

        await self._run(run, True)

    async def unavailable(self, user, command=None):
        if user == OWNER_ID:
            return None

        def run(c):
            if self._setting(c, "maintenance", False):
                return (
                    "Lulumi is resting for maintenance. "
                    "Please try again later."
                )

            if command and self._setting(
                c, "disabled:" + command, False
            ):
                return "This command is temporarily disabled."

            return None

        return await self._run(run)

    async def adjust_friendship(
        self, owner, guild, first, second,
        expected_id, operation, value, reason
    ):
        require_owner(owner)
        a, b = self._pair(first, second)

        def run(c):
            row = self._active(c, guild, a, b)

            if operation == "restore":
                if row:
                    return None

                archived = c.execute("""
                    SELECT * FROM friendships
                    WHERE guild_id=? AND user_a=?
                    AND user_b=? AND ended_at IS NOT NULL
                    ORDER BY ended_at DESC,id DESC
                    LIMIT 1
                """, (guild, a, b)).fetchone()

                if not archived or archived["id"] != expected_id:
                    return None

                c.execute(
                    "UPDATE friendships SET ended_at=NULL WHERE id=?",
                    (expected_id,)
                )

                c.execute("""
                    DELETE FROM friend_requests
                    WHERE guild_id=? AND user_a=? AND user_b=?
                """, (guild, a, b))

                old, new = "Archived", "Active"

            else:
                if not row or row["id"] != expected_id:
                    return None

                if operation == "date":
                    if not isinstance(value, int) or not 0 <= value <= time.time():
                        raise ValueError("Invalid date")

                    old, new = row["started_at"], value

                    c.execute(
                        "UPDATE friendships SET started_at=? WHERE id=?",
                        (new, expected_id)
                    )

                else:
                    if operation not in ("add", "remove", "set", "reset"):
                        raise ValueError("Invalid XP operation")

                    if not isinstance(value, int) or not 0 <= value <= 1_000_000:
                        raise ValueError("Invalid XP amount")

                    old = row["xp"]

                    new = {
                        "add": old + value,
                        "remove": max(0, old - value),
                        "set": value,
                        "reset": 0
                    }[operation]

                    c.execute(
                        "UPDATE friendships SET xp=? WHERE id=?",
                        (new, expected_id)
                    )

            self._audit(
                c,
                owner,
                "FRIENDSHIP_" + operation.upper(),
                first,
                f"Guild {guild} | Pair {a}/{b} | "
                f"{old} -> {new} | {reason[:300]}"
            )

            return old, new

        return await self._run(run, True)

    async def archived_id(self, owner, guild, first, second):
        require_owner(owner)
        a, b = self._pair(first, second)

        def run(c):
            row = c.execute("""
                SELECT id FROM friendships
                WHERE guild_id=? AND user_a=? AND user_b=?
                AND ended_at IS NOT NULL
                ORDER BY ended_at DESC,id DESC
                LIMIT 1
            """, (guild, a, b)).fetchone()

            return row["id"] if row else None

        return await self._run(run)

    async def server_stats(self, owner, guild):
        require_owner(owner)

        def run(c):
            return {
                "Active friendships": c.execute(
                    """
                    SELECT count(*) FROM friendships
                    WHERE guild_id=? AND ended_at IS NULL
                    """,
                    (guild,)
                ).fetchone()[0],

                "Archived friendships": c.execute(
                    """
                    SELECT count(*) FROM friendships
                    WHERE guild_id=? AND ended_at IS NOT NULL
                    """,
                    (guild,)
                ).fetchone()[0],

                "Current active XP": c.execute(
                    """
                    SELECT coalesce(sum(xp),0) FROM friendships
                    WHERE guild_id=? AND ended_at IS NULL
                    """,
                    (guild,)
                ).fetchone()[0],

                **{
                    label: c.execute(
                        f"""
                        SELECT count(*) FROM {table} t
                        JOIN friendships f ON f.id=t.friendship_id
                        WHERE f.guild_id=?
                        """,
                        (guild,)
                    ).fetchone()[0]

                    for label, table in (
                        ("Actions", "interactions"),
                        ("Memories", "memories"),
                        ("Quotes", "quotes")
                    )
                }
            }

        return await self._run(run)

    async def action(self, guild, actor, target, action, amount):
        a, b = self._pair(actor, target)

        if action not in COOLDOWNS or amount < 0:
            raise ValueError("Unknown action or invalid XP")

        def run(c):
            now = int(time.time())

            if self._blocked(c, actor, target):
                return {"status": "blocked"}

            if actor != OWNER_ID and (
                self._setting(c, "maintenance", False)
                or self._setting(c, "disabled:" + action, False)
            ):
                return {"status": "blocked"}

            row = self._active(c, guild, a, b)

            if not row:
                return {"status": "not_friends"}

            cooldown = c.execute("""
                SELECT ready_at FROM action_cooldowns
                WHERE guild_id=? AND actor_id=?
                AND target_id=? AND action=?
            """, (
                guild, actor, target, action
            )).fetchone()

            if cooldown and cooldown["ready_at"] > now:
                return {
                    "status": "cooldown",
                    "ready_at": cooldown["ready_at"],
                    "seconds": cooldown["ready_at"] - now
                }

            earned = c.execute("""
                SELECT coalesce(sum(i.xp),0)
                FROM interactions i
                JOIN friendships f ON f.id=i.friendship_id
                WHERE f.guild_id=? AND f.user_a=?
                AND f.user_b=? AND i.created_at>=?
            """, (
                guild, a, b, now - now % 86400
            )).fetchone()[0]

            reward = self._setting(
                c, "reward:" + action, amount
            )

            seconds = self._setting(
                c, "cooldown:" + action, COOLDOWNS[action]
            )

            event = self._setting(c, "multiplier", {})

            multiplier = (
                event.get("amount", 1)
                if event.get("until", 0) > now
                else 1
            )

            gain = max(
                0,
                min(reward * multiplier, DAILY_XP_CAP - earned)
            )

            c.execute("""
                INSERT INTO interactions(
                    friendship_id,actor_id,action,xp,created_at
                )
                VALUES(?,?,?,?,?)
            """, (
                row["id"], actor, action, gain, now
            ))

            c.execute(
                "UPDATE friendships SET xp=xp+? WHERE id=?",
                (gain, row["id"])
            )

            c.execute("""
                INSERT INTO action_cooldowns(
                    guild_id,actor_id,target_id,action,ready_at
                )
                VALUES(?,?,?,?,?)
                ON CONFLICT(guild_id,actor_id,target_id,action)
                DO UPDATE SET ready_at=excluded.ready_at
            """, (
                guild, actor, target, action, now + seconds
            ))

            return {
                "status": "ok",
                "gain": gain,
                "old_xp": row["xp"],
                "xp": row["xp"] + gain,
                "daily_earned": earned + gain
            }

        return await self._run(run, True)
