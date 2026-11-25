import tempfile
import unittest
from pathlib import Path

from runc_scraper.db import connect
from runc_scraper.import_xls import (
    collect_protocol_paths,
    load_protocol,
    parse_protocol,
    slugify,
    store_protocol,
)

ROOT = Path(__file__).resolve().parents[1]
REAL_3KM = ROOT / "data" / "kazan" / "2022" / "results_3km.xls"

HEADER = [
    "Место",
    "Номер",
    "Фамилия",
    "Имя",
    "Возраст",
    "Страна",
    "Город",
    "Клуб",
    "Категория",
    "Место в категории",
    "Место М/Ж",
    "Старт",
    "5 км",
    "Финиш",
    "Результат",
    "Индивидуальный результат",
    "Статус",
    "Комментарий",
]


def _protocol_rows() -> list[list[object]]:
    return [
        ["Казанский марафон 2022 10 км"],
        ["15 мая 2022", "", "Количество участников: 4"],
        [],
        [],
        [],
        HEADER,
        [1, "10", "Иванов", "Иван", "30", "Россия", "Казань", "I Love Running", "М 30-34", 1, 1, "", "15:00", "30:14", "30:14", "30:13", "", ""],
        [2, "11", "Петрова", "Анна", "28", "Россия", "Казань", " Нет клуба/No club", "Женщины", 1, 1, "", "20:00", "40:00", "40:00", "39:58", "", ""],
        ["", "12", "Сидоров", "Пётр", "40", "Россия", "", "", "Мужчины", "", "", "", "", "", "", "", "DNS", ""],
        ["", "13", "Кузнецова", "Ольга", "33", "Россия", "", "Клуб", "Женщины", "", "", "", "25:00", "01:30:00", "01:30:00", "01:29:00", "NC", ""],
        [3, "10", "Дубль", "Номер", "31", "Россия", "", "Клуб", "М 30-34", 2, 2, "", "16:00", "31:00", "31:00", "30:59", "", ""],
        ["", "14", "Волков", "Олег", "35", "Россия", "Казань", "I Love Running", "М 30-34", "", "", "", "25:00", "", "", "", "DNF", ""],
        ["", "15", "Орлов", "Илья", "36", "Россия", "", "", "М 30-34", "", "", "", "", "01:44:17", "01:44:17", "01:44:15", "DSQ", ""],
    ]


