"""Flat results table: one row per finisher, with the distance beside it."""

from __future__ import annotations

import argparse
import csv
import sqlite3
from pathlib import Path

from runc_scraper.db import connect

VIEW = "results_flat"

COLUMNS = (
    "id",
    "event_id",
    "name",
    "gender",
    "age",
    "bib_number",
    "club",
    "finish_time_seconds",
    "pace_seconds",
    "overall_place",
    "gender_place",
    "age_group_place",
    "event_name",
    "event_date",
    "distance_km",
)

# Race titles often omit the distance ("Садовое кольцо"), while the showcase
# name includes it ("Садовое кольцо 15 км"). Skip the suffix when it is already there.
_EVENT_NAME = """
CASE
    WHEN instr(events.title, events.distance_label) > 0 THEN events.title
    ELSE trim(events.title || ' ' || events.distance_label)
END
"""

_SELECT = f"""
SELECT
    results.id AS id,
    results.event_id AS event_id,
    results.name AS name,
    results.gender AS gender,
    results.age AS age,
    results.bib_number AS bib_number,
    results.club AS club,
    results.finish_time_seconds AS finish_time_seconds,
    results.pace_seconds AS pace_seconds,
    results.overall_place AS overall_place,
    results.gender_place AS gender_place,
    results.age_group_place AS age_group_place,
    {_EVENT_NAME} AS event_name,
    events.event_date AS event_date,
    events.distance_km AS distance_km
FROM results
JOIN events ON events.id = results.event_id
"""


def refresh_results_flat(conn: sqlite3.Connection) -> int:
    existing = conn.execute(
        "SELECT type FROM sqlite_master WHERE name = ?",
        (VIEW,),
    ).fetchone()
    if existing is not None:
        kind = "VIEW" if existing["type"] == "view" else "TABLE"
        conn.execute(f"DROP {kind} IF EXISTS {VIEW}")
    conn.execute(f"CREATE VIEW {VIEW} AS {_SELECT}")
    conn.commit()
    row = conn.execute(f"SELECT COUNT(*) AS n FROM {VIEW}").fetchone()
    return int(row["n"])


def write_csv(conn: sqlite3.Connection, path: Path) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    cursor = conn.execute(f"SELECT * FROM {VIEW} ORDER BY id")
    written = 0
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(COLUMNS)
        for row in cursor:
            writer.writerow("" if value is None else value for value in row)
            written += 1
    return written


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Собрать плоскую витрину результатов results_flat"
    )
    parser.add_argument("--db", default="data/runc.sqlite", help="Путь к файлу SQLite")
    parser.add_argument(
        "--csv",
        help="Дополнительно записать ту же витрину в CSV, например data/results_flat.csv",
    )
    args = parser.parse_args()
    conn = connect(Path(args.db))
    conn.execute("PRAGMA busy_timeout = 60000")
    try:
        count = refresh_results_flat(conn)
        print(f"results_flat: {count} строк")
        if args.csv:
            written = write_csv(conn, Path(args.csv))
            print(f"csv: {args.csv} ({written} строк)")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
