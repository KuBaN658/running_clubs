import tempfile
import unittest
from pathlib import Path

from runc_scraper.db import apply_details, connect, upsert_event, upsert_finisher, upsert_race


class DatabaseTests(unittest.TestCase):
    def test_upsert_keeps_detail_fields(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            conn = connect(Path(folder) / "runc.sqlite")
            race_id = upsert_race(
                conn,
                slug="big_run_fest_2026",
                title="БОЛЬШОЙ ФЕСТИВАЛЬ БЕГА",
                city="Москва",
                start_date="2026-08-23",
                end_date=None,
                source_url="https://results.runc.run/event/big_run_fest_2026/overview/",
            )
            event_id = upsert_event(
                conn,
                race_id=race_id,
                source_distance_id=520,
                title="БОЛЬШОЙ ФЕСТИВАЛЬ БЕГА",
                event_date="2026-08-23",
                city="Москва",
                distance_km=10,
                distance_label="10 км",
                discipline="run",
            )
            result_id = upsert_finisher(
                conn,
                event_id=event_id,
                name="Ахмадеев Ринас",
                gender="M",
                age=37,
                bib_number="268",
                country="Россия",
                pace_seconds=177,
                finish_time_seconds=1761,
                overall_place=1,
            )
            apply_details(
                conn,
                result_id,
                name="Ахмадеев Ринас",
                gender="M",
                age=37,
                country="Россия",
                club="CloudG",
                age_group=None,
                finish_time_seconds=1761,
                gun_time_seconds=1761,
                pace_seconds=177,
                overall_place=1,
                overall_total=6124,
                gender_place=1,
                gender_total=4285,
                age_group_place=4,
                age_group_total=None,
                gun_place=1,
                gun_total=6124,
                splits=[
                    {
                        "checkpoint": "5KM",
                        "checkpoint_order": 1,
                        "time_seconds": 878,
                        "pace_seconds": 176,
                        "overall_place": 1,
                        "gender_place": 1,
                        "age_group_place": 3,
                    }
                ],
            )
            again = upsert_finisher(
                conn,
                event_id=event_id,
                name="Ахмадеев Ринас",
                gender="M",
                age=37,
                bib_number="268",
                country="Россия",
                pace_seconds=178,
                finish_time_seconds=1770,
                overall_place=2,
            )
            self.assertEqual(again, result_id)
            stored = conn.execute("SELECT * FROM results WHERE id = ?", (result_id,)).fetchone()
            self.assertEqual(stored["club"], "CloudG")
            self.assertEqual(stored["gender_place"], 1)
            self.assertEqual(stored["gun_time_seconds"], 1761)
            self.assertEqual(stored["finish_time_seconds"], 1770)
            self.assertEqual(stored["overall_place"], 2)
            splits = conn.execute(
                "SELECT checkpoint, time_seconds FROM splits WHERE result_id = ?",
                (result_id,),
            ).fetchall()
            self.assertEqual(splits[0]["checkpoint"], "5KM")
            self.assertEqual(splits[0]["time_seconds"], 878)
            same_event = upsert_event(
                conn,
                race_id=race_id,
                source_distance_id=520,
                title="БОЛЬШОЙ ФЕСТИВАЛЬ БЕГА",
                event_date="2026-08-23",
                city="Москва",
                distance_km=10,
                distance_label="10 км",
                discipline="run",
            )
            self.assertEqual(same_event, event_id)
            conn.close()

    def test_upsert_normalizes_race_and_event_titles(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            conn = connect(Path(folder) / "runc.sqlite")
            race_id = upsert_race(
                conn,
                slug="moscow_marathon_10_km2026",
                title="СберПрайм Московский Марафон 10 км",
                city="Москва",
                start_date="2026-09-20",
                end_date=None,
                source_url="https://results.runc.run/event/moscow_marathon_10_km2026/overview/",
            )
            event_id = upsert_event(
                conn,
                race_id=race_id,
                source_distance_id=600,
                title="СберПрайм Московский Марафон 10 км",
                event_date="2026-09-20",
                city="Москва",
                distance_km=10,
                distance_label="10 км",
                discipline="run",
            )
            race_title = conn.execute(
                "SELECT title FROM races WHERE id = ?", (race_id,)
            ).fetchone()["title"]
            event_title = conn.execute(
                "SELECT title FROM events WHERE id = ?", (event_id,)
            ).fetchone()["title"]
            self.assertEqual(race_title, "Московский марафон")
            self.assertEqual(event_title, "Московский марафон")
            conn.close()


if __name__ == "__main__":
    unittest.main()
