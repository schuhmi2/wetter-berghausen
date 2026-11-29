#!/usr/bin/env python3
"""Collect Berghausen station data for the live service and local JSON exports.

The station page (wetter.rlp.de) embeds its data via iframes served by
dlr-web-daten1.aspdienste.de. This script fetches exactly those iframe pages,
extracts the values for the shared live snapshot or a local ``weather.json``.

Each section (current, forecast, history, rain) is fetched independently. If a
section fails, the last good value from the previously published JSON is kept
and marked as ``stale`` so the website never shows failed data as fresh.
"""

from __future__ import annotations

import argparse
import asyncio
import inspect
import json
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from html import unescape
from html.parser import HTMLParser

STATION_URL = (
    "https://www.wetter.rlp.de/Internet/AM/NotesAM.nsf/"
    "cc619a07ed6c4634c1257800003dca56/f9b5d50ea980d26cc1257171002e8a41"
    "?OpenDocument&TableRow=2.0"
)
DATA_HOST = "https://dlr-web-daten1.aspdienste.de/cgi-bin"
URLS = {
    "current": f"{DATA_HOST}/wetterakt.pl?c=9&sid=23&tid=1,4,99,5,8,9,99,10,11,99,15,16,99,17,18,99,21,23&ts=8",
    "forecast": f"{DATA_HOST}/wetterprog_meteo.pl?c=9&sid=23&tid=1,2,46,44,99,3,4,25,26,5,99,7,6,8,29,31,99,9,10,11,12,13,99,14,99,24,47&d=6",
    "history": f"{DATA_HOST}/wetter.min5.pl?c=9&sid=23&t=1,2,6,9,7,8&hh=24",
    "daily": f"{DATA_HOST}/wetter.dd.pl?c=9&sid=23&t=1,12,11,50,7,16,21,48,51&y={{y}}&m={{m:02d}}",
}
# The station reports all times in MEZ (UTC+1) all year round.
MEZ = timezone(timedelta(hours=1))
# The data host answers bot-style user agents ("compatible; ...; +http...") with HTTP 403.
USER_AGENT = "Mozilla/5.0 (wetter-berghausen)"
# The host rate-limits bursts (HTTP 429 after a few requests within seconds).
REQUEST_PAUSE_S = 10
RETRY_429_MAX_WAIT_S = 30


class ParseError(Exception):
    pass


