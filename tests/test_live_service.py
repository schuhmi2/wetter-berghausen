import asyncio
import importlib
import json
import sys
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from test_fetch_weather import fake_fetcher
import fetch_weather as fw
from configure_site import config_source


class Base:
    def __init__(self, ctx, env):
        self.ctx, self.env = ctx, env


class Response:
    def __init__(self, body, status=200, headers=None):
        self.body, self.status, self.headers = body, status, headers or {}
        self.ok = 200 <= status < 300

    async def text(self):
        return self.body


class Controller:
    def __init__(self):
        self.signal = object()

    @classmethod
    def new(cls):
        return cls()

    def abort(self):
        pass


workers = ModuleType("workers")
workers.DurableObject = workers.WorkerEntrypoint = Base
workers.Response = Response
workers.fetch = AsyncMock()
js = ModuleType("js")
js.AbortController = Controller
with patch.dict(sys.modules, workers=workers, js=js):
    worker = importlib.import_module("weather_worker")


class Storage:
    def __init__(self):
        self.values = {}
        self.alarm = None
        self.scheduled = []

    async def get(self, key):
        return self.values.get(key)

    async def put(self, key, value):
        self.values[key] = value

    async def getAlarm(self):
        return self.alarm

    async def setAlarm(self, value):
        self.alarm = value
        self.scheduled.append(value)


ORIGIN = "https://schuhmi2.github.io"


def request(method="GET", origin=ORIGIN, path="/weather.json"):
    return SimpleNamespace(method=method, headers={"Origin": origin} if origin else {},
                           url=f"https://weather.example{path}")


class LiveCollectorTests(unittest.IsolatedAsyncioTestCase):
    async def test_shared_parser_results_and_sequential_spacing(self):
        fetcher = fake_fetcher()
        sleep = AsyncMock()

        async def transport(url):
            return fetcher(url)

        result = await fw.collect_async({}, transport, sleep=sleep)
        self.assertEqual(result["history"]["data"]["samples"][-1]["temp_2m"], -1.2)
        self.assertEqual(len(fetcher.calls), 4)
        self.assertEqual(sleep.await_count, 3)
        self.assertTrue(all(call.args == (10,) for call in sleep.await_args_list))
        self.assertTrue(all(result[key]["status"] == "ok" for key in worker.SECTIONS))

    async def test_all_failures_keep_last_good_data_and_timestamps(self):
        previous = await fw.collect_async({}, fake_fetcher(), pause=0)
        for key in worker.SECTIONS:
            previous[key]["updated_at"] = "2026-11-28T17:00:00+00:00"
        failed = AsyncMock(side_effect=RuntimeError("HTTP 403"))
        result = await fw.collect_async(previous, failed, pause=0)
        for key in worker.SECTIONS:
            self.assertEqual(result[key]["status"], "stale")
            self.assertEqual(result[key]["updated_at"], previous[key]["updated_at"])
            self.assertEqual(result[key]["data"], previous[key]["data"])
        self.assertEqual(failed.await_count, 3)  # no daily request when current failed

    async def test_bounded_rate_limit_retry_and_consumed_bodies(self):
        limited = Response("limited", status=429, headers={"Retry-After": "15"})
        transport = AsyncMock(side_effect=[limited, Response("html")])
        sleep = AsyncMock()
        self.assertEqual(await worker.fetch_station("https://station.example", transport, sleep), "html")
        sleep.assert_awaited_once_with(15)
        self.assertEqual(transport.await_count, 2)
        self.assertEqual(transport.call_args.kwargs["redirect"], "error")
        transport = AsyncMock(return_value=limited)
        with self.assertRaisesRegex(RuntimeError, "429"):
            await worker.fetch_station("https://station.example", transport, AsyncMock())
        self.assertEqual(transport.await_count, 2)

    async def test_long_retry_hint_and_network_error_are_not_silently_retried(self):
        transport = AsyncMock(return_value=Response("", 429, {"Retry-After": "120"}))
        sleep = AsyncMock()
        with self.assertRaisesRegex(RuntimeError, "429"):
            await worker.fetch_station("https://station.example", transport, sleep)
        sleep.assert_not_awaited()
        with self.assertRaisesRegex(RuntimeError, "Netzwerkfehler"):
            await worker.fetch_station("https://station.example", AsyncMock(side_effect=OSError("timeout")))


class CacheTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.storage = Storage()
        self.cache = worker.WeatherCache(SimpleNamespace(storage=self.storage), SimpleNamespace(PAGES_ORIGIN=ORIGIN))
        self.clock = patch.object(worker.time, "time", return_value=10000)
        self.clock.start()
        self.addCleanup(self.clock.stop)

    async def test_first_load_initializes_once_with_explicit_unavailability_and_cors(self):
        responses = await asyncio.gather(*(self.cache.fetch(request()) for _ in range(10)))
        self.assertTrue(all(r.status == 503 and r.headers["Retry-After"] == "60" for r in responses))
        self.assertEqual(responses[0].headers["Access-Control-Allow-Origin"], ORIGIN)
        self.assertEqual(responses[0].headers["Cache-Control"], "no-store")
        self.assertEqual(self.storage.scheduled, [10001000])

    async def test_cached_reads_and_restart_do_not_change_age_or_scrape(self):
        raw = '{"generated_at":"2026-11-28T17:00:00Z"}'
        self.storage.values = {"snapshot": raw, "attempt_ms": 9999000}
        # No alarm after a restart: repair it without starting another collection.
        response = await self.cache.fetch(request())
        self.assertEqual(response.body, raw)
        self.assertEqual(self.storage.alarm, 9999000 + worker.POLL_MS)
        again = await self.cache.fetch(request())
        self.assertEqual(again.body, raw)
        self.assertEqual(len(self.storage.scheduled), 1)

    async def test_alarm_persists_snapshot_and_rearms_without_visitors(self):
        async def collect(prev, transport):
            self.assertEqual(self.storage.alarm, 10000000 + worker.POLL_MS)
            return await fw.collect_async(prev, fake_fetcher(), pause=0)

        self.storage.alarm = None  # alarm currently executing
        with patch.object(worker, "collect_async", side_effect=collect) as mock:
            await self.cache.alarm()
            await self.cache.alarm()  # duplicate platform delivery cannot scrape twice
        self.assertEqual(mock.call_count, 1)
        result = json.loads(self.storage.values["snapshot"])
        self.assertEqual(result["history"]["status"], "ok")
        self.assertIsNone(result["service"]["error"])
        self.assertEqual(self.storage.alarm, 10000000 + worker.POLL_MS)

    async def test_reads_during_collection_are_prompt_and_do_not_duplicate_refresh(self):
        self.storage.values["snapshot"] = '{"generated_at":"old"}'
        started, finish = asyncio.Event(), asyncio.Event()

        async def collect(prev, transport):
            started.set()
            await finish.wait()
            return await fw.collect_async({}, fake_fetcher(), pause=0)

        with patch.object(worker, "collect_async", side_effect=collect) as mock:
            task = asyncio.create_task(self.cache.alarm())
            await started.wait()
            response = await asyncio.wait_for(self.cache.fetch(request()), timeout=1)
            self.assertEqual(response.body, '{"generated_at":"old"}')
            finish.set()
            await task
            self.assertEqual(mock.call_count, 1)

    async def test_unexpected_failure_preserves_age_surfaces_error_and_keeps_polling(self):
        self.storage.values["snapshot"] = '{"generated_at":"2026-11-28T17:00:00Z"}'
        with patch.object(worker, "collect_async", AsyncMock(side_effect=RuntimeError("broken"))):
            with self.assertRaisesRegex(RuntimeError, "broken"):
                await self.cache.alarm()
        result = json.loads(self.storage.values["snapshot"])
        self.assertEqual(result["generated_at"], "2026-11-28T17:00:00Z")
        self.assertIn("broken", result["service"]["error"])
        self.assertFalse(self.cache.collecting)
        self.assertEqual(self.storage.alarm, 10000000 + worker.POLL_MS)

    async def test_routes_methods_and_origins_are_restricted(self):
        for req, status in ((request(path="/proxy?url=elsewhere"), 404),
                            (request(method="POST"), 405),
                            (request(origin="https://elsewhere.example"), 403)):
            response = await self.cache.fetch(req)
            self.assertEqual(response.status, status)
        response = await self.cache.fetch(request(method="OPTIONS"))
        self.assertEqual(response.status, 204)
        self.assertEqual(response.headers["Access-Control-Allow-Methods"], "GET, OPTIONS")
        self.assertIsNone(self.storage.alarm)


class ConfigurationTests(unittest.TestCase):
    def test_invalid_endpoint_stops_deployment_instead_of_using_old_json(self):
        for url in ("", "data/weather.json", "http://weather.example/weather.json",
                    "https://user:password@weather.example/weather.json",
                    "https://weather.example/weather.json?refresh=1"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                config_source(url)
        self.assertIn('"https://weather.example/weather.json"', config_source("https://weather.example/weather.json"))
