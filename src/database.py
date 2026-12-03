from __future__ import annotations

import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

_DEFAULT_DB = Path("data/goldfish-brain.db")


class CharacterDB:
    def __init__(self, db_path: str | Path = _DEFAULT_DB, *, readonly: bool = False) -> None:
        self._path = Path(db_path)
        self._readonly = readonly
        if not readonly:
            self._path.parent.mkdir(parents=True, exist_ok=True)
        # One connection PER THREAD. A single connection shared by FastAPI's worker threads
        # (check_same_thread=False) corrupted memory and segfaulted the engine inside SQLite.
        self._local = threading.local()
        self._all_conns: list = []
        self._conns_lock = threading.Lock()
        if not readonly:
            self._create_tables()

    @property
    def _conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self._path.resolve().as_uri()+'?mode=ro', uri=True, timeout=15) if self._readonly else sqlite3.connect(str(self._path), timeout=15)
            conn.row_factory = sqlite3.Row
            # WAL mode allows concurrent reads alongside a write without blocking
            if not self._readonly:
                conn.execute("PRAGMA journal_mode=WAL")
            self._local.conn = conn
            with self._conns_lock:
                self._all_conns.append(conn)
        return conn

    def _create_tables(self) -> None:
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS shows (
                show_id             TEXT PRIMARY KEY,
                show_name           TEXT NOT NULL,
                tmdb_id             INTEGER,
                total_characters    INTEGER DEFAULT 0,
                ingested_at         TIMESTAMP,
                status              TEXT DEFAULT 'ingesting'
            );

            CREATE TABLE IF NOT EXISTS characters (
                character_id         TEXT PRIMARY KEY,
                show_id              TEXT NOT NULL REFERENCES shows(show_id),
                character_name       TEXT NOT NULL,
                actor_name           TEXT,
                role                 TEXT,
                first_episode        INTEGER,
                last_episode         INTEGER,
                first_season         INTEGER,
                last_season          INTEGER,
                importance_rank      INTEGER,
                relationship_summary TEXT,
                image_count          INTEGER DEFAULT 0,
                confidence_level     TEXT
            );

            CREATE TABLE IF NOT EXISTS character_arcs (
                character_id          TEXT NOT NULL REFERENCES characters(character_id),
                season                INTEGER NOT NULL,
                episode               INTEGER NOT NULL,
                status                TEXT,
                current_arc           TEXT,
                last_seen_description TEXT,
                PRIMARY KEY (character_id, season, episode)
            );

            CREATE TABLE IF NOT EXISTS actor_credits (
                actor_tmdb_id INTEGER PRIMARY KEY,
                credits_json  TEXT,
                fetched_at    TEXT
            );

            CREATE TABLE IF NOT EXISTS episode_sources (
                show_id TEXT NOT NULL REFERENCES shows(show_id),
                season INTEGER NOT NULL,
                episode INTEGER NOT NULL,
                overview TEXT NOT NULL,
                source_sha256 TEXT NOT NULL,
                fetched_at TEXT NOT NULL,
                PRIMARY KEY (show_id, season, episode)
            );

            CREATE TABLE IF NOT EXISTS story_roles (
                character_id TEXT NOT NULL REFERENCES characters(character_id),
                season INTEGER NOT NULL,
                episode INTEGER NOT NULL,
                text TEXT NOT NULL,
                source TEXT NOT NULL,
                evidence_json TEXT NOT NULL DEFAULT '[]',
                updated_at TEXT NOT NULL,
                PRIMARY KEY (character_id, season, episode)
            );

            CREATE TABLE IF NOT EXISTS role_sources (
                source_id TEXT PRIMARY KEY,
                show_id TEXT NOT NULL REFERENCES shows(show_id),
                season INTEGER NOT NULL,
                episode INTEGER NOT NULL,
                source_url TEXT NOT NULL,
                overview TEXT NOT NULL,
                source_sha256 TEXT NOT NULL,
                revision INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS timeline_events (
                event_id TEXT PRIMARY KEY,
                show_id TEXT NOT NULL REFERENCES shows(show_id),
                season INTEGER NOT NULL,
                episode INTEGER NOT NULL,
                watch_id TEXT NOT NULL,
                duration REAL NOT NULL,
                reveal_at REAL NOT NULL,
                text TEXT NOT NULL,
                character_ids TEXT NOT NULL,
                introduces INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS subtitle_cues (
                cue_id TEXT PRIMARY KEY,
                show_id TEXT NOT NULL REFERENCES shows(show_id),
                season INTEGER NOT NULL,
                episode INTEGER NOT NULL,
                watch_id TEXT NOT NULL,
                duration REAL NOT NULL,
                seen_at REAL NOT NULL,
                text TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS subtitle_position ON subtitle_cues
                (show_id,season,episode,watch_id,seen_at);
            CREATE TABLE IF NOT EXISTS subtitle_notes (
                note_id TEXT PRIMARY KEY,
                show_id TEXT NOT NULL REFERENCES shows(show_id),
                character_id TEXT NOT NULL REFERENCES characters(character_id),
                season INTEGER NOT NULL,
                episode INTEGER NOT NULL,
                watch_id TEXT NOT NULL,
                duration REAL NOT NULL,
                reveal_at REAL NOT NULL,
                text TEXT NOT NULL,
                evidence TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
        """)
        self._conn.commit()
        # Migrate: add columns introduced after the initial schema
        existing_chars = {
            row[1]
            for row in self._conn.execute("PRAGMA table_info(characters)").fetchall()
        }
        for col, defn in [
            ("status",                "TEXT"),
            ("current_arc",           "TEXT"),
            ("last_seen_description", "TEXT"),
            ("arc_type",              "TEXT"),
            ("actor_tmdb_id",         "INTEGER"),
            ("bio_user_edited",       "INTEGER DEFAULT 0"),   # 1 = the owner wrote the bio; regenerating notes keeps it
        ]:
            if col not in existing_chars:
                self._conn.execute(f"ALTER TABLE characters ADD COLUMN {col} {defn}")

        existing_shows = {
            row[1]
            for row in self._conn.execute("PRAGMA table_info(shows)").fetchall()
        }
        if "poster_path" not in existing_shows:
            self._conn.execute("ALTER TABLE shows ADD COLUMN poster_path TEXT")

        existing_arcs = {
            row[1]
            for row in self._conn.execute("PRAGMA table_info(character_arcs)").fetchall()
        }
        for col, defn in [
            ("arc_type", "TEXT"),
            ("source",   "TEXT DEFAULT 'ai'"),     # 'user' rows are written by the owner and never regenerated
        ]:
            if col not in existing_arcs:
                self._conn.execute(f"ALTER TABLE character_arcs ADD COLUMN {col} {defn}")

        self._conn.commit()

    # ------------------------------------------------------------------
    # Shows
    # ------------------------------------------------------------------

    def add_show(
        self,
        show_id: str,
        show_name: str,
        tmdb_id: Optional[int] = None,
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO shows (show_id, show_name, tmdb_id, ingested_at, status)
            VALUES (?, ?, ?, ?, 'ingesting')
            ON CONFLICT(show_id) DO UPDATE SET
                show_name   = excluded.show_name,
                tmdb_id     = COALESCE(excluded.tmdb_id, shows.tmdb_id),
                ingested_at = excluded.ingested_at,
                status      = 'ingesting'
            """,
            (show_id, show_name, tmdb_id, datetime.now(timezone.utc).isoformat()),
        )
        self._conn.commit()

    def update_show_status(self, show_id: str, status: str) -> None:
        self._conn.execute(
            "UPDATE shows SET status = ? WHERE show_id = ?",
            (status, show_id),
        )
        self._conn.commit()

    def update_character_first_seen(
        self, character_id: str, season: int, episode: int
    ) -> None:
        self._conn.execute(
            "UPDATE characters SET first_season = ?, first_episode = ? "
            "WHERE character_id = ?",
            (season, episode, character_id),
        )
        self._conn.commit()

    def delete_character_arcs(self, character_id: str) -> None:
        """Remove the generated (AI) notes only; the owner's own notes survive a regenerate."""
        self._conn.execute(
            "DELETE FROM character_arcs WHERE character_id = ? AND COALESCE(source, 'ai') <> 'user'",
            (character_id,),
        )
        self._conn.commit()

    def get_user_arcs(self, character_id: str) -> list[dict]:
        rows = self._conn.execute(
            "SELECT * FROM character_arcs WHERE character_id = ? AND source = 'user' "
            "ORDER BY season, episode", (character_id,)).fetchall()
        return [dict(r) for r in rows]

    def count_ai_arcs(self, character_id: str) -> int:
        return self._conn.execute(
            "SELECT COUNT(*) FROM character_arcs WHERE character_id = ? "
            "AND COALESCE(source, 'ai') <> 'user'", (character_id,)).fetchone()[0]

    def replace_user_arcs(self, character_id: str, entries: list[dict],
                          bio: Optional[str] = None) -> None:
        """Make `entries` the character's complete set of user notes (and the bio, when given),
        all or nothing. A user entry replaces the generated row for the same episode."""
        conn = self._conn
        try:
            if bio is not None:
                # A changed bio is the owner's own words: mark it so regenerating notes never overwrites it.
                conn.execute(
                    "UPDATE characters SET bio_user_edited = CASE WHEN COALESCE(relationship_summary, '') <> ? "
                    "THEN 1 ELSE COALESCE(bio_user_edited, 0) END, relationship_summary = ? "
                    "WHERE character_id = ?", (bio, bio, character_id))
            conn.execute("DELETE FROM character_arcs WHERE character_id = ? AND source = 'user'",
                         (character_id,))
            for e in entries:
                conn.execute("DELETE FROM character_arcs WHERE character_id = ? "
                             "AND season = ? AND episode = ? AND COALESCE(source, 'ai') <> 'user'",
                             (character_id, e["season"], e["episode"]))
                conn.execute(
                    "INSERT INTO character_arcs (character_id, season, episode, status, current_arc, "
                    "last_seen_description, arc_type, source) VALUES (?, ?, ?, ?, ?, ?, ?, 'user')",
                    (character_id, e["season"], e["episode"], e.get("status"), e.get("current_arc"),
                     e.get("last_seen_description"), e.get("arc_type")))
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    def derive_first_seen_for_character(self, character_id: str) -> None:
        """Like derive_first_seen_from_arcs for one character, but never moves an existing
        EARLIER first appearance later."""
        row = self._conn.execute(
            """
            SELECT season, episode FROM character_arcs
            WHERE character_id = ?
              AND (LOWER(COALESCE(status, 'unknown')) != 'unknown'
                   OR COALESCE(current_arc, '') != '')
            ORDER BY season, episode LIMIT 1
            """, (character_id,)).fetchone()
        char = self.get_character(character_id)
        if not row or not char:
            return
        cur = (char.get("first_season"), char.get("first_episode"))
        if cur[0] is not None and (cur[0], cur[1] or 0) <= (row[0], row[1]):
            return
        self.update_character_first_seen(character_id, row[0], row[1])

    # ------------------------------------------------------------------
    # Actor credits cache + TMDB person id
    # ------------------------------------------------------------------

    def set_actor_tmdb_id(self, character_id: str, actor_tmdb_id: int) -> None:
        self._conn.execute("UPDATE characters SET actor_tmdb_id = ? WHERE character_id = ?",
                           (actor_tmdb_id, character_id))
        self._conn.commit()

    def get_cached_credits(self, actor_tmdb_id: int) -> Optional[dict]:
        """{"credits": [...], "fetched_at": iso} or None when never fetched."""
        import json
        row = self._conn.execute(
            "SELECT credits_json, fetched_at FROM actor_credits WHERE actor_tmdb_id = ?",
            (actor_tmdb_id,)).fetchone()
        if not row:
            return None
        try:
            credits = json.loads(row["credits_json"] or "[]")
        except ValueError:
            credits = []
        return {"credits": credits, "fetched_at": row["fetched_at"]}

    def set_cached_credits(self, actor_tmdb_id: int, credits: list,
                           fetched_at: Optional[str] = None) -> None:
        import json
        self._conn.execute(
            "INSERT OR REPLACE INTO actor_credits (actor_tmdb_id, credits_json, fetched_at) "
            "VALUES (?, ?, ?)",
            (actor_tmdb_id, json.dumps(credits),
             fetched_at or datetime.now(timezone.utc).isoformat()))
        self._conn.commit()

    def update_character_bio(self, character_id: str, summary: str) -> None:
        self._conn.execute(
            "UPDATE characters SET relationship_summary = ? WHERE character_id = ?",
            (summary, character_id),
        )
        self._conn.commit()

    def is_bio_user_edited(self, character_id: str) -> bool:
        row = self._conn.execute("SELECT bio_user_edited FROM characters WHERE character_id = ?",
                                 (character_id,)).fetchone()
        return bool(row and row[0])

    def derive_first_seen_from_arcs(self, show_id: str) -> int:
        """Set first_season/first_episode from the earliest arc row that shows
        the character as present (status != unknown, or a non-empty arc).

        The spoiler shield depends on these columns; ingest cannot fill them
        (TMDB has no per-character first-appearance data), but the generated
        arc rows encode it. Returns the number of characters updated.
        """
        updated = 0
        for char in self.get_show_characters(show_id):
            row = self._conn.execute(
                """
                SELECT season, episode FROM character_arcs
                WHERE character_id = ?
                  AND (LOWER(COALESCE(status, 'unknown')) != 'unknown'
                       OR COALESCE(current_arc, '') != '')
                ORDER BY season, episode
                LIMIT 1
                """,
                (char["character_id"],),
            ).fetchone()
            if row:
                self._conn.execute(
                    "UPDATE characters SET first_season = ?, first_episode = ? "
                    "WHERE character_id = ?",
                    (row[0], row[1], char["character_id"]),
                )
                updated += 1
        self._conn.commit()
        return updated

    def refresh_show_character_count(self, show_id: str) -> int:
        """Set shows.total_characters to the actual character count."""
        count = self._conn.execute(
            "SELECT COUNT(*) FROM characters WHERE show_id = ?", (show_id,)
        ).fetchone()[0]
        self._conn.execute(
            "UPDATE shows SET total_characters = ? WHERE show_id = ?",
            (count, show_id),
        )
        self._conn.commit()
        return count

    def show_exists(self, show_id: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM shows WHERE show_id = ?", (show_id,)
        ).fetchone()
        return row is not None

    def set_show_poster(self, show_id: str, poster_path: Optional[str]) -> None:
        self._conn.execute("UPDATE shows SET poster_path = ? WHERE show_id = ?",
                           (poster_path, show_id))
        self._conn.commit()

    def fail_stale_ingests(self) -> int:
        """Mark shows left 'ingesting' by a crashed/killed run as failed.
        Call at startup, when no setup job can possibly be running."""
        cur = self._conn.execute(
            "UPDATE shows SET status = 'failed' WHERE status = 'ingesting'")
        self._conn.commit()
        return cur.rowcount

    def get_ready_shows(self) -> list[dict]:
        """Shows whose ingest finished; the only ones safe to offer in the UI."""
        rows = self._conn.execute(
            "SELECT * FROM shows WHERE status = 'ready' ORDER BY show_name"
        ).fetchall()
        return [dict(row) for row in rows]

    def get_show(self, show_id: str) -> Optional[dict]:
        row = self._conn.execute("SELECT * FROM shows WHERE show_id = ?", (show_id,)).fetchone()
        return dict(row) if row else None

    def get_all_shows(self) -> list[dict]:
        rows = self._conn.execute("SELECT * FROM shows ORDER BY ingested_at DESC").fetchall()
        return [dict(row) for row in rows]

    @contextmanager
    def deleting_show(self, show_id: str):
        """Remove only this show's rows, committing only after the caller's config update succeeds."""
        with self._conn:
            self._conn.execute('DELETE FROM subtitle_notes WHERE show_id=?', (show_id,))
            self._conn.execute('DELETE FROM subtitle_cues WHERE show_id=?', (show_id,))
            self._conn.execute('DELETE FROM timeline_events WHERE show_id=?', (show_id,))
            self._conn.execute('DELETE FROM role_sources WHERE show_id=?', (show_id,))
            self._conn.execute('DELETE FROM story_roles WHERE character_id IN '
                               '(SELECT character_id FROM characters WHERE show_id=?)', (show_id,))
            self._conn.execute('DELETE FROM character_arcs WHERE character_id IN '
                               '(SELECT character_id FROM characters WHERE show_id=?)', (show_id,))
            self._conn.execute('DELETE FROM episode_sources WHERE show_id=?', (show_id,))
            self._conn.execute('DELETE FROM characters WHERE show_id=?', (show_id,))
            self._conn.execute('DELETE FROM shows WHERE show_id=?', (show_id,))
            yield

    def get_story_role_before(self, character_id: str, season: int, episode: int) -> Optional[dict]:
        if not self._conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='story_roles'").fetchone():
            return None
        row = self._conn.execute('''SELECT * FROM story_roles WHERE character_id=?
            AND (season<? OR (season=? AND episode<?)) ORDER BY season DESC,episode DESC LIMIT 1''',
            (character_id,season,season,episode)).fetchone()
        return dict(row) if row else None

    def has_user_story_role(self, character_id: str) -> bool:
        return self._conn.execute("SELECT 1 FROM story_roles WHERE character_id=? AND source='user' LIMIT 1",
                                  (character_id,)).fetchone() is not None

    def store_role_sources(self, show_id: str, rows: list[dict], page_url=None) -> None:
        """Separate episode recaps for roles; never replace existing TMDB recall sources."""
        with self._conn:
            if page_url:
                prefix=page_url+'#ep'
                self._conn.execute('DELETE FROM role_sources WHERE show_id=? AND substr(source_url,1,?)=?',
                                   (show_id,len(prefix),prefix))
            for row in rows:
                self._conn.execute('''INSERT INTO role_sources
                    (source_id,show_id,season,episode,source_url,overview,source_sha256,revision)
                    SELECT ?,?,?,?,?,?,?,? WHERE EXISTS(SELECT 1 FROM shows WHERE show_id=?)
                    ON CONFLICT(source_id) DO UPDATE SET overview=excluded.overview,
                    source_sha256=excluded.source_sha256,revision=excluded.revision''',
                    (row['source_id'],show_id,row['season'],row['episode'],row['source_url'],row['overview'],
                     row['source_sha256'],row['revision'],show_id))

    def get_role_sources(self, show_id: str, before: tuple[int,int], only_ids=None) -> list[dict]:
        if not self._conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='role_sources'").fetchone():
            return []
        sql='''SELECT * FROM role_sources WHERE show_id=? AND (season<? OR (season=? AND episode<?))'''
        args=[show_id,before[0],before[0],before[1]]
        if only_ids is not None:
            if not only_ids:return []
            sql+=' AND source_id IN ('+','.join('?' for _ in only_ids)+')';args.extend(only_ids)
        return [dict(r) for r in self._conn.execute(sql+' ORDER BY season,episode,source_id',args)]

    def save_story_role(self, character_id: str, season: int, episode: int, text: str,
                        source: str = 'user', evidence=None) -> None:
        import json
        if (type(season) is not int or type(episode) is not int or min(season,episode)<1
                or source not in ('user','ai') or len(text)>160):
            raise ValueError('Invalid story role')
        self._conn.execute('''INSERT INTO story_roles
            (character_id,season,episode,text,source,evidence_json,updated_at)
            SELECT ?,?,?,?,?,?,? WHERE EXISTS (SELECT 1 FROM characters WHERE character_id=?)
            AND (?='user' OR NOT EXISTS (SELECT 1 FROM story_roles WHERE character_id=? AND source='user'))
            ON CONFLICT(character_id,season,episode) DO UPDATE SET
            text=excluded.text,source=excluded.source,evidence_json=excluded.evidence_json,updated_at=excluded.updated_at
            WHERE story_roles.source<>'user' OR excluded.source='user' ''',
            (character_id,season,episode,text,source,json.dumps(evidence or []),datetime.now(timezone.utc).isoformat(),
             character_id,source,character_id))
        self._conn.commit()

    # ------------------------------------------------------------------
    # Characters
    # ------------------------------------------------------------------

    def add_character(
        self,
        character_id: str,
        show_id: str,
        character_name: str,
        actor_name: Optional[str] = None,
        role: Optional[str] = None,
        first_episode: Optional[int] = None,
        last_episode: Optional[int] = None,
        first_season: Optional[int] = None,
        last_season: Optional[int] = None,
        importance_rank: Optional[int] = None,
        relationship_summary: Optional[str] = None,
        image_count: int = 0,
        confidence_level: Optional[str] = None,
        status: Optional[str] = None,
        current_arc: Optional[str] = None,
        last_seen_description: Optional[str] = None,
        actor_tmdb_id: Optional[int] = None,
    ) -> None:
        # Upsert, not INSERT OR REPLACE: re-ingesting a show must not wipe the
        # fields populate_metadata derived (first_season, arc_type, ...).
        self._conn.execute(
            """
            INSERT INTO characters (
                character_id, show_id, character_name, actor_name,
                role, first_episode, last_episode, first_season, last_season,
                importance_rank, relationship_summary, image_count, confidence_level,
                status, current_arc, last_seen_description, actor_tmdb_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(character_id) DO UPDATE SET
                show_id              = excluded.show_id,
                character_name       = excluded.character_name,
                actor_name           = excluded.actor_name,
                role                 = excluded.role,
                importance_rank      = excluded.importance_rank,
                image_count          = excluded.image_count,
                actor_tmdb_id        = COALESCE(excluded.actor_tmdb_id, characters.actor_tmdb_id),
                confidence_level     = excluded.confidence_level,
                first_episode        = COALESCE(excluded.first_episode, characters.first_episode),
                last_episode         = COALESCE(excluded.last_episode, characters.last_episode),
                first_season         = COALESCE(excluded.first_season, characters.first_season),
                last_season          = COALESCE(excluded.last_season, characters.last_season),
                relationship_summary = COALESCE(excluded.relationship_summary, characters.relationship_summary),
                status               = COALESCE(excluded.status, characters.status),
                current_arc          = COALESCE(excluded.current_arc, characters.current_arc),
                last_seen_description = COALESCE(excluded.last_seen_description, characters.last_seen_description)
            """,
            (
                character_id, show_id, character_name, actor_name,
                role, first_episode, last_episode, first_season, last_season,
                importance_rank, relationship_summary, image_count, confidence_level,
                status, current_arc, last_seen_description, actor_tmdb_id,
            ),
        )
        self._conn.commit()

    def get_character(self, character_id: str) -> Optional[dict]:
        row = self._conn.execute(
            "SELECT * FROM characters WHERE character_id = ?", (character_id,)
        ).fetchone()
        return dict(row) if row else None

    def get_show_characters_overview(self, show_id: str) -> list[dict]:
        """Every character of a show, most important first, with `has_notes`: True when at least
        one per-episode row has real story text (what the library's character list shows)."""
        rows = self._conn.execute(
            """
            SELECT c.character_id, c.character_name, c.actor_name, c.role, c.importance_rank,
                   EXISTS(SELECT 1 FROM character_arcs a
                          WHERE a.character_id = c.character_id
                            AND (COALESCE(a.current_arc, '') <> '' OR a.source = 'user')) AS has_notes
            FROM characters c
            WHERE c.show_id = ?
            ORDER BY c.importance_rank ASC NULLS LAST, c.character_name
            """,
            (show_id,),
        ).fetchall()
        return [{**dict(r), "has_notes": bool(r["has_notes"])} for r in rows]

    def get_show_characters(self, show_id: str) -> list[dict]:
        rows = self._conn.execute(
            """
            SELECT * FROM characters
            WHERE show_id = ?
            ORDER BY importance_rank ASC NULLS LAST
            """,
            (show_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    # ------------------------------------------------------------------
    # Character arcs (per-episode dynamic data)
    # ------------------------------------------------------------------

    def add_character_arc(
        self,
        character_id: str,
        season: int,
        episode: int,
        status: Optional[str] = None,
        current_arc: Optional[str] = None,
        last_seen_description: Optional[str] = None,
        arc_type: Optional[str] = None,
    ) -> None:
        # Generated notes never overwrite one the owner wrote for the same episode.
        self._conn.execute(
            """
            INSERT INTO character_arcs
            (character_id, season, episode, status, current_arc, last_seen_description, arc_type, source)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'ai')
            ON CONFLICT(character_id, season, episode) DO UPDATE SET
                status = excluded.status, current_arc = excluded.current_arc,
                last_seen_description = excluded.last_seen_description,
                arc_type = excluded.arc_type, source = 'ai'
            WHERE COALESCE(character_arcs.source, 'ai') <> 'user'
            """,
            (character_id, season, episode, status, current_arc, last_seen_description, arc_type),
        )
        self._conn.commit()

    def get_character_arc(
        self, character_id: str, season: int, episode: int
    ) -> Optional[dict]:
        row = self._conn.execute(
            """
            SELECT * FROM character_arcs
            WHERE character_id = ? AND season = ? AND episode = ?
            """,
            (character_id, season, episode),
        ).fetchone()
        return dict(row) if row else None

    def get_character_arc_at_or_before(
        self, character_id: str, season: int, episode: int
    ) -> Optional[dict]:
        """Latest arc row at or before the given episode.

        Spoiler-safe fallback when the exact episode has no arc row — never
        returns data from a later point in the show.
        """
        row = self._conn.execute(
            """
            SELECT * FROM character_arcs
            WHERE character_id = ?
              AND (season < ? OR (season = ? AND episode <= ?))
            ORDER BY season DESC, episode DESC
            LIMIT 1
            """,
            (character_id, season, season, episode),
        ).fetchone()
        return dict(row) if row else None

    def close(self) -> None:
        with self._conns_lock:
            conns, self._all_conns = self._all_conns, []
        for conn in conns:
            try:
                conn.close()
            except sqlite3.Error:
                pass
        self._local = threading.local()


    def store_episode_sources(self, show_id: str, guide: list[dict]) -> None:
        """Store provider passages atomically; never touch biographies or user/AI arc rows."""
        import recall
        rows=[]
        for entry in guide:
            season,episode=entry.get('season'),entry.get('episode')
            text=entry.get('overview') or ''
            if (type(season) is not int or type(episode) is not int or season<1 or episode<1
                    or not isinstance(text,str)):
                raise ValueError('Invalid episode source')
            rows.append((show_id,season,episode,text,recall.digest(text),datetime.now(timezone.utc).isoformat()))
        with self._conn:
            self._conn.executemany('''INSERT INTO episode_sources VALUES (?,?,?,?,?,?)
                ON CONFLICT(show_id,season,episode) DO UPDATE SET overview=excluded.overview,
                source_sha256=excluded.source_sha256,fetched_at=excluded.fetched_at''',rows)

    def get_episode_sources(self, show_id: str, before=None, limit=None) -> list[dict]:
        # Read-only preview against an older database must not trigger a migration.
        if not self._conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='episode_sources'").fetchone():
            return []
        sql='SELECT * FROM episode_sources WHERE show_id=?'
        args=[show_id]
        if before:
            sql+=' AND (season<? OR (season=? AND episode<?))'
            args.extend((before[0],before[0],before[1]))
        sql+=' ORDER BY season DESC,episode DESC' if before else ' ORDER BY season,episode'
        if limit:
            sql+=' LIMIT ?';args.append(limit)
        return [dict(r) for r in self._conn.execute(sql,args)]

if __name__ == "__main__":
    test_path = Path("data/test_goldfish-brain.db")
    db = CharacterDB(db_path=test_path)

    db.add_show("breaking-bad", "Breaking Bad", tmdb_id=1396)
    db.add_character(
        character_id="breaking-bad-walter-white",
        show_id="breaking-bad",
        character_name="Walter White",
        actor_name="Bryan Cranston",
        role="main",
        first_episode=1,
        last_episode=62,
        first_season=1,
        last_season=5,
        importance_rank=1,
        relationship_summary="Chemistry teacher turned drug kingpin",
        image_count=0,
        confidence_level="high",
    )

    result = db.get_character("breaking-bad-walter-white")
    print(result)

    db.close()
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(test_path) + suffix)
        p.unlink(missing_ok=True)
    print("test DB cleaned up")