class _RowParser(HTMLParser):
    """Collects all table rows as lists of cell texts, skipping hidden elements."""

    VOID = {"br", "img", "input", "meta", "link", "hr", "col", "area", "base", "wbr", "source"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows: list[list[str]] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None
        self._stack: list[bool] = []  # per open element: hidden?
        self._hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.VOID:
            if tag == "br" and self._cell is not None and not self._hidden:
                self._cell.append(" ")
            return
        style = (dict(attrs).get("style") or "").replace(" ", "").lower()
        hidden = "display:none" in style or tag in ("script", "style", "select")
        self._stack.append(hidden)
        if hidden:
            self._hidden += 1
        if tag == "tr":
            self._row = []
            self.rows.append(self._row)
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_endtag(self, tag):
        if tag in self.VOID:
            return
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(re.sub(r"\s+", " ", "".join(self._cell)).strip())
            self._cell = None
        if self._stack:
            if self._stack.pop():
                self._hidden -= 1

    def handle_data(self, data):
        if self._cell is not None and not self._hidden:
            self._cell.append(data)


def table_rows(html: str) -> list[list[str]]:
    p = _RowParser()
    p.feed(html)
    p.close()
    return [r for r in p.rows if any(r)]


def num(text: str | None) -> float | None:
    """First number in text ('-0.8°C' -> -0.8); None for '-', '' or missing."""
    if text is None:
        return None
    m = re.search(r"-?\d+(?:[.,]\d+)?", text)
    if not m or text.strip() in ("-", "--"):
        return None
    return float(m.group(0).replace(",", "."))


def mez_iso(d: date, hh: int, mm: int = 0) -> str:
    # 24:00 would be invalid; roll over explicitly.
    dt = datetime(d.year, d.month, d.day, tzinfo=MEZ) + timedelta(hours=hh, minutes=mm)
    return dt.isoformat()


def _find_row(rows, label_prefix):
    for r in rows:
        if r and r[0].lower() == label_prefix.lower():
            return r
    for r in rows:
        if r and r[0].lower().startswith(label_prefix.lower()):
            return r
    return None


def _modified(html: str) -> str | None:
    text = re.sub(r"<[^>]+>", " ", unescape(html))
    m = re.search(r"Zuletzt geändert:\s*(\d{2})\.(\d{2})\.(\d{2})\s*-\s*(\d{2}):(\d{2})", text)
    if not m:
        return None
    dd, mo, yy, hh, mi = map(int, m.groups())
    return datetime(2000 + yy, mo, dd, hh, mi, tzinfo=MEZ).isoformat()


# --------------------------------------------------------------------------- parsers

def parse_current(html: str) -> dict:
    """Hourly overview (wetterakt.pl). Uses the most recent (last) column."""
    m = re.search(r'id="dt1"[^>]*>\s*(\d{2})\.(\d{2})\.(\d{4})\s*-\s*(\d{1,2})\s*Uhr', html)
    if not m:
        raise ParseError("current: Zeitstempel nicht gefunden")
    dd, mo, yyyy, hh = map(int, m.groups())
    day = date(yyyy, mo, dd)
    rows = table_rows(html)

    def last(label):
        r = _find_row(rows, label)
        return num(r[-1]) if r and len(r) > 1 else None

    data = {
        "measured_at": mez_iso(day, hh),
        "temp_2m": last("Temperatur 2 m"),
        "feels_like": last("Gefühlte Temperatur"),
        "temp_20cm": last("Temperatur 20 cm"),
        "temp_5cm": last("Bodentemp. 5 cm"),
        "rain_today": last("Niederschlag (∑ ab 0 Uhr)"),
        "leaf_wetness": last("Blattnässe"),
        "humidity": last("Rel. Luftfeuchte"),
        "wind_bft": last("Windstärke"),
        "wind_ms": last("Windgeschwindigkeit"),
        "radiation": last("Globalstrahlung (∑"),
    }
    rain_row = next((r for r in rows if r and r[0] == "Niederschlag"), None)
    data["rain_hour"] = num(rain_row[-1]) if rain_row and len(rain_row) > 1 else None
    if data["temp_2m"] is None:
        raise ParseError("current: Temperatur fehlt")
    data["source_modified"] = _modified(html)
    data["date"] = day.isoformat()
    return data


_DAY_RE = re.compile(r"^(Mo|Di|Mi|Do|Fr|Sa|So),\s*(\d{2})\.(\d{2})\.(\d{2})$")


def parse_forecast(html: str) -> dict:
    rows = table_rows(html)
    head = next((r for r in rows if len(r) > 2 and all(_DAY_RE.match(c) for c in r[1:])), None)
    if not head:
        raise ParseError("forecast: Tageszeile nicht gefunden")
    idx = rows.index(head)
    n = len(head) - 1
    days = []
    for c in head[1:]:
        wd, dd, mo, yy = _DAY_RE.match(c).groups()
        days.append({"date": date(2000 + int(yy), int(mo), int(dd)).isoformat(), "weekday": wd})
    text_row = rows[idx + 1] if idx + 1 < len(rows) else []
    if len(text_row) == n + 1 and text_row[0] == "":
        for d, t in zip(days, text_row[1:]):
            d["text"] = t

    def row(label):
        r = _find_row(rows, label)
        return r[1:n + 1] if r and len(r) >= n + 1 else [None] * n

    def pair(t):
        vals = re.findall(r"-?\d+(?:\.\d+)?", t or "")
        return (float(vals[0]), float(vals[1])) if len(vals) >= 2 else (None, None)

    for i, d in enumerate(days):
        tmin, tmax = pair(row("Temperatur")[i])
        fmin, fmax = pair(row("Gefühlte Temperatur")[i])
        d.update({
            "temp_min": tmin, "temp_max": tmax,
            "feels_min": fmin, "feels_max": fmax,
            "rain_mm": num(row("Niederschlag (0-23")[i]),
            "rain_risk": num(row("Niederschlagsrisiko")[i]),
            "sunshine_h": num(row("Sonnenscheindauer")[i]),
            "clouds": num(row("Bewölkung")[i]),
            "humidity": num(row("Rel. Luftfeuchte")[i]),
            "wind_dir": (row("Wind aus")[i] or None),
            "wind_bft": num(row("Windstärke")[i]),
            "wind_kmh": num(row("Windgeschwindigkeit")[i]),
            "gust_kmh": num(row("Max. Windgeschw")[i]),
            "pressure": num(row("Luftdruck")[i]),
            "ground_frost": (row("Bodenfrost")[i] or None),
            "sunrise": (re.search(r"\d{2}:\d{2}", row("Sonnenaufgang")[i] or "") or [None])[0],
            "sunset": (re.search(r"\d{2}:\d{2}", row("Sonnenuntergang")[i] or "") or [None])[0],
        })
    if all(d["temp_max"] is None for d in days):
        raise ParseError("forecast: keine Temperaturen")
    return {"issued_at": _modified(html), "days": days}


# Header names with all whitespace and hyphenation removed.
_HIST_COLS = {
    "Temp.(2m)": "temp_2m",
    "Temp.(20cm)": "temp_20cm",
    "Luftfeuchte": "humidity",
    "Wind": "wind_ms",
    "Blattnässe": "leaf_wetness",
    "Niederschlag": "rain",
}


def parse_history(html: str) -> dict:
    rows = table_rows(html)
    head = next((r for r in rows if len(r) > 3 and r[0] == "Datum" and r[1].startswith("Zeit")), None)
    if not head:
        raise ParseError("history: Kopfzeile nicht gefunden")
    cols = {}
    for i, h in enumerate(head):
        name = re.sub(r"\[.*?\]|-|\s", "", h)
        if name in _HIST_COLS:
            cols[i] = _HIST_COLS[name]
    samples = []
    cur_day = None
    for r in rows[rows.index(head) + 1:]:
        if len(r) < 2 or not re.fullmatch(r"\d{2}:\d{2}", r[1]):
            continue
        m = re.fullmatch(r"(\d{2})\.(\d{2})\.(\d{4})", r[0])
        if m:
            dd, mo, yyyy = map(int, m.groups())
            cur_day = date(yyyy, mo, dd)
        if cur_day is None:
            continue
        hh, mi = map(int, r[1].split(":"))
        s = {"t": mez_iso(cur_day, hh, mi)}
        for i, key in cols.items():
            s[key] = num(r[i]) if i < len(r) else None
        samples.append(s)
    if not samples:
        raise ParseError("history: keine Messwerte")
    samples.sort(key=lambda s: s["t"])
    # Drop duplicate timestamps, keep first occurrence.
    uniq, seen = [], set()
    for s in samples:
        if s["t"] not in seen:
            seen.add(s["t"])
            uniq.append(s)
    return {"interval_min": 5, "samples": uniq, "source_modified": _modified(html)}


def parse_daily_rain(html: str, day: date) -> float | None:
    """Daily precipitation sum for ``day`` from the monthly table, or None if not yet available."""
    rows = table_rows(html)
    head = next((r for r in rows if r and r[0] == "Datum"), None)
    if not head:
        raise ParseError("daily: Kopfzeile nicht gefunden")
    col = next((i for i, h in enumerate(head) if h.startswith("Niederschlag")), None)
    if col is None:
        raise ParseError("daily: Spalte Niederschlag fehlt")
    title = next((c for r in rows for c in r if c.startswith("Tagesmittelwerte ") and ":" in c), "")
    months = ["Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"]
    mt = re.search(r":\s*(\w+)\s+(\d{4})", title)
    if mt and not (mt.group(2) == str(day.year) and mt.group(1)[:3] in (months[day.month - 1], day.strftime("%b"))):
        raise ParseError(f"daily: falscher Monat ({mt.group(1)} {mt.group(2)})")
    label = day.strftime("%d.%m.")
    for r in rows:
        if r and r[0] == label and len(r) > col:
            return num(r[col])
    return None


# --------------------------------------------------------------------------- fetching

def fetch(url: str) -> str:
    req = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "de",
        "Cache-Control": "no-cache, no-store",
        "Pragma": "no-cache",
    })
    for attempt in (1, 2):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = resp.read()
                charset = resp.headers.get_content_charset() or "utf-8"
            break
        except urllib.error.HTTPError as e:
            if e.code != 429:
                raise RuntimeError(f"HTTP {e.code}") from e
            retry_after = e.headers.get("Retry-After")
            wait = int(retry_after) if (retry_after or "").isdigit() else 15
            if attempt == 2 or wait > RETRY_429_MAX_WAIT_S:
                raise RuntimeError(f"Rate-Limit erreicht (HTTP 429, Retry-After={retry_after})") from e
            print(f"INFO: HTTP 429, neuer Versuch in {wait} s", file=sys.stderr)
            time.sleep(wait)
        except (urllib.error.URLError, TimeoutError) as e:
            raise RuntimeError(f"Netzwerkfehler: {getattr(e, 'reason', e)}") from e
    return body.decode(charset, errors="replace")


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def failed_section(prev: dict | None, e: Exception) -> dict:
    msg = f"{type(e).__name__}: {e}" if not isinstance(e, (RuntimeError, ParseError)) else str(e)
    print(f"WARN: {msg}", file=sys.stderr)
    if prev and prev.get("data") is not None:
        return {"status": "stale", "updated_at": prev.get("updated_at"), "error": msg, "data": prev["data"]}
    return {"status": "error", "updated_at": None, "error": msg, "data": None}


