import unittest
from pathlib import Path

from runc_scraper.parse import (
    finishers_page_url,
    parse_athlete_card,
    parse_clock,
    parse_distance_label,
    parse_event_page,
    parse_finishers_page,
    parse_race_list,
    parse_ru_date,
)
from runc_scraper.titles import normalize_race_title

FIXTURES = Path("/tmp/runc-html")

RACE_HTML = """
<a href="https://results.runc.run/event/big_run_fest_2026/overview/" class="results-races__item">
  <div class="results-races__item-info-name">БОЛЬШОЙ ФЕСТИВАЛЬ БЕГА</div>
  <div class="results-races__item-info-city">Москва</div>
  <div class="results-races__item-info-date">23 августа 2026</div>
  <div class="results-races__item-info-distance">5 км, 10 км, Северная ходьба</div>
</a>
<a href="https://results.runc.run/event/speed_days/overview/" class="results-races__item">
  <div class="results-races__item-info-name">Соревнования «Скорость»</div>
  <div class="results-races__item-info-city">Москва</div>
  <div class="results-races__item-info-date">21-22 февраля 2026</div>
  <div class="results-races__item-info-distance">60 м, 300 м</div>
</a>
"""

EVENT_HTML = """
<h1 class="header-results-race__heading">БОЛЬШОЙ ФЕСТИВАЛЬ БЕГА</h1>
<div class="header-results-race__date">23 августа 2026, Москва, Соревнования 10 км</div>
<div class="results-distances-nav">
  <a href="/event/big_run_fest_2026/overview/distance/520/" class="results-distances-nav__link active">10 км</a>
  <a href="/event/big_run_fest_2026/overview/distance/522/" class="results-distances-nav__link">5 км Северная ходьба</a>
</div>
"""

SINGLE_EVENT_HTML = """
<h1 class="header-results-race__heading">Ночной забег</h1>
<div class="header-results-race__date">20 июня 2026, Москва, Соревнования 10 км</div>
<a href="/event/night_run_2026/finishers/distance/400/" class="results-top-nav__link">Результаты</a>
"""

FINISHER_HTML = """
<h3 class="results-top__heading">Участники <span class="results-top__heading-count">(2)</span></h3>
<div class="results-table results-table--race-results">
  <a href="/event/big_run_fest_2026/result/268/" class="results-table__values">
    <div class="results-table__col-place"><div class="results-table__values-item-place">1</div></div>
    <div class="results-table__values-item-name">Ахмадеев&nbsp;Ринас</div>
    <div class="results-table__values-item-country">Россия, М37</div>
    <div class="results-table__col-number">268</div>
    <div class="results-table__col-pace">2:57</div>
    <div class="results-table__col-result">0:29:21</div>
  </a>
</div>
<div class="results-pagination">
  <a data-page="2"></a>
  <a data-page="7"></a>
</div>
"""

CARD_HTML = """
<div class="results-race-detail">
  <div class="results-race-detail__top-racer-name">Ахмадеев&nbsp;Ринас</div>
  <div class="results-race-detail__top-country">Россия, М37</div>
  <div class="results-race-detail__top-team">Команда: CloudG</div>
  <div class="results-race-detail__top-start-number">Стартовый номер: 268</div>
  <div class="results-indicator">
    <div class="results-indicator__label">Результат от личного старта</div>
    <div class="results-indicator__value">0:29:21</div>
  </div>
  <div class="results-indicator">
    <div class="results-indicator__label">Результат от общего старта</div>
    <div class="results-indicator__value">0:29:21</div>
  </div>
  <div class="results-indicator">
    <div class="results-indicator__label">Средний темп</div>
    <div class="results-indicator__value">2:57 <span>мин/км</span></div>
  </div>
  <div class="results-indicator">
    <div class="results-indicator__label">По личному времени</div>
    <div class="results-indicator__value">1<span> / 6124</span></div>
  </div>
  <div class="results-indicator">
    <div class="results-indicator__label">По общему старту</div>
    <div class="results-indicator__value">1<span> / 6124</span></div>
  </div>
  <div class="results-indicator">
    <div class="results-indicator__label">Среди мужчин</div>
    <div class="results-indicator__value">1<span> / 4285</span></div>
  </div>
  <div class="results-race-detail__body-time-points">
    <div class="results-table__headings">
      <div class="results-table__headings-item">Промежуточная точка</div>
      <div class="results-table__headings-item">Время на точке</div>
      <div class="results-table__headings-item">Средний темп</div>
      <div class="results-table__headings-item">Место общее</div>
      <div class="results-table__headings-item">Место по полу</div>
      <div class="results-table__headings-item">Место в группе</div>
    </div>
    <div class="results-table__values">
      <div class="results-table__values-item">5KM</div>
      <div class="results-table__values-item">0:14:38</div>
      <div class="results-table__values-item">2:56 мин/км</div>
      <div class="results-table__values-item">1</div>
      <div class="results-table__values-item">1</div>
      <div class="results-table__values-item">3</div>
    </div>
    <div class="results-table__values">
      <div class="results-table__values-item">10KM</div>
      <div class="results-table__values-item">-</div>
      <div class="results-table__values-item">-</div>
      <div class="results-table__values-item">1</div>
      <div class="results-table__values-item">1</div>
      <div class="results-table__values-item">4</div>
    </div>
  </div>
</div>
"""


