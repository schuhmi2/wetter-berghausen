import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import fetch_weather as fw  # noqa: E402

FIX = ROOT / "tests" / "fixtures"


def fixture(name):
    return (FIX / f"{name}.html").read_text(encoding="utf-8")


def fake_fetcher(overrides=None):
    """Serve saved station pages; overrides map URL key -> Exception or html."""
    overrides = overrides or {}
    calls = []

    def fetcher(url):
        calls.append(url)
        for key, name in (("wetterakt", "wetterakt"), ("wetterprog", "forecast"),
                          ("min5", "min5"), ("wetter.dd", "daily")):
            if key in url:
                o = overrides.get(name)
                if isinstance(o, Exception):
                    raise o
                return o if o is not None else fixture(name)
        raise AssertionError(url)

    fetcher.calls = calls
    return fetcher


class ParserTests(unittest.TestCase):
    def test_current_uses_latest_hour(self):
        d = fw.parse_current(fixture("wetterakt"))
        self.assertEqual(d["measured_at"], "2026-11-28T18:00:00+01:00")
        self.assertEqual(d["temp_2m"], -0.8)
        self.assertEqual(d["temp_20cm"], -1.6)
        self.assertEqual(d["temp_5cm"], 1.0)
        self.assertEqual(d["feels_like"], -5.0)
        self.assertEqual(d["humidity"], 86.4)
        self.assertEqual(d["wind_ms"], 3.1)
        self.assertEqual(d["rain_today"], 0.0)
        self.assertEqual(d["source_modified"], "2026-11-28T18:49:00+01:00")

    def test_forecast_days(self):
        f = fw.parse_forecast(fixture("forecast"))
        self.assertEqual(len(f["days"]), 7)
        so = f["days"][1]
        self.assertEqual(so["date"], "2026-11-29")
        self.assertEqual(so["text"], "bewölkt/ leichter Regen")
        self.assertEqual((so["temp_min"], so["temp_max"]), (-2.0, 1.0))
        self.assertEqual((so["rain_mm"], so["rain_risk"]), (1.0, 72.0))
        self.assertEqual(so["wind_kmh"], 9.1)

    def test_history_covers_24h_of_5min_samples(self):
        h = fw.parse_history(fixture("min5"))
        s = h["samples"]
        self.assertEqual(len(s), 288)
        self.assertEqual(s[0]["t"], "2026-11-27T18:45:00+01:00")
        self.assertEqual(s[-1]["t"], "2026-11-28T18:40:00+01:00")
        self.assertEqual(s[-1]["temp_2m"], -1.2)
        self.assertEqual(s[-1]["rain"], 0.0)
        self.assertEqual(h["source_modified"], "2026-11-28T18:47:00+01:00")

    def test_daily_rain_missing_day_is_none_not_zero(self):
        html = fixture("daily")
        self.assertEqual(fw.parse_daily_rain(html, date(2026, 11, 27)), 0.0)
        self.assertEqual(fw.parse_daily_rain(html, date(2026, 11, 7)), 0.2)
        self.assertIsNone(fw.parse_daily_rain(html, date(2026, 11, 28)))

    def test_daily_rejects_wrong_month(self):
        with self.assertRaises(fw.ParseError):
            fw.parse_daily_rain(fixture("daily"), date(2026, 10, 31))

    def test_garbage_raises(self):
        for fn in (fw.parse_current, fw.parse_forecast, fw.parse_history):
            with self.assertRaises(fw.ParseError):
                fn("<html><body>Wartungsarbeiten</body></html>")


class CollectTests(unittest.TestCase):
    def test_all_ok(self):
        out = fw.collect({}, fake_fetcher())
        for k in ("current", "forecast", "history", "rain"):
            self.assertEqual(out[k]["status"], "ok", k)
        self.assertEqual(out["rain"]["data"]["yesterday"], {"date": "2026-11-27", "mm": 0.0})
        self.assertEqual(out["rain"]["data"]["today"]["mm"], 0.0)

    def test_failure_keeps_last_good_as_stale(self):
        good = fw.collect({}, fake_fetcher())
        out = fw.collect(good, fake_fetcher({"forecast": RuntimeError("Rate-Limit erreicht (HTTP 429)")}))
        self.assertEqual(out["forecast"]["status"], "stale")
        self.assertEqual(out["forecast"]["data"], good["forecast"]["data"])
        self.assertEqual(out["forecast"]["updated_at"], good["forecast"]["updated_at"])
        self.assertIn("429", out["forecast"]["error"])
        self.assertEqual(out["current"]["status"], "ok")

    def test_first_run_failure_has_no_fabricated_data(self):
        out = fw.collect({}, fake_fetcher({"min5": "<html></html>"}))
        self.assertEqual(out["history"]["status"], "error")
        self.assertIsNone(out["history"]["data"])

    def test_yesterday_in_previous_month_requests_that_month(self):
        cur = fixture("wetterakt").replace("28.11.2026 - 18 Uhr", "01.12.2026 - 18 Uhr")
        f = fake_fetcher({"wetterakt": cur})
        out = fw.collect({}, f)
        daily_url = next(u for u in f.calls if "wetter.dd" in u)
        self.assertIn("y=2026&m=11", daily_url)
        self.assertEqual(out["rain"]["data"]["yesterday"]["date"], "2026-11-30")
        self.assertEqual(out["rain"]["data"]["yesterday"]["mm"], None)


if __name__ == "__main__":
    unittest.main()
