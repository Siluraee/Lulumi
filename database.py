import asyncio
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from mod_database import ModerationStorage, V2_SCHEMA, BACKFILL
from utils.cooldowns import COOLDOWNS

SCHEMA_VERSION = 2
REQUEST_TTL = 86400
DAILY_XP_CAP = 250

SCHEMA = """
CREATE TABLE IF NOT EXISTS friendships (
    id INTEGER PRIMARY KEY,
    guild_id INTEGER NOT NULL,
    user_a INTEGER NOT NULL,
    user_b INTEGER NOT NULL,
    started_at INTEGER NOT NULL,
    ended_at INTEGER,
    xp INTEGER NOT NULL DEFAULT 0 CHECK (xp >= 0),
    CHECK (user_a < user_b)
);

CREATE UNIQUE INDEX IF NOT EXISTS active_friendship
ON friendships(guild_id, user_a, user_b)
WHERE ended_at IS NULL;

CREATE INDEX IF NOT EXISTS friendship_a
ON friendships(guild_id, user_a);

CREATE INDEX IF NOT EXISTS friendship_b
ON friendships(guild_id, user_b);

CREATE TABLE IF NOT EXISTS friend_requests (
    guild_id INTEGER NOT NULL,
    user_a INTEGER NOT NULL,
    user_b INTEGER NOT NULL,
    requester INTEGER NOT NULL,
    requested_at INTEGER NOT NULL,
    PRIMARY KEY (guild_id, user_a, user_b),
    CHECK (user_a < user_b),
    CHECK (requester IN (user_a, user_b))
);

CREATE TABLE IF NOT EXISTS interactions (
    id INTEGER PRIMARY KEY,
    friendship_id INTEGER NOT NULL REFERENCES friendships(id),
    actor_id INTEGER NOT NULL,
    action TEXT NOT NULL,
    xp INTEGER NOT NULL CHECK (xp >= 0),
    created_at INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS action_time
ON interactions(friendship_id, actor_id, action, created_at);

CREATE INDEX IF NOT EXISTS interaction_time
ON interactions(friendship_id, created_at);

CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY,
    friendship_id INTEGER NOT NULL REFERENCES friendships(id),
    creator_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    memory_date TEXT,
    image BLOB,
    created_at INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS memory_friend
ON memories(friendship_id, id);

CREATE TABLE IF NOT EXISTS quotes (
    id INTEGER PRIMARY KEY,
    friendship_id INTEGER NOT NULL REFERENCES friendships(id),
    message_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    author_id INTEGER NOT NULL,
    saver_id INTEGER NOT NULL,
    content TEXT NOT NULL,
    quoted_at INTEGER NOT NULL,
    saved_at INTEGER NOT NULL,
    UNIQUE(friendship_id, message_id)
);

CREATE INDEX IF NOT EXISTS quote_friend
ON quotes(friendship_id, id);
"""