def collect(prev: dict, fetcher=fetch, today_mez: date | None = None) -> dict:
    steps = collection_steps(prev or {})
    step = next(steps)
    requests_made = 0
    while True:
        key, url, parser = step
        try:
            if requests_made and fetcher is fetch:
                time.sleep(REQUEST_PAUSE_S)
            requests_made += 1
            result = successful_section(parser(fetcher(url)))
        except Exception as e:
            result = failed_section((prev or {}).get(key), e)
        try:
            step = steps.send(result)
        except StopIteration as finished:
            return finished.value


async def collect_async(prev: dict, fetcher, pause=REQUEST_PAUSE_S, sleep=asyncio.sleep) -> dict:
    """Run the same collection steps with nonblocking network requests and pauses."""
    prev = prev or {}
    steps = collection_steps(prev)
    step = next(steps)
    requests_made = 0
    while True:
        key, url, parser = step
        try:
            if requests_made and pause:
                await sleep(pause)
            requests_made += 1
            body = fetcher(url)
            if inspect.isawaitable(body):
                body = await body
            result = successful_section(parser(body))
        except Exception as e:  # each failed section is logged and explicitly marked
            result = failed_section(prev.get(key), e)
        try:
            step = steps.send(result)
        except StopIteration as finished:
            return finished.value


