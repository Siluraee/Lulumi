import os
import time
from pathlib import Path
from datetime import datetime, timezone

from utils.permissions import OWNER_ID, require_owner
from utils.cooldowns import COOLDOWNS

V2_SCHEMA = """
CREATE TABLE IF NOT EXISTS action_cooldowns (
    guild_id INTEGER NOT NULL,
    actor_id INTEGER NOT NULL,
    target_id INTEGER NOT NULL,
    action TEXT NOT NULL,
    ready_at INTEGER NOT NULL,
    PRIMARY KEY(guild_id,actor_id,target_id,action)
);

CREATE INDEX IF NOT EXISTS cooldown_actor
ON action_cooldowns(actor_id,ready_at);

CREATE TABLE IF NOT EXISTS bot_bans (
    user_id INTEGER PRIMARY KEY,
    moderator_id INTEGER NOT NULL,
    reason TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    expires_at INTEGER
);

CREATE TABLE IF NOT EXISTS moderation_log (
    id INTEGER PRIMARY KEY,
    moderator_id INTEGER NOT NULL,
    action TEXT NOT NULL,
    target_id INTEGER,
    detail TEXT NOT NULL,
    created_at INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS audit_time
ON moderation_log(created_at);

CREATE INDEX IF NOT EXISTS interactions_actor
ON interactions(actor_id,created_at);

CREATE INDEX IF NOT EXISTS memory_creator
ON memories(creator_id,created_at);

CREATE INDEX IF NOT EXISTS quote_saver
ON quotes(saver_id,saved_at);
"""

CASE_SECONDS = "CASE i.action " + " ".join(
    f"WHEN '{name}' THEN {seconds}"
    for name, seconds in COOLDOWNS.items()
) + " ELSE 0 END"

BACKFILL = f"""
INSERT OR IGNORE INTO action_cooldowns(
    guild_id,actor_id,target_id,action,ready_at
)
SELECT f.guild_id,i.actor_id,
    CASE WHEN i.actor_id=f.user_a
    THEN f.user_b ELSE f.user_a END,
    i.action,max(i.created_at + ({CASE_SECONDS}))
FROM interactions i
JOIN friendships f ON f.id=i.friendship_id
GROUP BY 1,2,3,4;
"""

EVENTS = """
SELECT i.actor_id AS user_id,
    f.guild_id,
    i.created_at AS moment,
    i.action AS event,
    i.xp AS xp
FROM interactions i
JOIN friendships f ON f.id=i.friendship_id

UNION ALL

SELECT m.creator_id,f.guild_id,
    m.created_at,'memory_added',0
FROM memories m
JOIN friendships f ON f.id=m.friendship_id

UNION ALL

SELECT q.saver_id,f.guild_id,
    q.saved_at,'quote_saved',0
FROM quotes q
JOIN friendships f ON f.id=q.friendship_id
"""


