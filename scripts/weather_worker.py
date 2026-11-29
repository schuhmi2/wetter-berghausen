"""Read-only weather API, backed by one persistent, alarm-driven station cache."""

import asyncio
import json
import time
from urllib.parse import urlsplit

from js import AbortController
from workers import DurableObject, Response, WorkerEntrypoint, fetch

from fetch_weather import (
    REQUEST_PAUSE_S, RETRY_429_MAX_WAIT_S, USER_AGENT, collect_async, now_iso,
)

POLL_MS = 5 * 60 * 1000
SECTIONS = ("current", "forecast", "history", "rain")


async def fetch_station(url, transport=fetch, sleep=asyncio.sleep):
    for attempt in range(2):
        controller = AbortController.new()
        timer = asyncio.get_running_loop().call_later(30, controller.abort)
        try:
            response = await transport(url, headers={
                "User-Agent": USER_AGENT,
                "Accept": "text/html,application/xhtml+xml",
                "Accept-Language": "de",
                "Cache-Control": "no-cache, no-store",
                "Pragma": "no-cache",
            }, signal=controller.signal, redirect="error")
            # Consume the body before sleeping/retrying to release its connection.
            body = await response.text()
            if response.status == 429:
                retry_after = response.headers.get("Retry-After")
                wait = int(retry_after) if (retry_after or "").isdigit() else 15
                if attempt or wait > RETRY_429_MAX_WAIT_S:
                    raise RuntimeError(f"Rate-Limit erreicht (HTTP 429, Retry-After={retry_after})")
            elif not response.ok:
                raise RuntimeError(f"HTTP {response.status}")
            else:
                return body
        except OSError as e:
            raise RuntimeError(f"Netzwerkfehler: {e}") from e
        finally:
            timer.cancel()
        print(f"WARN: HTTP 429, neuer Versuch in {wait} s")
        await sleep(max(REQUEST_PAUSE_S, wait))


class Default(WorkerEntrypoint):
    async def fetch(self, request):
        return await self.env.WEATHER.getByName("berghausen").fetch(request)


class WeatherCache(DurableObject):
    def __init__(self, ctx, env):
        super().__init__(ctx, env)
        self.control = asyncio.Lock()
        self.collecting = False

    async def ensure_alarm(self):
        async with self.control:
            if self.collecting or await self.ctx.storage.getAlarm() is not None:
                return
            last_attempt = await self.ctx.storage.get("attempt_ms") or 0
            await self.ctx.storage.setAlarm(max(int(time.time() * 1000) + 1000, last_attempt + POLL_MS))

    async def fetch(self, request):
        origin = request.headers.get("Origin")
        headers = {
            "Content-Type": "application/json; charset=utf-8",
            "Cache-Control": "no-store",
            "Vary": "Origin",
            "X-Content-Type-Options": "nosniff",
        }
        if origin == self.env.PAGES_ORIGIN:
            headers["Access-Control-Allow-Origin"] = origin
        elif origin is not None:
            return Response('{"error":"Origin not allowed"}', status=403, headers=headers)
        if urlsplit(request.url).path != "/weather.json":
            return Response('{"error":"Not found"}', status=404, headers=headers)
        if request.method == "OPTIONS":
            headers["Access-Control-Allow-Methods"] = "GET, OPTIONS"
            return Response(None, status=204, headers=headers)
        if request.method != "GET":
            headers["Allow"] = "GET, OPTIONS"
            return Response('{"error":"Method not allowed"}', status=405, headers=headers)
        await self.ensure_alarm()
        snapshot = await self.ctx.storage.get("snapshot")
        if snapshot is None:
            headers["Retry-After"] = "60"
            return Response('{"error":"First collection not yet available"}', status=503, headers=headers)
        return Response(snapshot, headers=headers)

    async def alarm(self):
        started = int(time.time() * 1000)
        async with self.control:
            last_attempt = await self.ctx.storage.get("attempt_ms") or 0
            if self.collecting or started < last_attempt + POLL_MS:
                await self.ctx.storage.setAlarm(last_attempt + POLL_MS)
                return
            await self.ctx.storage.put("attempt_ms", started)
            # Persist the next wake-up before network I/O, including process termination.
            await self.ctx.storage.setAlarm(started + POLL_MS)
            self.collecting = True
        raw = None
        previous = None
        attempt_at = now_iso()
        try:
            raw = await self.ctx.storage.get("snapshot")
            previous = json.loads(raw) if raw is not None else {}
            result = await collect_async(previous, fetch_station)
            failed = [key for key in SECTIONS if result[key]["status"] != "ok"]
            result["service"] = {
                "last_attempt_at": attempt_at,
                "error": f"Abruf fehlgeschlagen: {', '.join(failed)}" if failed else None,
            }
            await self.ctx.storage.put("snapshot", json.dumps(result, ensure_ascii=False, separators=(",", ":")))
            print(f"INFO: collection statuses { {key: result[key]['status'] for key in SECTIONS} }")
        except Exception as e:
            print(f"ERROR: collection aborted: {type(e).__name__}: {e}")
            if previous is not None:
                previous["service"] = {"last_attempt_at": attempt_at, "error": f"Abruf abgebrochen: {e}"}
                await self.ctx.storage.put("snapshot", json.dumps(previous, ensure_ascii=False, separators=(",", ":")))
            raise
        finally:
            self.collecting = False
            await self.ctx.storage.setAlarm(max(started + POLL_MS, int(time.time() * 1000) + 1000))