class ParseProtocolTests(unittest.TestCase):
    def test_older_file_keeps_net_time_and_skips_dns(self) -> None:
        protocol = parse_protocol(_protocol_rows(), source_name="results_10km.xls")
        self.assertEqual(protocol.race_title, "Казанский марафон 2022")
        self.assertEqual(protocol.slug, "kazanskiy_marafon_2022")
        self.assertEqual(protocol.event_date, "2022-05-15")
        self.assertEqual(protocol.distance_label, "10 км")
        self.assertEqual(protocol.distance_km, 10)
        self.assertEqual(protocol.discipline, "run")
        self.assertEqual(protocol.source_distance_id, 1000)
        self.assertEqual(protocol.participants_count, 4)
        self.assertEqual(protocol.skipped, 1)
        self.assertEqual(
            [row.name for row in protocol.finishers],
            ["Иванов Иван", "Петрова Анна", "Кузнецова Ольга", "Дубль Номер", "Волков Олег", "Орлов Илья"],
        )
        ivanov = protocol.finishers[0]
        self.assertEqual(ivanov.bib_number, "10")
        self.assertEqual(ivanov.finish_time_seconds, 30 * 60 + 13)
        self.assertEqual(ivanov.gun_time_seconds, 30 * 60 + 14)
        self.assertEqual(ivanov.gender, "M")
        self.assertEqual(ivanov.age, 30)
        self.assertEqual(ivanov.club, "I Love Running")
        self.assertEqual(ivanov.age_group, "М 30-34")
        self.assertEqual(ivanov.overall_place, 1)
        self.assertEqual(ivanov.gender_place, 1)
        self.assertEqual(ivanov.splits[0].checkpoint, "5 км")
        self.assertEqual(ivanov.splits[0].time_seconds, 15 * 60)
        self.assertEqual(ivanov.splits[0].pace_seconds, 180)
        self.assertIsNone(protocol.finishers[1].club)
        self.assertEqual(protocol.finishers[1].gender, "F")
        self.assertIsNone(protocol.finishers[2].overall_place)
        self.assertEqual(protocol.finishers[3].bib_number, "10~2")
        dnf = protocol.finishers[4]
        self.assertIsNone(dnf.finish_time_seconds)
        self.assertIsNone(dnf.gun_time_seconds)
        self.assertIsNone(dnf.overall_place)
        self.assertEqual(dnf.splits[0].time_seconds, 25 * 60)
        dsq = protocol.finishers[5]
        self.assertEqual(dsq.finish_time_seconds, 1 * 3600 + 44 * 60 + 15)
        self.assertEqual(dsq.gun_time_seconds, 1 * 3600 + 44 * 60 + 17)
        self.assertIsNone(dsq.overall_place)

    def test_newer_file_treats_absolute_time_as_gun_time(self) -> None:
        header = [
            "Место",
            "Номер",
            "Фамилия",
            "Имя",
            "Категория",
            "Место М/Ж",
            "Старт",
            "5,00 км",
            "Финиш",
            "Результат",
            "Абсолютный результат",
            "Статус",
        ]
        rows = [
            ["СберПрайм Казанский марафон 2025 42,2 км"],
            ["3 мая 2025", "", "Количество участников: 1"],
            header,
            [1, "2", "Неделин", "Дмитрий", "М 30-34", "1", "", "15:13", "02:13:15", "02:13:15", "02:13:18", ""],
        ]
        protocol = parse_protocol(rows, source_name="results_42km.xls")
        self.assertEqual(protocol.slug, "sberpraym_kazanskiy_marafon_2025")
        self.assertEqual(protocol.distance_km, 42.2)
        self.assertEqual(protocol.distance_label, "42,2 км")
        self.assertEqual(protocol.source_distance_id, 4220)
        finisher = protocol.finishers[0]
        self.assertEqual(finisher.finish_time_seconds, 2 * 3600 + 13 * 60 + 15)
        self.assertEqual(finisher.gun_time_seconds, 2 * 3600 + 13 * 60 + 18)
        self.assertEqual(finisher.gender, "M")
        self.assertEqual(finisher.splits[0].checkpoint, "5,00 км")
        self.assertEqual(finisher.splits[0].time_seconds, 15 * 60 + 13)

    def test_half_marathon_filename_supplies_distance(self) -> None:
        rows = [
            ["Казанский марафон 2022"],
            ["15 мая 2022"],
            ["Место", "Номер", "Фамилия", "Имя", "Категория", "Результат"],
            [1, "7", "Лукин", "Валери", "Элита Мужчины", "01:08:30"],
        ]
        protocol = parse_protocol(rows, source_name="results_halfmarathon.xls")
        self.assertEqual(protocol.distance_km, 21.1)
        self.assertEqual(protocol.distance_label, "21,1 км")
        self.assertEqual(protocol.finishers[0].gender, "M")
        self.assertEqual(protocol.finishers[0].finish_time_seconds, 1 * 3600 + 8 * 60 + 30)
        self.assertIsNone(protocol.finishers[0].gun_time_seconds)

    def test_walk_in_the_title_is_not_a_run(self) -> None:
        rows = [
            ["Северная ходьба 5 км"],
            ["Место", "Номер", "Фамилия", "Имя", "Категория", "Результат"],
            [1, "1", "Иванова", "Мария", "Женщины", "40:00"],
        ]
        protocol = parse_protocol(rows, source_name="walk.xls")
        self.assertEqual(protocol.discipline, "walk")
        self.assertEqual(protocol.distance_km, 5)
        self.assertEqual(protocol.finishers[0].gender, "F")

    def test_slugify_folds_yo(self) -> None:
        self.assertEqual(slugify("Ёлка 2024"), "elka_2024")


