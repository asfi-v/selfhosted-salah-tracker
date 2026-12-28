import tempfile
import unittest
from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

from tracker import create_app
from tracker.config import validate_settings_form
from tracker.prayer_times import apply_minute_offset, find_next_prayer, format_display_time


MOCK_TIMINGS = {
    "Fajr": "05:10",
    "Dhuhr": "12:25",
    "Asr": "15:45",
    "Maghrib": "18:05",
    "Isha": "19:25",
}


class TestPrayerTimeHelpers(unittest.TestCase):
    def test_minute_offsets_and_rollover(self):
        self.assertEqual(apply_minute_offset("05:10 (GMT)", 5), "05:15")
        self.assertEqual(apply_minute_offset("05:10", -12), "04:58")
        self.assertEqual(apply_minute_offset("23:55", 10), "00:05")
        self.assertEqual(apply_minute_offset("00:05", -10), "23:55")

    def test_display_formatting(self):
        self.assertEqual(format_display_time("05:05", "24h"), "05:05")
        self.assertEqual(format_display_time("05:05", "12h"), "5:05 AM")
        self.assertEqual(format_display_time("17:45", "12h"), "5:45 PM")
        self.assertEqual(format_display_time("--:--", "12h"), "--:--")

    def test_find_next_prayer(self):
        now = datetime(2026, 5, 1, 12, 0, tzinfo=ZoneInfo("UTC"))
        nxt = find_next_prayer(MOCK_TIMINGS, now)
        self.assertIsNotNone(nxt)
        self.assertEqual(nxt["name"], "Dhuhr")
        self.assertEqual(nxt["eta"], "25m")


class TestSettingsValidation(unittest.TestCase):
    def test_rejects_bad_timezone(self):
        cleaned, err = validate_settings_form({
            "mode": "coords",
            "latitude": "21.4225",
            "longitude": "39.8262",
            "timezone": "Not/AZone",
            "method": "4",
            "school": "0",
        })
        self.assertIsNone(cleaned)
        self.assertIn("timezone", err.lower())

    def test_rejects_out_of_range_offset(self):
        cleaned, err = validate_settings_form({
            "mode": "city",
            "city": "London",
            "country": "UK",
            "timezone": "Europe/London",
            "method": "3",
            "school": "0",
            "offset_Fajr": "200",
        })
        self.assertIsNone(cleaned)
        self.assertIn("fajr", err.lower())


class TestTrackerApp(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.app = create_app({
            "TESTING": True,
            "DATA_DIR": self.tmpdir.name,
            "SECRET_KEY": "test-secret",
        })
        self.client = self.app.test_client()
        self.patcher = patch(
            "tracker.routes.fetch_prayer_timings",
            return_value=(dict(MOCK_TIMINGS), True),
        )
        self.patcher.start()

    def tearDown(self):
        self.patcher.stop()
        self.tmpdir.cleanup()

    def test_health_and_welcome(self):
        resp = self.client.get("/healthz")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json(), {"status": "ok"})

        home = self.client.get("/")
        self.assertEqual(home.status_code, 200)
        self.assertIn(b"Start Tracking", home.data)

    def test_join_switch_historical_toggle_and_analytics(self):
        self.client.post("/join", data={"name": "Amina"}, follow_redirects=True)
        self.client.post("/join", data={"name": "Bilal"}, follow_redirects=True)

        past = "2026-01-15"
        resp = self.client.post(
            "/toggle",
            data={"prayer_name": "Fajr", "prayer_date": past},
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertIn(f"date={past}", resp.headers["Location"])

        users = self.client.get("/api/v1/users").get_json()
        amina_id = [u["id"] for u in users if u["name"] == "Amina"][0]
        sw = self.client.get(f"/switch/{amina_id}?date={past}", follow_redirects=False)
        self.assertIn(f"date={past}", sw.headers["Location"])

        dash = self.client.get("/")
        self.assertIn(b"Logout", dash.data)
        self.assertIn(b"Switch User", dash.data)
        self.assertNotIn(b"settings/delete-user", dash.data)

        analytics = self.client.get("/analytics")
        self.assertEqual(analytics.status_code, 200)
        self.assertIn(b"30-Day Heatmap", analytics.data)

    def test_settings_update_and_delete_is_post_only(self):
        self.client.post("/join", data={"name": "Omar"}, follow_redirects=True)
        users = self.client.get("/api/v1/users").get_json()
        omar_id = users[0]["id"]

        get_del = self.client.get(f"/settings/delete-user/{omar_id}")
        self.assertEqual(get_del.status_code, 405)

        post_resp = self.client.post("/settings", data={
            "app_title": "Home Masjid Tracker",
            "mode": "city",
            "city": "Toronto",
            "country": "Canada",
            "timezone": "America/Toronto",
            "method": "2",
            "school": "1",
            "time_format": "12h",
            "show_reflections": "on",
            "offset_Fajr": "-2",
            "offset_Dhuhr": "0",
            "offset_Asr": "3",
            "offset_Maghrib": "1",
            "offset_Isha": "0",
        })
        self.assertEqual(post_resp.status_code, 200)
        self.assertIn(b"Settings saved", post_resp.data)
        self.assertIn(b"Home Masjid Tracker", post_resp.data)

        post_del = self.client.post(f"/settings/delete-user/{omar_id}", follow_redirects=True)
        self.assertEqual(post_del.status_code, 200)
        self.assertEqual(self.client.get("/api/v1/users").get_json(), [])

    def test_future_date_blocked_on_api(self):
        self.client.post("/join", data={"name": "Zaid"})
        uid = self.client.get("/api/v1/users").get_json()[0]["id"]
        resp = self.client.post(
            f"/api/v1/prayers/{uid}/toggle",
            json={"prayer_name": "Fajr", "prayer_date": "2099-01-01"},
        )
        self.assertEqual(resp.status_code, 400)

    def test_no_get_toggle_endpoint(self):
        resp = self.client.get("/toggle")
        self.assertEqual(resp.status_code, 405)


if __name__ == "__main__":
    unittest.main()
