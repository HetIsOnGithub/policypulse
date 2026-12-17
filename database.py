import os
import sqlite3
from datetime import datetime, timezone

DATABASE_PATH = os.getenv("DATABASE_PATH", "policy_watcher.db")


def utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def get_connection():
    connection = sqlite3.connect(DATABASE_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def init_db():
    with get_connection() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS watched_urls (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                url TEXT NOT NULL UNIQUE,
                content_type TEXT NOT NULL DEFAULT 'auto',
                interval_minutes INTEGER NOT NULL DEFAULT 60,
                last_checked_at TEXT,
                last_changed_at TEXT,
                last_status TEXT NOT NULL DEFAULT 'pending',
                last_error TEXT,
                latest_hash TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                watched_url_id INTEGER NOT NULL,
                content_hash TEXT NOT NULL,
                normalized_text TEXT NOT NULL,
                archive_path TEXT NOT NULL,
                fetched_at TEXT NOT NULL,
                FOREIGN KEY (watched_url_id) REFERENCES watched_urls (id) ON DELETE CASCADE
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS changes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                watched_url_id INTEGER NOT NULL,
                previous_snapshot_id INTEGER,
                new_snapshot_id INTEGER NOT NULL,
                unified_diff TEXT NOT NULL,
                summary TEXT,
                added_lines INTEGER NOT NULL DEFAULT 0,
                removed_lines INTEGER NOT NULL DEFAULT 0,
                detected_at TEXT NOT NULL,
                notified INTEGER NOT NULL DEFAULT 0,
                FOREIGN KEY (watched_url_id) REFERENCES watched_urls (id) ON DELETE CASCADE,
                FOREIGN KEY (previous_snapshot_id) REFERENCES snapshots (id) ON DELETE SET NULL,
                FOREIGN KEY (new_snapshot_id) REFERENCES snapshots (id) ON DELETE CASCADE
            )
            """
        )
        connection.commit()


def add_watched_url(name, url, content_type="auto", interval_minutes=60):
    clean_name = name.strip()
    clean_url = url.strip()
    clean_type = content_type.strip().lower() or "auto"
    if clean_type not in {"auto", "html", "pdf"}:
        clean_type = "auto"
    safe_interval = max(5, int(interval_minutes or 60))
    now = utc_now()
    with get_connection() as connection:
        cursor = connection.execute(
            """
            INSERT INTO watched_urls (name, url, content_type, interval_minutes, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (clean_name, clean_url, clean_type, safe_interval, now),
        )
        connection.commit()
        return cursor.lastrowid


def list_watched_urls():
    with get_connection() as connection:
        rows = connection.execute(
            """
            SELECT
                w.*,
                (SELECT COUNT(*) FROM snapshots s WHERE s.watched_url_id = w.id) AS snapshot_count,
                (SELECT COUNT(*) FROM changes c WHERE c.watched_url_id = w.id) AS change_count
            FROM watched_urls w
            ORDER BY w.id DESC
            """
        ).fetchall()
        return [dict(row) for row in rows]


def get_watched_url(url_id):
    with get_connection() as connection:
        row = connection.execute(
            "SELECT * FROM watched_urls WHERE id = ?",
            (url_id,),
        ).fetchone()
        return dict(row) if row else None


def delete_watched_url(url_id):
    with get_connection() as connection:
        cursor = connection.execute(
            "DELETE FROM watched_urls WHERE id = ?",
            (url_id,),
        )
        connection.commit()
        return cursor.rowcount > 0


def update_watch_status(url_id, status, latest_hash=None, error=None, changed=False):
    now = utc_now()
    with get_connection() as connection:
        if changed:
            connection.execute(
                """
                UPDATE watched_urls
                SET last_checked_at = ?, last_changed_at = ?, last_status = ?, last_error = ?, latest_hash = COALESCE(?, latest_hash)
                WHERE id = ?
                """,
                (now, now, status, error, latest_hash, url_id),
            )
        else:
            connection.execute(
                """
                UPDATE watched_urls
                SET last_checked_at = ?, last_status = ?, last_error = ?, latest_hash = COALESCE(?, latest_hash)
                WHERE id = ?
                """,
                (now, status, error, latest_hash, url_id),
            )
        connection.commit()


def get_latest_snapshot(url_id):
    with get_connection() as connection:
        row = connection.execute(
            """
            SELECT * FROM snapshots
            WHERE watched_url_id = ?
            ORDER BY id DESC
            LIMIT 1
            """,
            (url_id,),
        ).fetchone()
        return dict(row) if row else None


def get_snapshot(snapshot_id):
    if snapshot_id is None:
        return None
    with get_connection() as connection:
        row = connection.execute(
            "SELECT * FROM snapshots WHERE id = ?",
            (snapshot_id,),
        ).fetchone()
        return dict(row) if row else None


def save_snapshot(url_id, content_hash, normalized_text, archive_path):
    now = utc_now()
    with get_connection() as connection:
        cursor = connection.execute(
            """
            INSERT INTO snapshots (watched_url_id, content_hash, normalized_text, archive_path, fetched_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (url_id, content_hash, normalized_text, archive_path, now),
        )
        connection.commit()
        return cursor.lastrowid


def list_snapshots(url_id, limit=20):
    with get_connection() as connection:
        rows = connection.execute(
            """
            SELECT id, watched_url_id, content_hash, archive_path, fetched_at,
                   LENGTH(normalized_text) AS text_length
            FROM snapshots
            WHERE watched_url_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (url_id, limit),
        ).fetchall()
        return [dict(row) for row in rows]


def save_change(url_id, previous_snapshot_id, new_snapshot_id, unified_diff, added_lines, removed_lines, summary=None, notified=0):
    now = utc_now()
    with get_connection() as connection:
        cursor = connection.execute(
            """
            INSERT INTO changes (
                watched_url_id,
                previous_snapshot_id,
                new_snapshot_id,
                unified_diff,
                summary,
                added_lines,
                removed_lines,
                detected_at,
                notified
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                url_id,
                previous_snapshot_id,
                new_snapshot_id,
                unified_diff,
                summary,
                added_lines,
                removed_lines,
                now,
                int(notified),
            ),
        )
        connection.commit()
        return cursor.lastrowid


def update_change_notification(change_id, notified, summary=None):
    with get_connection() as connection:
        connection.execute(
            """
            UPDATE changes
            SET notified = ?, summary = COALESCE(?, summary)
            WHERE id = ?
            """,
            (int(notified), summary, change_id),
        )
        connection.commit()


def list_recent_changes(limit=25):
    with get_connection() as connection:
        rows = connection.execute(
            """
            SELECT
                c.*,
                w.name AS watch_name,
                w.url AS watch_url
            FROM changes c
            JOIN watched_urls w ON w.id = c.watched_url_id
            ORDER BY c.id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]


def get_change(change_id):
    with get_connection() as connection:
        row = connection.execute(
            """
            SELECT
                c.*,
                w.name AS watch_name,
                w.url AS watch_url
            FROM changes c
            JOIN watched_urls w ON w.id = c.watched_url_id
            WHERE c.id = ?
            """,
            (change_id,),
        ).fetchone()
        return dict(row) if row else None


def get_dashboard_stats():
    with get_connection() as connection:
        total_urls = connection.execute("SELECT COUNT(*) FROM watched_urls").fetchone()[0]
        total_snapshots = connection.execute("SELECT COUNT(*) FROM snapshots").fetchone()[0]
        total_changes = connection.execute("SELECT COUNT(*) FROM changes").fetchone()[0]
        error_count = connection.execute(
            "SELECT COUNT(*) FROM watched_urls WHERE last_status = 'error'"
        ).fetchone()[0]
        return {
            "total_urls": total_urls,
            "total_snapshots": total_snapshots,
            "total_changes": total_changes,
            "error_count": error_count,
        }