class StoreProtocolTests(unittest.TestCase):
    def test_store_is_idempotent_and_drops_missing_bibs(self) -> None:
        protocol = parse_protocol(_protocol_rows(), source_name="results_10km.xls")
        with tempfile.TemporaryDirectory() as folder:
            conn = connect(Path(folder) / "runc.sqlite")
            store_protocol(conn, protocol, city="Казань", source_url="data/kazan/2022")
            conn.commit()
            store_protocol(conn, protocol, city=None, source_url="data/kazan/2022")
            conn.commit()
            races = conn.execute("SELECT slug, title, city, start_date FROM races").fetchall()
            self.assertEqual(len(races), 1)
            self.assertEqual(races[0]["slug"], "kazanskiy_marafon_2022")
            self.assertEqual(races[0]["city"], "Казань")
            self.assertEqual(races[0]["start_date"], "2022-05-15")
            event = conn.execute("SELECT * FROM events").fetchone()
            self.assertEqual(event["distance_label"], "10 км")
            self.assertEqual(event["city"], "Казань")
            self.assertEqual(event["participants_count"], 4)
            self.assertIsNotNone(event["parsed_at"])
            rows = conn.execute(
                """
                SELECT bib_number, club, finish_time_seconds, pace_seconds,
                       overall_total, gender_total, details_fetched_at
                FROM results
                ORDER BY bib_number
                """
            ).fetchall()
            self.assertEqual([row["bib_number"] for row in rows], ["10", "10~2", "11", "13", "14", "15"])
            volkov = next(row for row in rows if row["bib_number"] == "14")
            self.assertIsNone(volkov["finish_time_seconds"])
            self.assertIsNone(volkov["pace_seconds"])
            ivanov = rows[0]
            self.assertEqual(ivanov["club"], "I Love Running")
            self.assertEqual(ivanov["finish_time_seconds"], 1813)
            self.assertEqual(ivanov["pace_seconds"], 181)
            self.assertEqual(ivanov["overall_total"], 3)
            self.assertEqual(ivanov["gender_total"], 2)
            self.assertIsNotNone(ivanov["details_fetched_at"])
            petrova = next(row for row in rows if row["bib_number"] == "11")
            self.assertIsNone(petrova["club"])
            splits = conn.execute(
                """
                SELECT splits.checkpoint, splits.time_seconds, splits.pace_seconds
                FROM splits
                JOIN results ON results.id = splits.result_id
                WHERE results.bib_number = '10'
                """
            ).fetchall()
            self.assertEqual(splits[0]["checkpoint"], "5 км")
            self.assertEqual(splits[0]["time_seconds"], 900)
            self.assertEqual(splits[0]["pace_seconds"], 180)
            shorter = parse_protocol(_protocol_rows()[:8], source_name="results_10km.xls")
            store_protocol(conn, shorter, city="Казань", source_url="data/kazan/2022")
            conn.commit()
            left = conn.execute("SELECT bib_number FROM results ORDER BY bib_number").fetchall()
            self.assertEqual([row["bib_number"] for row in left], ["10", "11"])
            conn.close()

    def test_two_distances_share_one_race(self) -> None:
        ten = parse_protocol(_protocol_rows(), source_name="results_10km.xls")
        three_rows = [
            ["Казанский марафон 2022 3 км"],
            ["15 мая 2022", "", "Количество участников: 1"],
            ["Место", "Номер", "Фамилия", "Имя", "Категория", "Результат", "Индивидуальный результат"],
            [1, "9", "Иванов", "Иван", "Мужчины", "08:41", "08:39"],
        ]
        three = parse_protocol(three_rows, source_name="results_3km.xls")
        with tempfile.TemporaryDirectory() as folder:
            conn = connect(Path(folder) / "runc.sqlite")
            store_protocol(conn, ten, city="Казань", source_url="data/kazan/2022")
            store_protocol(conn, three, city="Казань", source_url="data/kazan/2022")
            conn.commit()
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM races").fetchone()[0], 1)
            labels = [
                row["distance_label"]
                for row in conn.execute("SELECT distance_label FROM events ORDER BY distance_km")
            ]
            self.assertEqual(labels, ["3 км", "10 км"])
            conn.close()


class RealFileTests(unittest.TestCase):
    @unittest.skipUnless(REAL_3KM.is_file(), "нет протокола Казани 2022, 3 км")
    def test_kazan_2022_3km(self) -> None:
        protocol = load_protocol(REAL_3KM)
        self.assertEqual(protocol.race_title, "Казанский марафон 2022")
        self.assertEqual(protocol.event_date, "2022-05-15")
        self.assertEqual(protocol.distance_km, 3)
        self.assertEqual(protocol.participants_count, 2201)
        self.assertEqual(len(protocol.finishers), 1903)
        self.assertEqual(protocol.skipped, 298)
        dnf = [row for row in protocol.finishers if row.finish_time_seconds is None]
        self.assertEqual(len(dnf), 13)
        winner = protocol.finishers[0]
        self.assertEqual(winner.name, "Большаков Антон")
        self.assertEqual(winner.bib_number, "10069")
        self.assertEqual(winner.finish_time_seconds, 8 * 60 + 39)
        self.assertEqual(winner.gun_time_seconds, 8 * 60 + 41)
        self.assertEqual(winner.gender, "M")
        self.assertEqual(winner.splits[0].checkpoint, "2 км")
        self.assertEqual(winner.splits[0].time_seconds, 5 * 60 + 49)


class CollectPathTests(unittest.TestCase):
    def test_directory_collects_xls_only(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "2022").mkdir()
            (root / "2022" / "results_10km.xls").write_bytes(b"")
            (root / "2022" / "notes.txt").write_text("no", encoding="utf-8")
            (root / ".hidden.xls").write_bytes(b"")
            found = collect_protocol_paths([root])
            self.assertEqual([path.name for path in found], ["results_10km.xls"])


if __name__ == "__main__":
    unittest.main()