class Database(ModerationStorage):
    def __init__(self, path):
        self.path = Path(path)

    @contextmanager
    def _connect(self, write=False):
        conn = sqlite3.connect(self.path, timeout=15)
        conn.row_factory = sqlite3.Row

        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=15000")
        conn.execute("PRAGMA synchronous=FULL")

        try:
            if write:
                conn.execute("BEGIN IMMEDIATE")

            yield conn

            if write:
                conn.commit()

        except BaseException:
            conn.rollback()
            raise

        finally:
            conn.close()

    async def initialize(self):
        def run():
            self.path.parent.mkdir(parents=True, exist_ok=True)

            with self._connect() as conn:
                conn.execute("PRAGMA journal_mode=WAL")

                version = conn.execute(
                    "PRAGMA user_version"
                ).fetchone()[0]

                if version > SCHEMA_VERSION:
                    raise RuntimeError(
                        "Database is newer than this bot."
                    )

                if version < 2:
                    conn.executescript(
                        "BEGIN IMMEDIATE;\n"
                        + SCHEMA
                        + V2_SCHEMA
                        + BACKFILL
                        + f"\nPRAGMA user_version={SCHEMA_VERSION};\nCOMMIT;"
                    )

        await asyncio.to_thread(run)

    async def _run(self, callback, write=False):
        def work():
            with self._connect(write) as conn:
                return callback(conn)

        return await asyncio.to_thread(work)

    @staticmethod
    def _pair(first, second):
        a, b = sorted((int(first), int(second)))

        if a == b:
            raise ValueError(
                "A friendship requires two different users."
            )

        return a, b

    @staticmethod
    def _active(conn, guild, a, b):
        return conn.execute(
            """
            SELECT * FROM friendships
            WHERE guild_id=? AND user_a=?
            AND user_b=? AND ended_at IS NULL
            """,
            (guild, a, b),
        ).fetchone()

    async def request(self, guild, requester, target):
        a, b = self._pair(requester, target)
        now = int(time.time())

        def run(conn):
            if self._blocked(conn, requester, target):
                return "blocked"

            if self._active(conn, guild, a, b):
                return "friends"

            conn.execute(
                """
                DELETE FROM friend_requests
                WHERE guild_id=? AND user_a=?
                AND user_b=? AND requested_at<=?
                """,
                (guild, a, b, now - REQUEST_TTL),
            )

            row = conn.execute(
                """
                SELECT * FROM friend_requests
                WHERE guild_id=? AND user_a=? AND user_b=?
                """,
                (guild, a, b),
            ).fetchone()

            if row:
                return (
                    "pending"
                    if row["requester"] == requester
                    else "incoming"
                )

            conn.execute(
                "INSERT INTO friend_requests VALUES (?,?,?,?,?)",
                (guild, a, b, requester, now),
            )

            return "created"

        return await self._run(run, True)

    async def resolve_request(
        self, guild, requester, recipient, accept
    ):
        a, b = self._pair(requester, recipient)
        now = int(time.time())

        def run(conn):
            if self._blocked(conn, recipient) or (
                accept and self._blocked(conn, requester)
            ):
                return {"blocked": True}

            row = conn.execute(
                """
                SELECT * FROM friend_requests
                WHERE guild_id=? AND user_a=? AND user_b=?
                AND requester=? AND requested_at>?
                """,
                (guild, a, b, requester, now - REQUEST_TTL),
            ).fetchone()

            if not row:
                return None

            conn.execute(
                """
                DELETE FROM friend_requests
                WHERE guild_id=? AND user_a=? AND user_b=?
                """,
                (guild, a, b),
            )

            if not accept:
                return {"declined": True}

            if self._active(conn, guild, a, b):
                return {"already": True}

            cur = conn.execute(
                """
                INSERT INTO friendships(
                    guild_id, user_a, user_b, started_at
                ) VALUES(?,?,?,?)
                """,
                (guild, a, b, now),
            )

            return {
                "id": cur.lastrowid,
                "started_at": now,
            }

        return await self._run(run, True)

    async def friendship(self, guild, first, second):
        a, b = self._pair(first, second)

        def run(conn):
            row = self._active(conn, guild, a, b)

            if not row:
                return None

            result = dict(row)

            for key, table in (
                ("interactions", "interactions"),
                ("memories", "memories"),
                ("quotes", "quotes"),
            ):
                result[key] = conn.execute(
                    f"SELECT count(*) FROM {table} WHERE friendship_id=?",
                    (row["id"],),
                ).fetchone()[0]

            return result

        return await self._run(run)

    async def friends(self, guild, user):
        return await self._run(
            lambda c: [
                dict(r)
                for r in c.execute(
                    """
                    SELECT * FROM friendships
                    WHERE guild_id=?
                    AND (user_a=? OR user_b=?)
                    AND ended_at IS NULL
                    ORDER BY xp DESC, started_at ASC
                    """,
                    (guild, user, user),
                )
            ]
        )

    async def archive(
        self, guild, first, second, expected_id
    ):
        a, b = self._pair(first, second)

        def run(conn):
            if self._blocked(conn, first):
                return False

            return bool(
                conn.execute(
                    """
                    UPDATE friendships SET ended_at=?
                    WHERE id=? AND guild_id=?
                    AND user_a=? AND user_b=?
                    AND ended_at IS NULL
                    """,
                    (
                        int(time.time()),
                        expected_id,
                        guild,
                        a,
                        b,
                    ),
                ).rowcount
            )

        return await self._run(run, True)

    async def action(
        self, guild, actor, target, action, amount
    ):
        a, b = self._pair(actor, target)

        if action not in COOLDOWNS or amount < 0:
            raise ValueError("Unknown action or invalid XP")

        def run(conn):
            now = int(time.time())
            day_start = now - now % 86400

            if self._blocked(conn, actor, target):
                return {"status": "blocked"}

            row = self._active(conn, guild, a, b)

            if not row:
                return {"status": "not_friends"}

            fid = row["id"]

            cooldown = conn.execute(
                """
                SELECT ready_at FROM action_cooldowns
                WHERE guild_id=? AND actor_id=?
                AND target_id=? AND action=?
                """,
                (guild, actor, target, action),
            ).fetchone()

            if cooldown and cooldown["ready_at"] > now:
                return {
                    "status": "cooldown",
                    "seconds": cooldown["ready_at"] - now,
                    "ready_at": cooldown["ready_at"],
                }

            earned = conn.execute(
                """
                SELECT coalesce(sum(i.xp),0)
                FROM interactions i
                JOIN friendships f ON f.id=i.friendship_id
                WHERE f.guild_id=? AND f.user_a=?
                AND f.user_b=? AND i.created_at>=?
                """,
                (guild, a, b, day_start),
            ).fetchone()[0]

            gain = max(0, min(amount, DAILY_XP_CAP - earned))

            conn.execute(
                """
                INSERT INTO interactions(
                    friendship_id,actor_id,action,xp,created_at
                ) VALUES(?,?,?,?,?)
                """,
                (fid, actor, action, gain, now),
            )

            conn.execute(
                "UPDATE friendships SET xp=xp+? WHERE id=?",
                (gain, fid),
            )

            conn.execute(
                """
                INSERT INTO action_cooldowns(
                    guild_id,actor_id,target_id,action,ready_at
                ) VALUES(?,?,?,?,?)
                ON CONFLICT(guild_id,actor_id,target_id,action)
                DO UPDATE SET ready_at=excluded.ready_at
                """,
                (
                    guild,
                    actor,
                    target,
                    action,
                    now + COOLDOWNS[action],
                ),
            )

            return {
                "status": "ok",
                "gain": gain,
                "old_xp": row["xp"],
                "xp": row["xp"] + gain,
                "daily_earned": earned + gain,
            }

        return await self._run(run, True)

    async def add_memory(
        self, guild, author, target, title, body, date, image
    ):
        a, b = self._pair(author, target)

        def run(conn):
            if self._blocked(conn, author, target):
                return None

            row = self._active(conn, guild, a, b)

            if not row:
                return None

            cur = conn.execute(
                """
                INSERT INTO memories(
                    friendship_id,creator_id,title,body,
                    memory_date,image,created_at
                ) VALUES(?,?,?,?,?,?,?)
                """,
                (
                    row["id"],
                    author,
                    title,
                    body,
                    date,
                    image,
                    int(time.time()),
                ),
            )

            return cur.lastrowid

        return await self._run(run, True)

    async def add_quote(
        self,
        guild,
        saver,
        author,
        message_id,
        channel_id,
        content,
        quoted_at,
    ):
        a, b = self._pair(saver, author)

        def run(conn):
            if self._blocked(conn, saver, author):
                return "blocked", None

            row = self._active(conn, guild, a, b)

            if not row:
                return "not_friends", None

            cur = conn.execute(
                """
                INSERT INTO quotes(
                    friendship_id,message_id,channel_id,
                    author_id,saver_id,content,quoted_at,saved_at
                ) VALUES(?,?,?,?,?,?,?,?)
                ON CONFLICT(friendship_id,message_id) DO NOTHING
                """,
                (
                    row["id"],
                    message_id,
                    channel_id,
                    author,
                    saver,
                    content,
                    quoted_at,
                    int(time.time()),
                ),
            )

            return (
                ("saved", cur.lastrowid)
                if cur.rowcount
                else ("duplicate", None)
            )

        return await self._run(run, True)

    async def book_ids(
        self, guild, viewer, target,
        kind, search=None, archived=False
    ):
        a, b = self._pair(viewer, target)

        if kind not in ("memories", "quotes", "combined"):
            raise ValueError("Unknown book")

        def run(conn):
            state = "IS NOT NULL" if archived else "IS NULL"

            pair_query = (
                "SELECT id FROM friendships "
                "WHERE guild_id=? AND user_a=? AND user_b=? "
                f"AND ended_at {state}"
            )

            pair = [guild, a, b]

            if not conn.execute(pair_query, pair).fetchone():
                return None

            where = " WHERE friendship_id IN (" + pair_query + ")"

            if kind == "combined":
                memory_filter = (
                    " AND (instr(lower(title),lower(?))>0 "
                    "OR instr(lower(body),lower(?))>0)"
                    if search else ""
                )

                quote_filter = (
                    " AND instr(lower(content),lower(?))>0"
                    if search else ""
                )

                args = list(pair)

                if search:
                    args.extend([search, search])

                args.extend(pair)

                if search:
                    args.append(search)

                sql = (
                    "SELECT 'memories' AS kind, id, "
                    "created_at AS moment FROM memories"
                    + where
                    + memory_filter
                    + " UNION ALL SELECT 'quotes' AS kind,"
                    "id,saved_at AS moment FROM quotes"
                    + where
                    + quote_filter
                    + " ORDER BY moment DESC, id DESC"
                )

                return [
                    (r["kind"], r["id"])
                    for r in conn.execute(sql, args)
                ]

            sql = f"SELECT id FROM {kind}" + where
            args = list(pair)

            if search:
                cols = (
                    ("title", "body")
                    if kind == "memories"
                    else ("content",)
                )

                sql += " AND (" + " OR ".join(
                    f"instr(lower({c}), lower(?))>0"
                    for c in cols
                ) + ")"

                args.extend([search] * len(cols))

            return [
                r[0]
                for r in conn.execute(
                    sql + " ORDER BY id DESC", args
                )
            ]

        return await self._run(run)

    async def book_entry(
        self, guild, viewer, target,
        kind, entry_id, archived=False
    ):
        a, b = self._pair(viewer, target)

        if kind not in ("memories", "quotes"):
            raise ValueError("Unknown book")

        def run(conn):
            state = "IS NOT NULL" if archived else "IS NULL"

            entry = conn.execute(
                f"""
                SELECT e.* FROM {kind} e
                JOIN friendships f ON f.id=e.friendship_id
                WHERE e.id=? AND f.guild_id=?
                AND f.user_a=? AND f.user_b=?
                AND f.ended_at {state}
                """,
                (entry_id, guild, a, b),
            ).fetchone()

            return dict(entry) if entry else None

        return await self._run(run)

    async def editable_memory(
        self, guild, creator, entry_id
    ):
        def run(conn):
            row = conn.execute(
                """
                SELECT m.title,m.body,m.memory_date
                FROM memories m
                JOIN friendships f ON m.friendship_id=f.id
                WHERE m.id=? AND m.creator_id=?
                AND f.guild_id=? AND f.ended_at IS NULL
                AND (f.user_a=? OR f.user_b=?)
                """,
                (entry_id, creator, guild, creator, creator),
            ).fetchone()

            return dict(row) if row else None

        return await self._run(run)

    async def edit_memory(
        self, guild, editor, entry_id, title, body, date
    ):
        def run(conn):
            if self._blocked(conn, editor):
                return False

            cur = conn.execute(
                """
                UPDATE memories SET title=?,body=?,memory_date=?
                WHERE id=? AND creator_id=?
                AND friendship_id IN
                (SELECT id FROM friendships
                WHERE guild_id=? AND ended_at IS NULL
                AND (user_a=? OR user_b=?))
                """,
                (
                    title,
                    body,
                    date,
                    entry_id,
                    editor,
                    guild,
                    editor,
                    editor,
                ),
            )

            return bool(cur.rowcount)

        return await self._run(run, True)

    async def remove_entry(
        self, guild, user, kind, entry_id
    ):
        if kind not in ("memories", "quotes"):
            raise ValueError("Unknown book")

        def run(conn):
            if self._blocked(conn, user):
                return False

            cur = conn.execute(
                f"""
                DELETE FROM {kind}
                WHERE id=? AND friendship_id IN
                (SELECT id FROM friendships WHERE guild_id=?
                AND (user_a=? OR user_b=?))
                """,
                (entry_id, guild, user, user),
            )

            return bool(cur.rowcount)

        return await self._run(run, True)

    async def backup(self, destination):
        destination = Path(destination)

        if destination.resolve() == self.path.resolve():
            raise ValueError("Backup must use a different file.")

        def run():
            destination.parent.mkdir(parents=True, exist_ok=True)

            with self._connect() as source:
                with sqlite3.connect(destination) as target:
                    source.backup(target)

        await asyncio.to_thread(run)
