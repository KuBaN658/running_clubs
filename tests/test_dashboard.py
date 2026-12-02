import sqlite3
import tempfile
import unittest
from pathlib import Path

from dashboard.api import DashboardAPI
from dashboard.build import build_dashboard, needs_build
from dashboard.normalize import (
    ClubNormalizer,
    base_category,
    classify_kind,
    cluster_birth_years,
    distance_key,
    parse_distance,
    stage_of,
)
from runc_scraper.db import connect, upsert_event, upsert_finisher, upsert_race


class NormalizationTests(unittest.TestCase):
    def test_fox_hill_age_ranges_keep_distance(self) -> None:
        self.assertEqual(parse_distance("6 км (Ж20-22, Ж23-34)", None), 6)
        self.assertEqual(parse_distance("8 км (М20-22, М23-34)", None), 8)
        self.assertEqual(base_category("6 км (Ж20-22, Ж23-34)"), "")
        self.assertEqual(base_category("6 км (М35+)"), "")

    def test_relay_legs_are_converted_to_total_distance(self) -> None:
        self.assertEqual(parse_distance("Эстафета 4 х 1 км", 1), 4)

    def test_standard_distances_are_aligned(self) -> None:
        self.assertEqual(distance_key(21.0975), "21.1")
        self.assertEqual(distance_key(21.1), "21.1")
        self.assertEqual(distance_key(42.195), "42.2")

    def test_team_and_mislabeled_individual_relays_are_separated(self) -> None:
        self.assertEqual(classify_kind("relay", total=60, with_age=0, with_gender=0), "relay")
        self.assertEqual(classify_kind("relay", total=100, with_age=99, with_gender=100), "run")

    def test_stage_and_competition_category(self) -> None:
        self.assertEqual(stage_of("60 м финал (жен.)"), "final")
        self.assertEqual(stage_of("60 м отборочный (жен.)"), "qualification")
        self.assertEqual(stage_of("60 м полуфинал (жен.)"), "semifinal")
        self.assertEqual(base_category("60 м финал (жен.)"), base_category("60 м отборочный (жен.)"))

    def test_club_aliases_are_conservative(self) -> None:
        normalizer = ClubNormalizer(Path("dashboard/club_aliases.json"))
        first, _ = normalizer.normalize("RUNLABClub")
        second, _ = normalizer.normalize("Беговой клуб Runlab")
        unrelated, _ = normalizer.normalize("Runlab Moscow")
        self.assertEqual(first, second)
        self.assertNotEqual(first, unrelated)

    def test_birth_year_intervals_join_one_person_and_split_disjoint_people(self) -> None:
        one = cluster_birth_years([(1, 2025, 30), (2, 2026, 31)])
        self.assertEqual(len(one), 1)
        self.assertEqual(one[0][0], 1994)
        two = cluster_birth_years([(1, 2025, 45), (2, 2025, 25)])
        self.assertEqual(len(two), 2)


