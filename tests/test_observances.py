from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import re
import unittest

from webapp import create_app
from webapp.services.observances import TORONTO_CELL, cell_index


class ObservanceCalendarTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.announcements = Path(directory.name) / "confirmations.json"
        self.announcements.write_text("[]", encoding="utf-8")
        app = create_app()
        app.config["OBSERVANCE_CONFIRMATIONS"] = self.announcements
        self.client = app.test_client()
        self.calendar_url = f"/api/islamic-calendar/2027/{TORONTO_CELL}"
        self.feed = f"/calendar/2027/khamenei/{TORONTO_CELL}.ics"

    def test_calendar_embeds_schedule_and_uses_public_navigation(self):
        response = self.client.get("/calendar")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("Islamic Calendar 2027", html)
        self.assertIn('href="/calendar" aria-current="page"', html)
        snapshot = json.loads(re.search(r'id="forecast-data">(.*?)</script>', html).group(1))
        self.assertEqual(snapshot, self.client.get(self.calendar_url).get_json())
        self.assertIn('href="/calendar"', self.client.get("/").get_data(as_text=True))

    def month_markers(self, response):
        feed = response.get_data(as_text=True).replace("\r\n ", "")
        markers = {}
        for block in re.findall(r"BEGIN:VEVENT\r\n(.*?)END:VEVENT", feed, re.DOTALL):
            fields = dict(line.split(":", 1) for line in block.splitlines())
            uid = fields["UID"]
            if uid.startswith("month-start-"):
                self.assertNotIn(uid, markers)
                markers[uid] = fields
        return markers

    def test_month_starts_match_each_scholars_calendar(self):
        calendar = self.client.get(self.calendar_url).get_json()
        for scholar, months in calendar["forecasts"].items():
            with self.subTest(scholar=scholar):
                url = f"/calendar/2027/{scholar}/{TORONTO_CELL}.ics"
                feed = self.client.get(url)
                self.assertEqual(feed.data, self.client.get(url + "?download=1").data)
                markers = self.month_markers(feed)
                self.assertEqual(len(markers), 13)  # Shaʿbān falls in both January and December.
                expected = [row for row in months if (row["start"] or "").startswith("2027-")]
                self.assertEqual(len(expected), len(markers))
                for row, event in zip(expected, markers.values()):
                    start = date.fromisoformat(row["start"])
                    name = calendar["hijriMonths"][row["month"] - 1]
                    self.assertEqual(event["SUMMARY"], f"1 {name} {row['year']} AH")
                    self.assertEqual(event["DTSTART;VALUE=DATE"], f"{start:%Y%m%d}")
                    self.assertEqual(event["DTEND;VALUE=DATE"], f"{start + timedelta(days=1):%Y%m%d}")
                    self.assertEqual(event["TRANSP"], "TRANSPARENT")

    def test_confirmation_recomputes_later_month_and_revises_feed(self):
        previous = self.client.get(self.feed)
        self.assertEqual(previous.status_code, 200)
        self.assertEqual(previous.mimetype, "text/calendar")
        old_tag = previous.headers["ETag"]
        headers = {"If-None-Match": old_tag}
        self.assertEqual(self.client.get(self.feed, headers=headers).status_code, 304)
        other_scholar = f"/calendar/2027/sistani/{TORONTO_CELL}.ics"
        other_location = f"/calendar/2027/khamenei/{cell_index(40.71, -74.01)}.ics"
        unaffected = {url: self.client.get(url).data for url in (other_scholar, other_location)}

        self.announcements.write_text(json.dumps([{
            "scholar": "khamenei", "year": 1448, "month": 9, "start": "2027-02-07",
            "source": "https://example.org/simulated-announcement", "revision": 1,
            "announcedAt": "2027-02-06T23:00:00Z", "cells": [TORONTO_CELL],
        }]), encoding="utf-8")
        after = self.client.get(self.feed, headers=headers)
        self.assertEqual(after.status_code, 200)
        self.assertNotEqual(after.headers["ETag"], old_tag)
        before_markers = self.month_markers(previous)
        after_markers = self.month_markers(after)
        self.assertEqual(before_markers.keys(), after_markers.keys())
        for number, old, new, status in ((9, "20270208", "20270207", "CONFIRMED"),
                                         (10, "20270310", "20270309", "TENTATIVE")):
            key = f"month-start-{number}-1448-khamenei-{TORONTO_CELL}-2027@islamictimes.org"
            self.assertEqual(before_markers[key]["DTSTART;VALUE=DATE"], old)
            self.assertEqual(after_markers[key]["DTSTART;VALUE=DATE"], new)
            self.assertEqual(after_markers[key]["STATUS"], status)
            self.assertEqual(after_markers[key]["SEQUENCE"], "1")
        uid = f"fitr-1448-khamenei-{TORONTO_CELL}-2027@islamictimes.org"
        for response, expected, seq in ((previous, "20270310", 0), (after, "20270309", 1)):
            event = next(part for part in response.data.decode().split("BEGIN:VEVENT\r\n") if f"UID:{uid}\r\n" in part)
            self.assertIn(f"DTSTART;VALUE=DATE:{expected}\r\n", event)
            self.assertIn(f"SEQUENCE:{seq}\r\n", event)
            self.assertIn("STATUS:TENTATIVE\r\n", event)
            self.assertTrue(all(len(line) <= 75 for line in response.data.split(b"\r\n")))

        schedule = self.client.get(self.calendar_url).get_json()
        month = next(row for row in schedule["forecasts"]["khamenei"] if row["month"] == 9)
        self.assertTrue(month["confirmed"])
        self.assertEqual(month["start"], "2027-02-07")
        for url, data in unaffected.items():
            self.assertEqual(self.client.get(url).data, data)

    def test_subscription_download_and_unknown_feed(self):
        response = self.client.get(f"{self.feed}?download=1")
        self.assertTrue(response.headers["Content-Disposition"].startswith("attachment;"))
        self.assertEqual(self.client.get("/calendar/2027/unknown/0.ics").status_code, 404)
        self.assertEqual(self.client.get("/api/islamic-calendar/2027/64800").status_code, 404)
