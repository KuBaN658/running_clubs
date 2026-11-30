from __future__ import annotations

import sqlite3
from collections import defaultdict
from contextlib import contextmanager
from pathlib import Path
from statistics import median
from typing import Iterator

from dashboard.build import DEFAULT_CACHE, DEFAULT_SOURCE
from dashboard.normalize import distance_display, fold

AGE_BANDS = ["under_18", "18_24", "25_34", "35_44", "45_54", "55_64", "65_plus", "unknown"]
DISTANCE_GROUPS = ["sprint", "1_5", "6_12", "13_25", "26_45", "45_plus", "unknown"]


class DashboardAPI:
    def __init__(self, source: Path = DEFAULT_SOURCE, cache: Path = DEFAULT_CACHE) -> None:
        self.source = source
        self.cache = cache

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(f"file:{self.cache.resolve()}?mode=ro", uri=True)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
        finally:
            connection.close()

    def meta(self) -> dict:
        with self.connection() as connection:
            metadata = dict(connection.execute("SELECT key, value FROM meta"))
            years = connection.execute("SELECT MIN(year), MAX(year) FROM starts").fetchone()
            cities = [
                row[0]
                for row in connection.execute(
                    "SELECT DISTINCT city FROM starts WHERE city IS NOT NULL ORDER BY city"
                )
            ]
            quality = {
                "raw_rows": int(metadata["raw_rows"]),
                "primary_rows": int(metadata["primary_rows"]),
                "multi_round_rows": int(metadata["multi_round_rows"]),
                "excluded_before_start": int(metadata["excluded_before_start"]),
                "corrected_relay_events": int(metadata["corrected_relay_events"]),
                "clubs": connection.execute("SELECT COUNT(*) FROM clubs").fetchone()[0],
                "athletes": connection.execute("SELECT COUNT(*) FROM athletes").fetchone()[0],
                "rows_with_club": connection.execute(
                    "SELECT COUNT(*) FROM starts WHERE is_primary = 1 AND club_id IS NOT NULL"
                ).fetchone()[0],
            }
        return {
            **metadata,
            "min_year": years[0],
            "max_year": years[1],
            "cities": cities,
            "distance_groups": DISTANCE_GROUPS,
            "age_bands": AGE_BANDS,
            "quality": quality,
        }

    def clubs(self, search: str = "", limit: int = 30) -> list[dict]:
        limit = max(1, min(int(limit), 100))
        key = fold(search)
        with self.connection() as connection:
            rows = connection.execute(
                """
                SELECT c.id, c.name, s.starts, s.athletes, s.first_year, s.last_year
                FROM clubs c JOIN club_stats s ON s.club_id = c.id
                WHERE (? = '' OR c.name_search LIKE ?)
                ORDER BY s.starts DESC, c.name LIMIT ?
                """,
                (key, f"%{key}%", limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def athletes(self, search: str = "", limit: int = 30) -> list[dict]:
        limit = max(1, min(int(limit), 100))
        key = fold(search)
        with self.connection() as connection:
            rows = connection.execute(
                """
                SELECT a.id, a.name, a.gender, a.birth_year,
                       s.starts, s.first_year, s.last_year, c.name AS club
                FROM athletes a
                JOIN athlete_stats s ON s.athlete_id = a.id
                LEFT JOIN clubs c ON c.id = s.main_club_id
                WHERE (? = '' OR a.name_search LIKE ?)
                ORDER BY s.starts DESC, a.name LIMIT ?
                """,
                (key, f"%{key}%", limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def overview(self, params: dict) -> dict:
        where, values = self._where(params)
        with self.connection() as connection:
            summary = dict(
                connection.execute(
                    f"""
                    SELECT COUNT(*) AS starts, COUNT(DISTINCT athlete_id) AS athletes,
                           COUNT(DISTINCT club_id) AS clubs, COUNT(DISTINCT race_id) AS races,
                           SUM(finish_time_seconds IS NOT NULL) AS finishes
                    FROM starts s WHERE {where}
                    """,
                    values,
                ).fetchone()
            )
            annual = self._fetch(
                connection,
                f"""
                SELECT year, COUNT(*) AS starts, COUNT(DISTINCT athlete_id) AS athletes,
                       COUNT(DISTINCT club_id) AS clubs, COUNT(DISTINCT race_id) AS races
                FROM starts s WHERE {where} GROUP BY year ORDER BY year
                """,
                values,
            )
            metric = "athletes" if params.get("club_metric") == "athletes" else "starts"
            top_clubs = self._fetch(
                connection,
                f"""
                SELECT c.id, c.name, COUNT(*) AS starts,
                       COUNT(DISTINCT s.athlete_id) AS athletes
                FROM starts s JOIN clubs c ON c.id = s.club_id
                WHERE {where} AND s.club_id IS NOT NULL
                GROUP BY c.id, c.name ORDER BY {metric} DESC, c.name LIMIT 15
                """,
                values,
            )
            demographics = self._fetch(
                connection,
                f"""
                SELECT age_band, COALESCE(gender, 'unknown') AS gender,
                       COUNT(DISTINCT athlete_id) AS athletes
                FROM starts s WHERE {where} AND athlete_id IS NOT NULL
                GROUP BY age_band, gender
                """,
                values,
            )
            distances = self._fetch(
                connection,
                f"""
                SELECT year, distance_group, COUNT(*) AS starts
                FROM starts s WHERE {where} GROUP BY year, distance_group ORDER BY year
                """,
                values,
            )
            cohorts = self._cohorts(connection, where, values)
        return {
            "summary": summary,
            "annual": annual,
            "top_clubs": top_clubs,
            "demographics": demographics,
            "distances": distances,
            "cohorts": cohorts,
        }

    def club(self, club_id: str, params: dict, *, roster: bool = True) -> dict:
        where, values = self._where({**params, "club_id": club_id})
        with self.connection() as connection:
            club = connection.execute("SELECT id, name FROM clubs WHERE id = ?", (club_id,)).fetchone()
            if club is None:
                raise KeyError("Клуб не найден")
            summary = dict(
                connection.execute(
                    f"""
                    SELECT COUNT(*) AS starts, COUNT(DISTINCT athlete_id) AS athletes,
                           COUNT(DISTINCT race_id) AS races,
                           SUM(finish_time_seconds IS NOT NULL) AS finishes,
                           SUM(overall_place <= 3) AS podiums,
                           COUNT(DISTINCT CASE WHEN overall_place <= 3 THEN athlete_id END) AS medalists
                    FROM starts s WHERE {where}
                    """,
                    values,
                ).fetchone()
            )
            annual = self._fetch(
                connection,
                f"""
                SELECT s.year, COUNT(*) AS starts, COUNT(DISTINCT s.athlete_id) AS athletes,
                       COUNT(DISTINCT CASE WHEN ca.first_year = s.year THEN s.athlete_id END) AS newcomers
                FROM starts s
                LEFT JOIN club_athletes ca ON ca.club_id = s.club_id AND ca.athlete_id = s.athlete_id
                WHERE {where} GROUP BY s.year ORDER BY s.year
                """,
                values,
            )
            demographics = self._fetch(
                connection,
                f"""
                SELECT age_band, COALESCE(gender, 'unknown') AS gender,
                       COUNT(DISTINCT athlete_id) AS athletes
                FROM starts s WHERE {where} AND athlete_id IS NOT NULL
                GROUP BY age_band, gender
                """,
                values,
            )
            distances = self._fetch(
                connection,
                f"""
                SELECT distance_key, COUNT(*) AS starts, COUNT(DISTINCT athlete_id) AS athletes,
                       SUM(finish_time_seconds IS NOT NULL) AS finishes
                FROM starts s WHERE {where}
                GROUP BY distance_key ORDER BY starts DESC
                """,
                values,
            )
            cohorts = self._cohorts(connection, where, values)
            performance_distance = params.get("performance_distance") or self._default_distance(
                connection, where, values
            )
            performance = self._performance(
                connection, where, values, performance_distance
            )
            roster_rows = []
            if roster:
                roster_rows = self._fetch(
                    connection,
                    f"""
                    SELECT a.id, a.name, a.birth_year, COUNT(*) AS starts,
                           MAX(s.year) AS last_year, SUM(s.overall_place <= 3) AS podiums,
                           MIN(s.overall_place) AS best_place
                    FROM starts s JOIN athletes a ON a.id = s.athlete_id
                    WHERE {where} AND s.athlete_id IS NOT NULL
                    GROUP BY a.id, a.name, a.birth_year
                    ORDER BY starts DESC, a.name LIMIT 25
                    """,
                    values,
                )
        return {
            "club": dict(club),
            "summary": summary,
            "annual": annual,
            "demographics": demographics,
            "distances": distances,
            "cohorts": cohorts,
            "performance": performance,
            "performance_distance": performance_distance,
            "roster": roster_rows,
        }

    def compare(self, first: str, second: str, params: dict) -> dict:
        if first == second:
            raise ValueError("Выберите два разных клуба")
        left = self.club(first, params, roster=False)
        right = self.club(second, params, roster=False)
        common = sorted(
            {row["distance_key"] for row in left["distances"] if row["finishes"]}
            & {row["distance_key"] for row in right["distances"] if row["finishes"]},
            key=lambda key: float("inf") if key == "unknown" else float(key),
        )
        selected = params.get("performance_distance")
        if not selected or selected not in common:
            selected = "10" if "10" in common else (common[0] if common else None)
        if selected != left["performance_distance"] or selected != right["performance_distance"]:
            params = {**params, "performance_distance": selected}
            left = self.club(first, params, roster=False)
            right = self.club(second, params, roster=False)
        where, values = self._where({**params, "kind": params.get("kind", "run")})
        where += " AND s.club_id IN (?, ?)"
        with self.connection() as connection:
            shared = self._fetch(
                connection,
                f"""
                SELECT s.race_id, s.race_title, MIN(s.event_date) AS event_date,
                       SUM(s.club_id = ?) AS first_starts,
                       SUM(s.club_id = ?) AS second_starts,
                       COUNT(DISTINCT CASE WHEN s.club_id = ? THEN s.athlete_id END) AS first_athletes,
                       COUNT(DISTINCT CASE WHEN s.club_id = ? THEN s.athlete_id END) AS second_athletes
                FROM starts s WHERE {where}
                GROUP BY s.race_id, s.race_title
                HAVING first_starts > 0 AND second_starts > 0
                ORDER BY event_date DESC LIMIT 40
                """,
                [first, second, first, second, *values, first, second],
            )
        return {
            "first": left,
            "second": right,
            "common_distances": common,
            "performance_distance": selected,
            "shared_races": shared,
        }

    def athlete(self, athlete_id: str, params: dict) -> dict:
        requested = dict(params)
        requested["kind"] = requested.get("kind", "all")
        where, values = self._where({**requested, "athlete_id": athlete_id})
        with self.connection() as connection:
            info = connection.execute(
                """
                SELECT a.id, a.name, a.gender, a.birth_year, s.starts AS total_starts,
                       s.finishes AS total_finishes, s.podiums AS total_podiums,
                       s.first_year, s.last_year, c.name AS main_club
                FROM athletes a JOIN athlete_stats s ON s.athlete_id = a.id
                LEFT JOIN clubs c ON c.id = s.main_club_id WHERE a.id = ?
                """,
                (athlete_id,),
            ).fetchone()
            if info is None:
                raise KeyError("Спортсмен не найден")
            results = self._fetch(
                connection,
                f"""
                SELECT s.result_id, s.event_id, s.race_id, s.race_slug, s.race_title,
                       s.event_label, s.event_date, s.year, s.city, s.distance_key,
                       s.distance_km, s.kind, s.stage, s.finish_time_seconds, s.pace_seconds,
                       s.overall_place, s.overall_total, s.gender_place, s.gender_total,
                       s.age_group, s.age_group_place, s.age_group_total, c.name AS club
                FROM starts s LEFT JOIN clubs c ON c.id = s.club_id
                WHERE {where} ORDER BY s.event_date, s.result_id
                """,
                values,
            )
            annual = self._fetch(
                connection,
                f"""
                SELECT year, COUNT(*) AS starts, SUM(finish_time_seconds IS NOT NULL) AS finishes,
                       SUM(overall_place <= 3) AS podiums
                FROM starts s WHERE {where} GROUP BY year ORDER BY year
                """,
                values,
            )
            clubs = self._fetch(
                connection,
                f"""
                SELECT c.id, c.name, COUNT(*) AS starts, MIN(s.year) AS first_year,
                       MAX(s.year) AS last_year
                FROM starts s JOIN clubs c ON c.id = s.club_id
                WHERE {where} AND s.club_id IS NOT NULL
                GROUP BY c.id, c.name ORDER BY starts DESC
                """,
                values,
            )
        for row in results:
            row["distance_name"] = distance_display(row["distance_key"])
            total = row["overall_total"]
            place = row["overall_place"]
            row["percentile"] = (
                round(100 * (total - place) / (total - 1), 1)
                if total and place and total > 1
                else None
            )
        return {
            "athlete": dict(info),
            "summary": {
                "starts": len(results),
                "finishes": sum(bool(row["finish_time_seconds"]) for row in results),
                "podiums": sum(bool(row["overall_place"] and row["overall_place"] <= 3) for row in results),
                "races": len({row["race_id"] for row in results}),
            },
            "results": results,
            "annual": annual,
            "clubs": clubs,
        }

    def splits(self, result_id: int) -> dict:
        with self.connection() as connection:
            result = connection.execute(
                """
                SELECT s.result_id, s.race_title, s.event_label, s.event_date, s.name
                FROM starts s WHERE s.result_id = ?
                """,
                (result_id,),
            ).fetchone()
        if result is None:
            raise KeyError("Результат не найден")
        connection = sqlite3.connect(f"file:{self.source.resolve()}?mode=ro", uri=True)
        connection.row_factory = sqlite3.Row
        try:
            rows = connection.execute(
                """
                SELECT checkpoint, checkpoint_order, time_seconds, pace_seconds,
                       overall_place, gender_place, age_group_place
                FROM splits WHERE result_id = ? ORDER BY checkpoint_order, id
                """,
                (result_id,),
            ).fetchall()
        finally:
            connection.close()
        return {"result": dict(result), "splits": [dict(row) for row in rows]}

    def _where(self, params: dict) -> tuple[str, list]:
        current = self.meta()["max_year"]
        start = int(params.get("from", 2018))
        end = int(params.get("to", current))
        if start < 2018 or end > current or start > end:
            raise ValueError("Некорректный диапазон лет")
        conditions = ["s.is_primary = 1", "s.year BETWEEN ? AND ?"]
        values: list = [start, end]
        kind = params.get("kind", "run")
        if kind != "all":
            if kind not in {"run", "relay", "walk", "other"}:
                raise ValueError("Неизвестный формат старта")
            conditions.append("s.kind = ?")
            values.append(kind)
        for parameter, column in (
            ("distance_group", "s.distance_group"),
            ("distance_key", "s.distance_key"),
            ("city", "s.city"),
            ("club_id", "s.club_id"),
            ("athlete_id", "s.athlete_id"),
            ("gender", "s.gender"),
        ):
            value = params.get(parameter)
            if value and value != "all":
                conditions.append(f"{column} = ?")
                values.append(value)
        return " AND ".join(conditions), values

    def _cohorts(self, connection: sqlite3.Connection, where: str, values: list) -> list[dict]:
        return self._fetch(
            connection,
            f"""
            WITH filtered AS (
                SELECT DISTINCT s.athlete_id, s.year FROM starts s
                WHERE {where} AND s.athlete_id IS NOT NULL
            ), first AS (
                SELECT athlete_id, MIN(year) AS cohort FROM filtered GROUP BY athlete_id
            ), sizes AS (
                SELECT cohort, COUNT(*) AS size FROM first GROUP BY cohort
            )
            SELECT first.cohort, z.size, f.year, COUNT(*) AS active,
                   ROUND(100.0 * COUNT(*) / z.size, 1) AS share
            FROM filtered f JOIN first ON first.athlete_id = f.athlete_id
            JOIN sizes z ON z.cohort = first.cohort
            GROUP BY first.cohort, f.year ORDER BY first.cohort, f.year
            """,
            values,
        )

    def _default_distance(
        self, connection: sqlite3.Connection, where: str, values: list
    ) -> str | None:
        row = connection.execute(
            f"""
            SELECT distance_key, COUNT(*) AS finishes,
                   MAX(distance_key = '10') AS is_ten
            FROM starts s
            WHERE {where} AND finish_time_seconds IS NOT NULL AND kind = 'run'
                  AND pace_seconds BETWEEN 60 AND 1800
            GROUP BY distance_key ORDER BY is_ten DESC, finishes DESC LIMIT 1
            """,
            values,
        ).fetchone()
        return row["distance_key"] if row else None

    def _performance(
        self,
        connection: sqlite3.Connection,
        where: str,
        values: list,
        distance: str | None,
    ) -> list[dict]:
        if not distance:
            return []
        rows = connection.execute(
            f"""
            SELECT s.year, s.pace_seconds FROM starts s
            WHERE {where} AND s.distance_key = ? AND s.kind = 'run'
                  AND s.pace_seconds BETWEEN 60 AND 1800
            ORDER BY s.year, s.pace_seconds
            """,
            [*values, distance],
        ).fetchall()
        grouped: dict[int, list[int]] = defaultdict(list)
        for row in rows:
            grouped[row["year"]].append(row["pace_seconds"])
        return [
            {"year": year, "median_pace": round(median(values)), "finishers": len(values)}
            for year, values in sorted(grouped.items())
        ]

    @staticmethod
    def _fetch(connection: sqlite3.Connection, query: str, values: list) -> list[dict]:
        return [dict(row) for row in connection.execute(query, values).fetchall()]
