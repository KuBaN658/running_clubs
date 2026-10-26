import tempfile
import unittest
from pathlib import Path

from runc_scraper.db import connect
from runc_scraper.parse import BASE_URL
from runc_scraper.scrape import SKIP_SLUGS, scrape

RACE_LIST = """
<a href="https://results.runc.run/event/mm_stud_relay_24/overview/" class="results-races__item">
  <div class="results-races__item-info-name">Студенческая эстафета</div>
  <div class="results-races__item-info-city">Москва</div>
  <div class="results-races__item-info-date">1 мая 2024</div>
  <div class="results-races__item-info-distance">Эстафета</div>
</a>
<a href="https://results.runc.run/event/other_run_2024/overview/" class="results-races__item">
  <div class="results-races__item-info-name">Другой забег</div>
  <div class="results-races__item-info-city">Москва</div>
  <div class="results-races__item-info-date">2 мая 2024</div>
  <div class="results-races__item-info-distance">5 км</div>
</a>
"""

OTHER_OVERVIEW = """
<h1 class="header-results-race__heading">Другой забег</h1>
<div class="header-results-race__date">2 мая 2024, Москва</div>
"""


class RecordingClient:
    def __init__(self) -> None:
        self.urls: list[str] = []

    def get_text(self, url: str) -> str:
        self.urls.append(url)
        if url == f"{BASE_URL}/races/":
            return RACE_LIST
        if url == f"{BASE_URL}/event/other_run_2024/overview/":
            return OTHER_OVERVIEW
        raise AssertionError(url)


class SkipBrokenEventTests(unittest.TestCase):
    def test_skips_event_that_returns_server_error(self) -> None:
        client = RecordingClient()
        with tempfile.TemporaryDirectory() as folder:
            conn = connect(Path(folder) / "runc.sqlite")
            scrape(conn, client)  # type: ignore[arg-type]
            conn.close()
        self.assertIn("mm_stud_relay_24", SKIP_SLUGS)
        self.assertNotIn(f"{BASE_URL}/event/mm_stud_relay_24/overview/", client.urls)
        self.assertIn(f"{BASE_URL}/event/other_run_2024/overview/", client.urls)
