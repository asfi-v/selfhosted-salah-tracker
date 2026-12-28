import json
import os
import secrets
import sqlite3
from datetime import date, datetime, timedelta, timezone
from flask import current_app, g
from werkzeug.security import generate_password_hash

from .config import PRAYER_NAMES

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL COLLATE NOCASE,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS prayer_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    prayer_name TEXT NOT NULL,
    prayer_date TEXT NOT NULL,
    completed INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    UNIQUE(user_id, prayer_name, prayer_date)
);

CREATE INDEX IF NOT EXISTS idx_prayer_logs_user_date
    ON prayer_logs(user_id, prayer_date);

CREATE TABLE IF NOT EXISTS timings_cache (
    cache_key TEXT PRIMARY KEY,
    timings_json TEXT NOT NULL,
    fetched_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS admin_account (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    session_version TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        conn = sqlite3.connect(current_app.config["DATABASE_PATH"], timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        g.db = conn
    return g.db


def close_db(_error=None) -> None:
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def _bootstrap_admin_from_env(conn: sqlite3.Connection) -> None:
    env_user = os.environ.get("ADMIN_USERNAME", "").strip()
    env_pass = os.environ.get("ADMIN_PASSWORD", "")
    if not env_user or len(env_pass) < 8:
        return
    existing = conn.execute("SELECT 1 FROM admin_account WHERE id = 1").fetchone()
    if existing:
        return
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    conn.execute(
        """
        INSERT OR IGNORE INTO admin_account (id, username, password_hash, session_version, updated_at)
        VALUES (1, ?, ?, ?, ?)
        """,
        (env_user[:40], generate_password_hash(env_pass), secrets.token_hex(16), now_iso),
    )


def init_db(db_path: str) -> None:
    conn = sqlite3.connect(db_path, timeout=10)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(SCHEMA_SQL)
        _bootstrap_admin_from_env(conn)
        conn.commit()
    finally:
        conn.close()


def init_app(app) -> None:
    init_db(app.config["DATABASE_PATH"])
    app.teardown_appcontext(close_db)


# --- Admin account helpers ---

def get_admin() -> dict | None:
    row = get_db().execute(
        "SELECT id, username, password_hash, session_version, updated_at FROM admin_account WHERE id = 1"
    ).fetchone()
    return dict(row) if row else None


def create_admin(username: str, password_hash: str, updated_at: str) -> str | None:
    clean = username.strip()[:40]
    if not clean:
        return None
    session_ver = secrets.token_hex(16)
    conn = get_db()
    cur = conn.execute(
        """
        INSERT OR IGNORE INTO admin_account (id, username, password_hash, session_version, updated_at)
        VALUES (1, ?, ?, ?, ?)
        """,
        (clean, password_hash, session_ver, updated_at),
    )
    conn.commit()
    return session_ver if cur.rowcount == 1 else None


def update_admin(username: str, password_hash: str, updated_at: str) -> str | None:
    clean = username.strip()[:40]
    if not clean:
        return None
    session_ver = secrets.token_hex(16)
    conn = get_db()
    cur = conn.execute(
        """
        UPDATE admin_account
        SET username = ?, password_hash = ?, session_version = ?, updated_at = ?
        WHERE id = 1
        """,
        (clean, password_hash, session_ver, updated_at),
    )
    conn.commit()
    return session_ver if cur.rowcount == 1 else None


# --- User helpers ---

def list_users() -> list[dict]:
    rows = get_db().execute(
        "SELECT id, name, created_at FROM users ORDER BY name COLLATE NOCASE ASC"
    ).fetchall()
    return [dict(row) for row in rows]


def get_user(user_id: int) -> dict | None:
    row = get_db().execute(
        "SELECT id, name, created_at FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    return dict(row) if row else None


def get_or_create_user(raw_name: str, created_date_iso: str) -> dict | None:
    clean = " ".join(raw_name.strip().split())[:40]
    if not clean:
        return None
    conn = get_db()
    existing = conn.execute(
        "SELECT id, name, created_at FROM users WHERE name = ?",
        (clean,),
    ).fetchone()
    if existing:
        return dict(existing)

    conn.execute(
        "INSERT INTO users (name, created_at) VALUES (?, ?)",
        (clean, created_date_iso),
    )
    conn.commit()
    created = conn.execute(
        "SELECT id, name, created_at FROM users WHERE name = ?",
        (clean,),
    ).fetchone()
    return dict(created)


def delete_user(user_id: int) -> bool:
    conn = get_db()
    cur = conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
    conn.commit()
    return cur.rowcount > 0


# --- Prayer log helpers ---

def get_user_prayers_for_date(user_id: int, day_iso: str) -> list[dict]:
    conn = get_db()
    rows = conn.execute(
        "SELECT prayer_name, completed, updated_at FROM prayer_logs WHERE user_id = ? AND prayer_date = ?",
        (user_id, day_iso),
    ).fetchall()
    by_name = {row["prayer_name"]: dict(row) for row in rows}
    return [
        {
            "prayer_name": name,
            "completed": int(by_name.get(name, {}).get("completed", 0)),
            "updated_at": by_name.get(name, {}).get("updated_at"),
        }
        for name in PRAYER_NAMES
    ]


def toggle_user_prayer(user_id: int, prayer_name: str, day_iso: str, now_iso: str) -> int:
    conn = get_db()
    existing = conn.execute(
        "SELECT id, completed FROM prayer_logs WHERE user_id = ? AND prayer_name = ? AND prayer_date = ?",
        (user_id, prayer_name, day_iso),
    ).fetchone()

    if existing is None:
        new_value = 1
        conn.execute(
            """
            INSERT INTO prayer_logs (user_id, prayer_name, prayer_date, completed, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (user_id, prayer_name, day_iso, new_value, now_iso),
        )
    else:
        new_value = 0 if int(existing["completed"]) else 1
        conn.execute(
            "UPDATE prayer_logs SET completed = ?, updated_at = ? WHERE id = ?",
            (new_value, now_iso, existing["id"]),
        )
    conn.commit()
    return new_value


def get_household_progress(day_iso: str) -> list[dict]:
    conn = get_db()
    users = list_users()
    if not users:
        return []

    rows = conn.execute(
        "SELECT user_id, prayer_name, completed FROM prayer_logs WHERE prayer_date = ?",
        (day_iso,),
    ).fetchall()

    lookup: dict[tuple[int, str], int] = {
        (row["user_id"], row["prayer_name"]): int(row["completed"]) for row in rows
    }

    summary = []
    for user in users:
        prayers = {name: lookup.get((user["id"], name), 0) for name in PRAYER_NAMES}
        summary.append(
            {
                "user_id": user["id"],
                "name": user["name"],
                "prayers": prayers,
                "completed": sum(prayers.values()),
                "total": len(PRAYER_NAMES),
            }
        )
    return summary


# --- Analytics helpers ---

def get_user_analytics(user_id: int, today: date) -> dict:
    conn = get_db()
    rows = conn.execute(
        """
        SELECT prayer_date, prayer_name, completed
        FROM prayer_logs
        WHERE user_id = ? AND completed = 1
        """,
        (user_id,),
    ).fetchall()

    completed_by_day: dict[str, set[str]] = {}
    for row in rows:
        completed_by_day.setdefault(row["prayer_date"], set()).add(row["prayer_name"])

    last_30 = [today - timedelta(days=offset) for offset in range(29, -1, -1)]
    heatmap = {}
    per_prayer_totals = {}
    total_possible = len(last_30) * len(PRAYER_NAMES)
    total_completed_30 = 0

    for name in PRAYER_NAMES:
        entries = []
        count_for_prayer = 0
        for d in last_30:
            iso = d.isoformat()
            done = 1 if name in completed_by_day.get(iso, set()) else 0
            if done:
                count_for_prayer += 1
                total_completed_30 += 1
            entries.append({"date": iso, "label": d.strftime("%b %d"), "completed": done})
        heatmap[name] = entries
        per_prayer_totals[name] = {
            "completed": count_for_prayer,
            "total": len(last_30),
            "pct": round((count_for_prayer / len(last_30)) * 100),
        }

    last_7 = [today - timedelta(days=offset) for offset in range(6, -1, -1)]
    trend_7 = []
    for d in last_7:
        iso = d.isoformat()
        count = len(completed_by_day.get(iso, set()))
        trend_7.append(
            {
                "date": iso,
                "day": d.strftime("%a"),
                "short": d.strftime("%a")[0],
                "total": count,
            }
        )

    full_days = {
        date.fromisoformat(day_iso)
        for day_iso, prayers in completed_by_day.items()
        if len(prayers) == len(PRAYER_NAMES)
    }

    current_streak = 0
    cursor = today if today in full_days else today - timedelta(days=1)
    while cursor in full_days:
        current_streak += 1
        cursor -= timedelta(days=1)

    best_streak = 0
    running = 0
    prev_day = None
    for d in sorted(full_days):
        if prev_day is not None and (d - prev_day).days == 1:
            running += 1
        else:
            running = 1
        if running > best_streak:
            best_streak = running
        prev_day = d

    return {
        "heatmap": heatmap,
        "per_prayer": per_prayer_totals,
        "trend_7": trend_7,
        "current_streak": current_streak,
        "best_streak": best_streak,
        "completion_30_pct": round((total_completed_30 / total_possible) * 100) if total_possible else 0,
        "completed_30_count": total_completed_30,
        "possible_30_count": total_possible,
        "today_count": len(completed_by_day.get(today.isoformat(), set())),
        "date_headers": [d.strftime("%d") for d in last_30],
    }


def get_family_7day_analytics(today: date) -> dict:
    users = list_users()
    last_7 = [today - timedelta(days=offset) for offset in range(6, -1, -1)]
    date_isos = [d.isoformat() for d in last_7]
    day_labels = [{"iso": d.isoformat(), "day": d.strftime("%a"), "short": d.strftime("%a")[0]} for d in last_7]

    if not users:
        return {
            "days": day_labels,
            "members": [],
            "family_total": 0,
            "family_possible": 0,
            "family_pct": 0,
            "daily_totals": [{"day": d.strftime("%a"), "completed": 0, "possible": 0} for d in last_7],
            "per_prayer": [{"name": p, "completed": 0, "possible": 0, "pct": 0} for p in PRAYER_NAMES],
        }

    rows = get_db().execute(
        "SELECT user_id, prayer_date, prayer_name FROM prayer_logs WHERE completed = 1"
    ).fetchall()

    by_user_day: dict[int, dict[str, set[str]]] = {}
    for row in rows:
        by_user_day.setdefault(row["user_id"], {}).setdefault(row["prayer_date"], set()).add(
            row["prayer_name"]
        )

    members = []
    daily_counts = {iso: 0 for iso in date_isos}
    prayer_counts = {p: 0 for p in PRAYER_NAMES}
    family_total = 0

    for user in users:
        u_days = by_user_day.get(user["id"], {})
        grid = []
        u_total = 0
        for iso in date_isos:
            done_set = u_days.get(iso, set())
            day_vec = [1 if p in done_set else 0 for p in PRAYER_NAMES]
            grid.append(day_vec)
            day_sum = sum(day_vec)
            u_total += day_sum
            daily_counts[iso] += day_sum
            for p in PRAYER_NAMES:
                if p in done_set:
                    prayer_counts[p] += 1

        full_days = {
            date.fromisoformat(day_iso)
            for day_iso, pset in u_days.items()
            if len(pset) == len(PRAYER_NAMES)
        }
        streak = 0
        cursor = today if today in full_days else today - timedelta(days=1)
        while cursor in full_days:
            streak += 1
            cursor -= timedelta(days=1)

        family_total += u_total
        possible_u = len(last_7) * len(PRAYER_NAMES)
        members.append(
            {
                "name": user["name"],
                "total": u_total,
                "possible": possible_u,
                "pct": round((u_total / possible_u) * 100) if possible_u else 0,
                "today_count": len(u_days.get(today.isoformat(), set())),
                "streak": streak,
                "grid": grid,
            }
        )

    members.sort(key=lambda m: (-m["total"], -m["streak"], m["name"].lower()))
    n_users = len(users)
    family_possible = n_users * len(last_7) * len(PRAYER_NAMES)

    return {
        "days": day_labels,
        "members": members,
        "family_total": family_total,
        "family_possible": family_possible,
        "family_pct": round((family_total / family_possible) * 100) if family_possible else 0,
        "daily_totals": [
            {"day": d.strftime("%a"), "completed": daily_counts[d.isoformat()], "possible": n_users * len(PRAYER_NAMES)}
            for d in last_7
        ],
        "per_prayer": [
            {
                "name": p,
                "completed": prayer_counts[p],
                "possible": n_users * len(last_7),
                "pct": round((prayer_counts[p] / (n_users * len(last_7))) * 100) if n_users else 0,
            }
            for p in PRAYER_NAMES
        ],
    }


# --- Timings cache helpers ---

def get_cached_timings(cache_key: str) -> dict | None:
    row = get_db().execute(
        "SELECT timings_json FROM timings_cache WHERE cache_key = ?",
        (cache_key,),
    ).fetchone()
    if not row:
        return None
    try:
        data = json.loads(row["timings_json"])
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        return None


def set_cached_timings(cache_key: str, timings: dict, fetched_at: str) -> None:
    conn = get_db()
    conn.execute(
        """
        INSERT INTO timings_cache (cache_key, timings_json, fetched_at)
        VALUES (?, ?, ?)
        ON CONFLICT(cache_key) DO UPDATE SET
            timings_json = excluded.timings_json,
            fetched_at = excluded.fetched_at
        """,
        (cache_key, json.dumps(timings), fetched_at),
    )
    conn.execute(
        """
        DELETE FROM timings_cache
        WHERE cache_key NOT IN (
            SELECT cache_key FROM timings_cache ORDER BY fetched_at DESC LIMIT 90
        )
        """
    )
    conn.commit()