class DashboardBuildTests(unittest.TestCase):
    def test_build_selects_final_and_normalizes_event_types(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "source.sqlite"
            cache = root / "cache.sqlite"
            connection = connect(source)
            race_id = upsert_race(
                connection,
                slug="speed",
                title="Скорость",
                city="Москва",
                start_date="2026-11-21",
                end_date=None,
                source_url="https://results.runc.run/event/speed/overview/",
            )
            qualification = upsert_event(
                connection, race_id=race_id, source_distance_id=1,
                title="Скорость", event_date="2026-11-21", city="Москва",
                distance_km=.06, distance_label="60 м отборочный (жен.)", discipline="run",
            )
            final = upsert_event(
                connection, race_id=race_id, source_distance_id=2,
                title="Скорость", event_date="2026-11-21", city="Москва",
                distance_km=.06, distance_label="60 м финал (жен.)", discipline="run",
            )
            upsert_finisher(
                connection, event_id=qualification, name="Баранова Анна", gender="F", age=26,
                bib_number="1", country="Россия", pace_seconds=None,
                finish_time_seconds=7, overall_place=1,
            )
            final_id = upsert_finisher(
                connection, event_id=final, name="Баранова Анна", gender="F", age=26,
                bib_number="1", country="Россия", pace_seconds=None,
                finish_time_seconds=8, overall_place=2,
            )
            previous_race = upsert_race(
                connection, slug="speed-2025", title="Скорость", city="Москва",
                start_date="2025-11-21", end_date=None,
                source_url="https://results.runc.run/event/speed-2025/overview/",
            )
            previous_event = upsert_event(
                connection, race_id=previous_race, source_distance_id=1,
                title="Скорость", event_date="2025-11-21", city="Москва",
                distance_km=.06, distance_label="60 м (жен.)", discipline="run",
            )
            upsert_finisher(
                connection, event_id=previous_event, name="Сидорова Анна", gender="F", age=30,
                bib_number="1", country="Россия", pace_seconds=None,
                finish_time_seconds=9, overall_place=1,
            )
            color_race = upsert_race(
                connection, slug="color-2025", title="Красочный забег", city="Москва",
                start_date="2025-11-22", end_date=None,
                source_url="https://results.runc.run/event/color-2025/overview/",
            )
            color_event = upsert_event(
                connection, race_id=color_race, source_distance_id=1,
                title="Красочный забег", event_date="2025-11-22", city="Москва",
                distance_km=5.0, distance_label="5 км", discipline="run",
            )
            upsert_finisher(
                connection, event_id=color_event, name="Иванов Иван", gender="M", age=30,
                bib_number="1", country="Россия", pace_seconds=None,
                finish_time_seconds=1200, overall_place=1,
            )
            relay_race = upsert_race(
                connection, slug="relay", title="Эстафета", city="Москва",
                start_date="2026-11-22", end_date=None,
                source_url="https://results.runc.run/event/relay/overview/",
            )
            relay = upsert_event(
                connection, race_id=relay_race, source_distance_id=3,
                title="Эстафета", event_date="2026-11-22", city="Москва",
                distance_km=None, distance_label="Эстафета 4 х 1 км", discipline="relay",
            )
            connection.execute("UPDATE results SET club = 'Runlab' WHERE id = ?", (final_id,))
            upsert_finisher(
                connection, event_id=relay, name="Команда 1", gender=None, age=None,
                bib_number="team", country=None, pace_seconds=None,
                finish_time_seconds=1000, overall_place=1,
            )
            connection.commit()
            connection.close()

            self.assertTrue(build_dashboard(source, cache, force=True))
            self.assertFalse(needs_build(source, cache))
            stored = sqlite3.connect(cache)
            stored.row_factory = sqlite3.Row
            primary = stored.execute(
                "SELECT * FROM starts WHERE kind = 'run' AND is_primary = 1 AND year = 2026"
            ).fetchall()
            self.assertEqual(len(primary), 1)
            self.assertEqual(primary[0]["result_id"], final_id)
            self.assertEqual(primary[0]["stage"], "final")
            team = stored.execute("SELECT * FROM starts WHERE kind = 'relay'").fetchone()
            self.assertEqual(team["distance_km"], 4)
            self.assertIsNone(team["athlete_id"])
            self.assertIsNotNone(team["club_id"])
            club_id = primary[0]["club_id"]
            stored.close()

            api = DashboardAPI(source, cache)
            overview = api.overview({"from": "2026", "to": "2026"})
            self.assertEqual(
                overview["summary"],
                {"starts": 1, "athletes": 1, "clubs": 1, "races": 1, "finishes": 1},
            )
            self.assertEqual(overview["top_clubs"][0]["starts"], 1)
            self.assertEqual(overview["demographics"][0]["athletes"], 1)
            self.assertEqual(overview["cohorts"][0]["share"], 100.0)
            self.assertEqual(
                overview["races"],
                [{"race_title": "Скорость", "starts": 1, "editions": 1}],
            )
            self.assertEqual(
                api.overview({})["races"],
                [{"race_title": "Скорость", "starts": 2, "editions": 2}],
            )
            self.assertEqual(
                api.overview({"from": "2026", "to": "2026", "gender": "M"})["summary"]["starts"],
                1,
            )

            profile = api.club(club_id, {"from": "2026", "to": "2026"})
            self.assertEqual(profile["summary"]["podiums"], 1)
            self.assertEqual(profile["summary"]["medalists"], 1)
            self.assertEqual(profile["annual"][0]["newcomers"], 1)
            self.assertEqual(profile["performance"][0]["median_pace"], 133)
            self.assertEqual(profile["roster"][0]["starts"], 1)
            self.assertEqual(
                api.club(club_id, {"from": "2026", "to": "2026", "gender": "M"})["summary"]["starts"],
                0,
            )


    def test_club_top_events_adds_year_and_disambiguates_repeated_names(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "source.sqlite"
            cache = root / "cache.sqlite"
            connection = connect(source)
            editions = [
                ("speed-2025", "2025-11-21", [("Петров Пётр", 30)]),
                ("speed-2026-11", "2026-11-21", [("Петров Пётр", 31), ("Иванов Иван", 30)]),
                (
                    "speed-2026-12", "2026-12-12",
                    [("Петров Пётр", 31), ("Иванов Иван", 30), ("Сидоров Олег", 28)],
                ),
            ]
            for slug, event_date, athletes in editions:
                race_id = upsert_race(
                    connection, slug=slug, title="Скорость", city="Москва",
                    start_date=event_date, end_date=None,
                    source_url=f"https://results.runc.run/event/{slug}/overview/",
                )
                event_id = upsert_event(
                    connection, race_id=race_id, source_distance_id=1,
                    title="Скорость", event_date=event_date, city="Москва",
                    distance_km=10.0, distance_label="10 км", discipline="run",
                )
                for index, (name, age) in enumerate(athletes, start=1):
                    upsert_finisher(
                        connection, event_id=event_id, name=name, gender="M", age=age,
                        bib_number=str(index), country="Россия", pace_seconds=300,
                        finish_time_seconds=3000, overall_place=index,
                    )
                connection.execute(
                    "UPDATE results SET club = 'Runlab' WHERE event_id = ?", (event_id,)
                )
                if slug == "speed-2026-12":
                    extra_event = upsert_event(
                        connection, race_id=race_id, source_distance_id=2,
                        title="Скорость", event_date=event_date, city="Москва",
                        distance_km=5.0, distance_label="5 км", discipline="run",
                    )
                    upsert_finisher(
                        connection, event_id=extra_event, name="Петров Пётр", gender="M", age=31,
                        bib_number="1", country="Россия", pace_seconds=300,
                        finish_time_seconds=1500, overall_place=1,
                    )
                    connection.execute(
                        "UPDATE results SET club = 'Runlab' WHERE event_id = ?", (extra_event,)
                    )
            connection.commit()
            connection.close()

            self.assertTrue(build_dashboard(source, cache, force=True))
            api = DashboardAPI(source, cache)
            club_id = api.clubs("Runlab")[0]["id"]
            events = api.club(club_id, {"from": "2025", "to": "2026"})["top_events"]
            self.assertEqual(
                [(row["label"], row["athletes"], row["starts"]) for row in events],
                [
                    ("Скорость · декабрь 2026", 3, 4),
                    ("Скорость · ноябрь 2026", 2, 2),
                    ("Скорость · 2025", 1, 1),
                ],
            )

    def test_build_tolerates_results_without_places(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "source.sqlite"
            cache = root / "cache.sqlite"
            connection = connect(source)
            race_id = upsert_race(
                connection,
                slug="plain",
                title="Забег",
                city="Москва",
                start_date="2026-11-21",
                end_date=None,
                source_url="https://results.runc.run/event/plain/overview/",
            )
            event = upsert_event(
                connection, race_id=race_id, source_distance_id=1,
                title="Забег", event_date="2026-11-21", city="Москва",
                distance_km=10.0, distance_label="10 км", discipline="run",
            )
            result_id = upsert_finisher(
                connection, event_id=event, name="Иванов Иван", gender="M", age=30,
                bib_number="1", country="Россия", pace_seconds=None,
                finish_time_seconds=None, overall_place=None,
            )
            connection.execute("UPDATE results SET club = 'Runlab' WHERE id = ?", (result_id,))
            connection.commit()
            connection.close()

            self.assertTrue(build_dashboard(source, cache, force=True))
            stored = sqlite3.connect(cache)
            stored.row_factory = sqlite3.Row
            roster = stored.execute(
                "SELECT podiums, best_place FROM club_roster_yearly"
            ).fetchall()
            stored.close()
            self.assertTrue(roster)
            for row in roster:
                self.assertEqual(row["podiums"], 0)
                self.assertIsNone(row["best_place"])


if __name__ == "__main__":
    unittest.main()