def successful_section(data):
    return {"status": "ok", "updated_at": now_iso(), "error": None, "data": data}


def collection_steps(prev):
    """Yield requests/parsers and accept section results, including rain dependencies."""
    current = yield "current", URLS["current"], parse_current
    forecast = yield "forecast", URLS["forecast"], parse_forecast
    history = yield "history", URLS["history"], parse_history

    if current["status"] != "ok":
        rain_sec = failed_section(prev.get("rain"), RuntimeError(
            "Tagesniederschlag heute nicht verfügbar (Aktuell-Abruf fehlgeschlagen)"))
    else:
        cur = current["data"]
        today = date.fromisoformat(cur["date"])
        yesterday = today - timedelta(days=1)

        def rain(html):
            y_mm = parse_daily_rain(html, yesterday)
            if y_mm is None:
                prev_rain = (prev.get("rain") or {}).get("data") or {}
                py = prev_rain.get("yesterday") or {}
                if py.get("date") == yesterday.isoformat():
                    y_mm = py.get("mm")
            return {
                "today": {"date": today.isoformat(), "mm": cur["rain_today"], "as_of": cur["measured_at"]},
                "yesterday": {"date": yesterday.isoformat(), "mm": y_mm},
            }

        rain_sec = yield "rain", URLS["daily"].format(y=yesterday.year, m=yesterday.month), rain
    return {
        "station": "Berghausen (372 m), Rheinland-Pfalz",
        "source": "Agrarmeteorologie Rheinland-Pfalz (wetter.rlp.de)",
        "source_url": STATION_URL,
        "generated_at": now_iso(),
        "current": current,
        "forecast": forecast,
        "history": history,
        "rain": rain_sec,
    }


def load_previous(path_or_url: str | None) -> dict:
    if not path_or_url:
        return {}
    try:
        if re.match(r"https?://", path_or_url):
            req = urllib.request.Request(path_or_url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read().decode("utf-8"))
        with open(path_or_url, encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:  # noqa: BLE001
        print(f"INFO: keine vorherigen Daten ({e})", file=sys.stderr)
        return {}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", required=True, help="Ziel-JSON")
    ap.add_argument("--previous", help="Pfad oder URL der zuletzt veröffentlichten JSON")
    args = ap.parse_args(argv)
    result = collect(load_previous(args.previous))
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, separators=(",", ":"))
    statuses = {k: result[k]["status"] for k in ("current", "forecast", "history", "rain")}
    print(json.dumps(statuses))
    history = result["history"].get("data")
    if history and history.get("samples"):
        latest = history["samples"][-1]["t"]
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(latest)).total_seconds() / 60
        print(f"Latest station measurement: {latest} ({age:.1f} minutes old); "
              f"provider publication: {history.get('source_modified')}; "
              f"collected: {result['history']['updated_at']}")
    # Fail the job only if nothing at all could be fetched, so problems are visible.
    return 1 if all(s != "ok" for s in statuses.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
