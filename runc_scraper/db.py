"""SQLite storage for races, distances, results, and splits."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from runc_scraper.titles import normalize_race_title

SCHEMA = """
CREATE TABLE IF NOT EXISTS races (
    id INTEGER PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    city TEXT,
    start_date TEXT,
    end_date TEXT,
    source_url TEXT NOT NULL,
    discovered_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    race_id INTEGER NOT NULL REFERENCES races(id) ON DELETE CASCADE,
    source_distance_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    event_date TEXT,
    city TEXT,
    distance_km REAL,
    distance_label TEXT NOT NULL,
    discipline TEXT NOT NULL,
    participants_count INTEGER,
    parsed_at TEXT,
    UNIQUE (race_id, source_distance_id)
);

CREATE TABLE IF NOT EXISTS results (
    id INTEGER PRIMARY KEY,
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    gender TEXT,
    age INTEGER,
    bib_number TEXT NOT NULL,
    club TEXT,
    age_group TEXT,
    finish_time_seconds INTEGER,
    gun_time_seconds INTEGER,
    pace_seconds INTEGER,
    overall_place INTEGER,
    overall_total INTEGER,
    gender_place INTEGER,
    gender_total INTEGER,
    age_group_place INTEGER,
    age_group_total INTEGER,
    gun_place INTEGER,
    gun_total INTEGER,
    country TEXT,
    details_fetched_at TEXT,
    UNIQUE (event_id, bib_number)
);

CREATE TABLE IF NOT EXISTS splits (
    id INTEGER PRIMARY KEY,
    result_id INTEGER NOT NULL REFERENCES results(id) ON DELETE CASCADE,
    checkpoint TEXT NOT NULL,
    checkpoint_order INTEGER NOT NULL,
    time_seconds INTEGER,
    pace_seconds INTEGER,
    overall_place INTEGER,
    gender_place INTEGER,
    age_group_place INTEGER,
    UNIQUE (result_id, checkpoint)
);

CREATE INDEX IF NOT EXISTS idx_events_event_date ON events(event_date);
CREATE INDEX IF NOT EXISTS idx_events_parsed_at ON events(parsed_at);
CREATE INDEX IF NOT EXISTS idx_results_event_id ON results(event_id);
CREATE INDEX IF NOT EXISTS idx_results_name ON results(name);
CREATE INDEX IF NOT EXISTS idx_results_club ON results(club);
CREATE INDEX IF NOT EXISTS idx_results_club_name ON results(club, name);
CREATE INDEX IF NOT EXISTS idx_splits_result_id ON splits(result_id);
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(SCHEMA)
    return conn


def upsert_race(
    conn: sqlite3.Connection,
    *,
    slug: str,
    title: str,
    city: str | None,
    start_date: str | None,
    end_date: str | None,
    source_url: str,
) -> int:
    title = normalize_race_title(title)
    row = conn.execute(
        """
        INSERT INTO races (slug, title, city, start_date, end_date, source_url, discovered_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(slug) DO UPDATE SET
            title = excluded.title,
            city = excluded.city,
            start_date = excluded.start_date,
            end_date = excluded.end_date,
            source_url = excluded.source_url
        RETURNING id
        """,
        (slug, title, city, start_date, end_date, source_url, utc_now()),
    ).fetchone()
    return int(row["id"])


def upsert_event(
    conn: sqlite3.Connection,
    *,
    race_id: int,
    source_distance_id: int,
    title: str,
    event_date: str | None,
    city: str | None,
    distance_km: float | None,
    distance_label: str,
    discipline: str,
) -> int:
    title = normalize_race_title(title)
    row = conn.execute(
        """
        INSERT INTO events (
            race_id, source_distance_id, title, event_date, city,
            distance_km, distance_label, discipline
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(race_id, source_distance_id) DO UPDATE SET
            title = excluded.title,
            event_date = excluded.event_date,
            city = excluded.city,
            distance_km = excluded.distance_km,
            distance_label = excluded.distance_label,
            discipline = excluded.discipline
        RETURNING id
        """,
        (
            race_id,
            source_distance_id,
            title,
            event_date,
            city,
            distance_km,
            distance_label,
            discipline,
        ),
    ).fetchone()
    return int(row["id"])


def set_participants_count(conn: sqlite3.Connection, event_id: int, count: int | None) -> None:
    if count is None:
        return
    conn.execute(
        "UPDATE events SET participants_count = ? WHERE id = ?",
        (count, event_id),
    )