class ParseTests(unittest.TestCase):
    def test_dates_and_clocks(self) -> None:
        self.assertEqual(parse_ru_date("23 августа 2026"), ("2026-08-23", None))
        self.assertEqual(parse_ru_date("21-22 февраля 2026"), ("2026-02-21", "2026-02-22"))
        self.assertEqual(parse_clock("0:29:21"), 1761)
        self.assertEqual(parse_clock("2:57 мин/км"), 177)
        self.assertEqual(parse_clock("3:05:12"), 11112)
        self.assertIsNone(parse_clock("-"))

    def test_race_title_normalization(self) -> None:
        cases = {
            "Абсолют Московский Марафон": "Московский марафон",
            "СберПрайм Московский Марафон 10 км": "Московский марафон",
            "Московский Марафон 42,2 км": "Московский марафон",
            "Московский полумарафон 21,1 км": "Московский полумарафон",
            "Ак Барс Банк Казанский марафон 2024": "Казанский марафон",
            "СберПрайм Казанский марафон 2026": "Казанский марафон",
            "СберПрайм марафон «Белые ночи»": "Марафон «Белые Ночи»",
            "Cтуденческая эстафета в рамках СберПрайм марафон «Белые ночи»":
                "Cтуденческая эстафета в рамках марафона «Белые ночи»",
            'Cтуденческая эстафета в рамках СберПрайм "Московского Марафона"':
                "Cтуденческая эстафета в рамках Московского Марафона",
            'Кросс "Лисья Гора"': "Кросс «Лисья гора»",
            "Соревнования «Скорость»_": "Соревнования «Скорость»",
        }
        for original, expected in cases.items():
            with self.subTest(original=original):
                self.assertEqual(normalize_race_title(original), expected)

    def test_distance_labels(self) -> None:
        self.assertEqual(parse_distance_label("10 км"), (10.0, "run"))
        self.assertEqual(parse_distance_label("21,1 км"), (21.1, "run"))
        self.assertEqual(parse_distance_label("5 км Северная ходьба"), (5.0, "walk"))
        self.assertEqual(parse_distance_label("60 м"), (0.06, "run"))
        self.assertEqual(parse_distance_label("2–8 км"), (None, "run"))
        self.assertEqual(parse_distance_label("эстафета"), (None, "relay"))
        self.assertEqual(parse_distance_label("15 км, Эстафета в 10 этапов"), (15.0, "relay"))

    def test_finishers_url_matches_site_script(self) -> None:
        self.assertEqual(
            finishers_page_url("big_run_fest_2026", 520, 1, 1000),
            "https://results.runc.run/event/big_run_fest_2026/finishers/distance/520/page_size/1000/",
        )
        self.assertEqual(
            finishers_page_url("big_run_fest_2026", 520, 2, 1000),
            "https://results.runc.run/event/big_run_fest_2026/finishers/distance/520/page/2/page_size/1000/",
        )

    def test_race_list_and_event_page(self) -> None:
        races = parse_race_list(RACE_HTML)
        self.assertEqual(races[0].slug, "big_run_fest_2026")
        self.assertEqual(races[0].start_date, "2026-08-23")
        self.assertEqual(races[1].start_date, "2026-02-21")
        self.assertEqual(races[1].end_date, "2026-02-22")
        header = parse_event_page(EVENT_HTML)
        self.assertEqual(header.title, "БОЛЬШОЙ ФЕСТИВАЛЬ БЕГА")
        sponsored = parse_event_page(
            EVENT_HTML.replace("БОЛЬШОЙ ФЕСТИВАЛЬ БЕГА", "СберПрайм Московский Марафон 10 км")
        )
        self.assertEqual(sponsored.title, "Московский марафон")
        self.assertEqual(header.city, "Москва")
        self.assertEqual(
            [item.source_distance_id for item in header.distances],
            [520, 522],
        )
        self.assertEqual(header.distances[1].discipline, "walk")
        single = parse_event_page(SINGLE_EVENT_HTML)
        self.assertEqual(single.distances[0].source_distance_id, 400)
        self.assertEqual(single.distances[0].distance_label, "10 км")
        self.assertEqual(single.distances[0].distance_km, 10.0)

    def test_finishers_and_card(self) -> None:
        page = parse_finishers_page(FINISHER_HTML)
        self.assertEqual(page.participants_count, 2)
        self.assertEqual(page.page_count, 7)
        self.assertEqual(page.rows[0].name, "Ахмадеев Ринас")
        self.assertEqual(page.rows[0].gender, "M")
        self.assertEqual(page.rows[0].age, 37)
        self.assertEqual(page.rows[0].finish_time_seconds, 1761)
        card = parse_athlete_card(CARD_HTML, distance_km=10)
        self.assertEqual(card.club, "CloudG")
        self.assertEqual(card.gender_place, 1)
        self.assertEqual(card.gender_total, 4285)
        self.assertEqual(card.age_group_place, 4)
        self.assertEqual(len(card.splits), 1)
        self.assertEqual(card.splits[0].checkpoint, "5KM")
        self.assertEqual(card.splits[0].time_seconds, 878)

    @unittest.skipUnless((FIXTURES / "finishers.html").exists(), "saved pages are not on disk")
    def test_saved_site_pages(self) -> None:
        races = parse_race_list((FIXTURES / "races.html").read_text(encoding="utf-8"))
        slugs = {race.slug for race in races}
        self.assertIn("big_run_fest_2026", slugs)
        self.assertIn("moscow_marathon_42,2km_2025", slugs)
        header = parse_event_page((FIXTURES / "event.html").read_text(encoding="utf-8"))
        self.assertEqual(header.title, "БОЛЬШОЙ ФЕСТИВАЛЬ БЕГА")
        self.assertEqual(header.event_date, "2026-08-23")
        self.assertEqual(
            [(item.source_distance_id, item.distance_label) for item in header.distances],
            [(520, "10 км"), (521, "5 км"), (522, "5 км Северная ходьба")],
        )
        page = parse_finishers_page((FIXTURES / "finishers.html").read_text(encoding="utf-8"))
        self.assertEqual(page.participants_count, 6506)
        self.assertEqual(page.page_count, 651)
        self.assertEqual(page.rows[0].bib_number, "268")
        self.assertEqual(page.rows[0].country, "Россия")
        self.assertEqual(len(page.rows), 10)
        card = parse_athlete_card(
            (FIXTURES / "result.html").read_text(encoding="utf-8"),
            distance_km=10,
        )
        self.assertEqual(card.name, "Ахмадеев Ринас")
        self.assertEqual(card.club, "CloudG")
        self.assertEqual(card.finish_time_seconds, 1761)
        self.assertEqual(card.gun_time_seconds, 1761)
        self.assertEqual(card.overall_total, 6124)
        self.assertEqual(card.gender_place, 1)
        self.assertEqual(card.splits[0].checkpoint, "5KM")
        self.assertEqual(card.splits[0].pace_seconds, 176)


if __name__ == "__main__":
    unittest.main()