class ModerationStorage:
    @staticmethod
    def _blocked(conn, *user_ids):
        ids = [
            int(uid)
            for uid in user_ids
            if int(uid) != OWNER_ID
        ]

        if not ids:
            return False

        marks = ",".join("?" for _ in ids)

        return bool(
            conn.execute(
                f"""
                SELECT 1 FROM bot_bans
                WHERE user_id IN ({marks})
                AND (expires_at IS NULL OR expires_at>?)
                LIMIT 1
                """,
                (*ids, int(time.time())),
            ).fetchone()
        )

    async def is_banned(self, user_id):
        return await self._run(
            lambda c: self._blocked(c, user_id)
        )

    @staticmethod
    def _audit(conn, moderator, action, target, detail):
        conn.execute(
            """
            INSERT INTO moderation_log(
                moderator_id,action,target_id,detail,created_at
            ) VALUES(?,?,?,?,?)
            """,
            (
                moderator,
                action,
                target,
                detail,
                int(time.time()),
            ),
        )

    async def ban_user(
        self, moderator, target, reason, minutes=None
    ):
        require_owner(moderator)

        if int(target) == OWNER_ID:
            raise ValueError("The bot owner cannot be banned.")

        if minutes is not None and not 1 <= minutes <= 525600:
            raise ValueError("Invalid ban duration.")

        reason = reason.strip()[:500]

        if not reason:
            raise ValueError("A reason is required.")

        now = int(time.time())
        expiry = now + minutes * 60 if minutes is not None else None

        def run(conn):
            conn.execute(
                """
                INSERT INTO bot_bans(
                    user_id,moderator_id,reason,created_at,expires_at
                ) VALUES(?,?,?,?,?)
                ON CONFLICT(user_id) DO UPDATE SET
                    moderator_id=excluded.moderator_id,
                    reason=excluded.reason,
                    created_at=excluded.created_at,
                    expires_at=excluded.expires_at
                """,
                (target, moderator, reason, now, expiry),
            )

            detail = (
                "Permanent"
                if expiry is None
                else f"{minutes} minutes"
            ) + " | " + reason

            self._audit(
                conn, moderator, "BAN", target, detail
            )

            return expiry

        return await self._run(run, True)

    async def unban_user(
        self, moderator, target, reason
    ):
        require_owner(moderator)

        def run(conn):
            if not self._blocked(conn, target):
                return False

            conn.execute(
                "DELETE FROM bot_bans WHERE user_id=?",
                (target,),
            )

            self._audit(
                conn,
                moderator,
                "UNBAN",
                target,
                reason.strip()[:500] or "Access restored",
            )

            return True

        return await self._run(run, True)

    async def ban_list(self, moderator):
        require_owner(moderator)

        return await self._run(
            lambda c: [
                dict(r)
                for r in c.execute(
                    """
                    SELECT * FROM bot_bans
                    WHERE expires_at IS NULL OR expires_at>?
                    ORDER BY created_at DESC
                    """,
                    (int(time.time()),),
                )
            ]
        )

    async def cooldown_list(
        self, moderator, user, guild, target=None
    ):
        require_owner(moderator)

        def run(conn):
            sql = (
                "SELECT * FROM action_cooldowns "
                "WHERE actor_id=? AND guild_id=? AND ready_at>?"
            )

            args = [user, guild, int(time.time())]

            if target is not None:
                sql += " AND target_id=?"
                args.append(target)

            return [
                dict(r)
                for r in conn.execute(
                    sql + " ORDER BY ready_at DESC", args
                )
            ]

        return await self._run(run)

    async def reset_cooldown(
        self, moderator, guild, user, target, action, reason
    ):
        require_owner(moderator)

        if action not in COOLDOWNS:
            raise ValueError("Unknown friendship action.")

        def run(conn):
            cur = conn.execute(
                """
                DELETE FROM action_cooldowns
                WHERE guild_id=? AND actor_id=?
                AND target_id=? AND action=? AND ready_at>?
                """,
                (
                    guild,
                    user,
                    target,
                    action,
                    int(time.time()),
                ),
            )

            if cur.rowcount:
                self._audit(
                    conn,
                    moderator,
                    "RESET_COOLDOWN",
                    user,
                    f"Guild {guild} | Friend {target} | "
                    f"{action} | {reason[:300]}",
                )

            return bool(cur.rowcount)

        return await self._run(run, True)

    @staticmethod
    def _scalar(conn, sql, args=()):
        return conn.execute(sql, args).fetchone()[0]

    async def insights(self, moderator):
        require_owner(moderator)

        now = int(time.time())
        day = now - now % 86400

        def run(c):
            n = lambda sql, args=(): self._scalar(c, sql, args)

            return {
                "registered_users": n(
                    "SELECT count(*) FROM "
                    "(SELECT user_a FROM friendships "
                    "UNION SELECT user_b FROM friendships)"
                ),

                "active_friendships": n(
                    "SELECT count(*) FROM friendships "
                    "WHERE ended_at IS NULL"
                ),

                "archived_friendships": n(
                    "SELECT count(*) FROM friendships "
                    "WHERE ended_at IS NOT NULL"
                ),

                "interactions": n(
                    "SELECT count(*) FROM interactions"
                ),

                "xp": n(
                    "SELECT coalesce(sum(xp),0) FROM interactions"
                ),

                "memories": n(
                    "SELECT count(*) FROM memories"
                ),

                "quotes": n(
                    "SELECT count(*) FROM quotes"
                ),

                "active_users_today": n(
                    f"SELECT count(DISTINCT user_id) "
                    f"FROM ({EVENTS}) WHERE moment>=?",
                    (day,),
                ),

                "bans": n(
                    "SELECT count(*) FROM bot_bans "
                    "WHERE expires_at IS NULL OR expires_at>?",
                    (now,),
                ),

                "actions": [
                    dict(r)
                    for r in c.execute(
                        "SELECT action,count(*) AS amount "
                        "FROM interactions GROUP BY action "
                        "ORDER BY amount DESC,action LIMIT 8"
                    )
                ],
            }

        return await self._run(run)

    async def inspect_user(self, moderator, user):
        require_owner(moderator)

        def run(c):
            n = lambda sql, args=(user,): self._scalar(
                c, sql, args
            )

            return {
                "banned": self._blocked(c, user),

                "friends": n(
                    "SELECT count(*) FROM friendships "
                    "WHERE ended_at IS NULL "
                    "AND (user_a=? OR user_b=?)",
                    (user, user),
                ),

                "interactions": n(
                    "SELECT count(*) FROM interactions "
                    "WHERE actor_id=?"
                ),

                "xp": n(
                    "SELECT coalesce(sum(xp),0) "
                    "FROM interactions WHERE actor_id=?"
                ),

                "memories": n(
                    "SELECT count(*) FROM memories "
                    "WHERE creator_id=?"
                ),

                "quotes": n(
                    "SELECT count(*) FROM quotes "
                    "WHERE saver_id=?"
                ),

                "first": n(
                    "SELECT min(started_at) FROM friendships "
                    "WHERE user_a=? OR user_b=?",
                    (user, user),
                ),

                "last": n(
                    f"SELECT max(moment) FROM ({EVENTS}) "
                    "WHERE user_id=?"
                ),
            }

        return await self._run(run)

    async def recent_activity(
        self, moderator, limit=15
    ):
        require_owner(moderator)

        return await self._run(
            lambda c: [
                dict(r)
                for r in c.execute(
                    f"SELECT * FROM ({EVENTS}) "
                    "ORDER BY moment DESC LIMIT ?",
                    (min(50, max(1, limit)),),
                )
            ]
        )

    async def audit_log(
        self, moderator, limit=20
    ):
        require_owner(moderator)

        return await self._run(
            lambda c: [
                dict(r)
                for r in c.execute(
                    "SELECT * FROM moderation_log "
                    "ORDER BY id DESC LIMIT ?",
                    (min(100, max(1, limit)),),
                )
            ]
        )

    async def database_health(self, moderator):
        require_owner(moderator)

        def run(c):
            n = lambda sql: self._scalar(c, sql)

            files = [
                self.path,
                Path(str(self.path) + "-wal"),
                Path(str(self.path) + "-shm"),
            ]

            size = sum(
                p.stat().st_size for p in files if p.exists()
            )

            return {
                "version": n("PRAGMA user_version"),
                "journal": n("PRAGMA journal_mode"),
                "integrity": n("PRAGMA quick_check"),

                "foreign_keys_ok": (
                    c.execute(
                        "PRAGMA foreign_key_check"
                    ).fetchone() is None
                ),

                "bytes": size,

                "friendships": n(
                    "SELECT count(*) FROM friendships"
                ),

                "interactions": n(
                    "SELECT count(*) FROM interactions"
                ),

                "last_backup": n(
                    "SELECT max(created_at) "
                    "FROM moderation_log WHERE action='BACKUP'"
                ),
            }

        return await self._run(run)

    async def moderated_backup(self, moderator):
        require_owner(moderator)

        directory = self.path.parent / "backups"
        directory.mkdir(
            mode=0o700,
            parents=True,
            exist_ok=True,
        )

        name = (
            f"friendship-"
            f"{datetime.now(timezone.utc):%Y%m%d-%H%M%S-%f}.db"
        )

        destination = directory / name

        fd = os.open(
            destination,
            os.O_CREAT | os.O_EXCL | os.O_WRONLY,
            0o600,
        )

        os.close(fd)

        try:
            await self.backup(destination)

        except BaseException:
            destination.unlink(missing_ok=True)
            raise

        await self._run(
            lambda c: self._audit(
                c, moderator, "BACKUP", None, name
            ),
            True,
        )

        return name