def mark_event_parsed(conn: sqlite3.Connection, event_id: int) -> None:
    conn.execute(
        "UPDATE events SET parsed_at = ? WHERE id = ?",
        (utc_now(), event_id),
    )


def event_row(conn: sqlite3.Connection, event_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
    if row is None:
        raise KeyError(event_id)
    return row


def upsert_finisher(
    conn: sqlite3.Connection,
    *,
    event_id: int,
    name: str,
    gender: str | None,
    age: int | None,
    bib_number: str,
    country: str | None,
    pace_seconds: int | None,
    finish_time_seconds: int | None,
    overall_place: int | None,
) -> int:
    row = conn.execute(
        """
        INSERT INTO results (
            event_id, name, gender, age, bib_number, country,
            pace_seconds, finish_time_seconds, overall_place
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(event_id, bib_number) DO UPDATE SET
            name = excluded.name,
            gender = excluded.gender,
            age = excluded.age,
            country = excluded.country,
            pace_seconds = excluded.pace_seconds,
            finish_time_seconds = excluded.finish_time_seconds,
            overall_place = excluded.overall_place
        RETURNING id
        """,
        (
            event_id,
            name,
            gender,
            age,
            bib_number,
            country,
            pace_seconds,
            finish_time_seconds,
            overall_place,
        ),
    ).fetchone()
    return int(row["id"])


def apply_details(
    conn: sqlite3.Connection,
    result_id: int,
    *,
    name: str | None,
    gender: str | None,
    age: int | None,
    country: str | None,
    club: str | None,
    age_group: str | None,
    finish_time_seconds: int | None,
    gun_time_seconds: int | None,
    pace_seconds: int | None,
    overall_place: int | None,
    overall_total: int | None,
    gender_place: int | None,
    gender_total: int | None,
    age_group_place: int | None,
    age_group_total: int | None,
    gun_place: int | None,
    gun_total: int | None,
    splits: list[dict],
) -> None:
    conn.execute(
        """
        UPDATE results SET
            name = COALESCE(?, name),
            gender = COALESCE(?, gender),
            age = COALESCE(?, age),
            country = COALESCE(?, country),
            club = ?,
            age_group = ?,
            finish_time_seconds = COALESCE(?, finish_time_seconds),
            gun_time_seconds = ?,
            pace_seconds = COALESCE(?, pace_seconds),
            overall_place = COALESCE(?, overall_place),
            overall_total = ?,
            gender_place = ?,
            gender_total = ?,
            age_group_place = ?,
            age_group_total = ?,
            gun_place = ?,
            gun_total = ?,
            details_fetched_at = ?
        WHERE id = ?
        """,
        (
            name,
            gender,
            age,
            country,
            club,
            age_group,
            finish_time_seconds,
            gun_time_seconds,
            pace_seconds,
            overall_place,
            overall_total,
            gender_place,
            gender_total,
            age_group_place,
            age_group_total,
            gun_place,
            gun_total,
            utc_now(),
            result_id,
        ),
    )
    conn.execute("DELETE FROM splits WHERE result_id = ?", (result_id,))
    conn.executemany(
        """
        INSERT INTO splits (
            result_id, checkpoint, checkpoint_order, time_seconds, pace_seconds,
            overall_place, gender_place, age_group_place
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                result_id,
                split["checkpoint"],
                split["checkpoint_order"],
                split["time_seconds"],
                split["pace_seconds"],
                split["overall_place"],
                split["gender_place"],
                split["age_group_place"],
            )
            for split in splits
        ],
    )


def mark_details_missing(conn: sqlite3.Connection, result_id: int) -> None:
    """Remember a card that the site does not publish, so the next run skips it."""
    conn.execute(
        "UPDATE results SET details_fetched_at = ? WHERE id = ?",
        (utc_now(), result_id),
    )


def pending_details(
    conn: sqlite3.Connection,
    event_id: int,
    *,
    refresh: bool,
) -> list[sqlite3.Row]:
    if refresh:
        query = """
            SELECT id, bib_number FROM results
            WHERE event_id = ?
            ORDER BY overall_place IS NULL, overall_place, bib_number
        """
    else:
        query = """
            SELECT id, bib_number FROM results
            WHERE event_id = ? AND details_fetched_at IS NULL
            ORDER BY overall_place IS NULL, overall_place, bib_number
        """
    return list(conn.execute(query, (event_id,)))
