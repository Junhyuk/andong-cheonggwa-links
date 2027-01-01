import json
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from auction_calendar import load_closures


class CalendarTest(TestCase):
    def read(self, dates, source="https://andongff.com/web/notice.jpg", market="andongff.com"):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "calendar.json"
            entry = {"dates": dates, "source": source}
            path.write_text(json.dumps({"market": market, "notices": [entry]}))
            return load_closures("andongff.com", path)

    def test_noncontiguous_and_cross_year(self):
        days = self.read(["2027-12-31", "2028-01-03"])
        self.assertEqual(days, {date(2027, 12, 31), date(2028, 1, 3)})

    def test_bad_dates_and_duplicate_dates(self):
        for case in ([], ["2027-02-29"], ["20270101"], [None], ["2027-01-04"] * 2):
            with self.subTest(case=case), self.assertRaises(ValueError):
                self.read(case)

    def test_wrong_market_or_source(self):
        for url in ("http://andongff.com/news", "https://andongff.com.example.org/news",
                    "https://andongff.com@elsewhere.invalid/news", "https://example.org/news"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                self.read(["2027-01-04"], url)
        with self.assertRaises(ValueError):
            self.read(["2027-01-04"], market="elsewhere.invalid")

    def test_repository_closures_and_every_sunday_skip_catalog(self):
        from refresh import CLOSED_SESSIONS, update_catalog
        from datetime import datetime, time, timedelta
        from zoneinfo import ZoneInfo
        days = load_closures("andongff.com")
        self.assertEqual(CLOSED_SESSIONS, days)
        sundays = {date(2027, 1, 3) + timedelta(weeks=i) for i in range(52)}
        with TemporaryDirectory() as directory:
            target = Path(directory) / "catalog.json"
            for day in days | sundays:
                instant = datetime.combine(day, time(12, 17), ZoneInfo("Asia/Seoul"))
                self.assertIsNone(update_catalog(target, now=instant, fetch=self.fail))
            self.assertFalse(target.exists())
