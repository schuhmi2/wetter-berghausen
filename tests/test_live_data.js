"use strict";

const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { test } = require("node:test");
const vm = require("node:vm");
const source = readFileSync(join(__dirname, "../site/app.js"), "utf8");

function harness(endpoint = "https://weather.example/weather.json") {
  let now = Date.parse("2026-11-29T12:29:59Z");
  class Clock extends Date {
    constructor(...args) { super(...(args.length ? args : [now])); }
    static now() { return now; }
  }
  const status = { textContent: "" };
  const warning = { hidden: true, textContent: "" };
  const sections = Object.fromEntries(["current", "forecast", "history", "rain"].map((key) =>
    [key, { innerHTML: "", querySelectorAll: () => [] }]));
  const events = {}, intervals = [], timers = new Map();
  let transport = async () => { throw new Error("offline"); };
  let calls = 0;
  const context = {
    Date: Clock, URL, AbortController,
    WEATHER_API_URL: endpoint,
    document: {
      hidden: true,
      getElementById: () => status,
      querySelectorAll: () => [],
      querySelector: (selector) => {
        if (selector === "[data-measure-warning]") return warning;
        return sections[selector.match(/data-section="(\w+)"/)[1]];
      },
      addEventListener: (name, handler) => { events[name] = handler; },
    },
    getComputedStyle: () => ({ getPropertyValue: () => "#123456" }),
    fetch: (...args) => { calls++; return transport(...args); },
    setInterval: (handler, delay) => { intervals.push({ handler, delay }); },
    setTimeout: (handler) => { const id = timers.size + 1; timers.set(id, handler); return id; },
    clearTimeout: (id) => timers.delete(id),
  };
  const api = vm.runInNewContext(`${source}\n({load,refreshAges,latestReading,getData:()=>lastData})`, context);
  context.document.hidden = false;
  return {
    ...api, context, status, warning, sections, events, intervals, timers,
    setNow: (time) => { now = Date.parse(time); },
    setTransport: (fn) => { transport = fn; },
    calls: () => calls,
  };
}

function snapshot() {
  return {
    generated_at: "2026-11-29T12:29:00Z",
    current: { status: "ok", data: { measured_at: "2026-11-29T12:00:00Z", temp_2m: 1, temp_5cm: 0 } },
    history: { status: "ok", data: { interval_min: 5, samples: [
      { t: "2026-11-29T12:05:00Z", temp_2m: 2 },
      { t: "2026-11-29T12:10:00Z", temp_2m: 3 },
    ] } },
    rain: { status: "error", data: null },
    forecast: { status: "error", data: null },
  };
}

const response = (data) => ({ ok: true, json: async () => data });

test("missing or unsafe endpoint configuration fails visibly without a static fallback", async () => {
  const missing = harness("");
  await missing.load();
  assert.equal(missing.calls(), 0);
  assert.match(missing.status.textContent, /Live-Datenadresse fehlt/);
  const unsafe = harness("http://weather.example/weather.json");
  await unsafe.load();
  assert.equal(unsafe.calls(), 0);
  assert.match(unsafe.status.textContent, /Ungültige Live-Datenadresse/);
});

test("an open page crosses the exact twenty-minute threshold without new JSON", async () => {
  const h = harness();
  h.setTransport(async () => response(snapshot()));
  await h.load();
  h.refreshAges();
  assert.equal(h.warning.hidden, true);
  assert.doesNotMatch(h.status.textContent, /Messung älter als 20 Minuten/);
  h.setNow("2026-11-29T12:30:00Z");
  h.refreshAges();
  assert.equal(h.warning.hidden, true);
  h.setNow("2026-11-29T12:30:01Z");
  h.refreshAges();
  assert.equal(h.warning.hidden, false);
  assert.match(h.status.textContent, /Messung älter als 20 Minuten/);
  assert.match(h.warning.textContent, /älter als 20 Minuten/);
  assert.equal(h.calls(), 1);
});

test("missing latest temperature does not hide the newest usable measurement", () => {
  const h = harness(), data = snapshot();
  data.history.data.samples.push({ t: "2026-11-29T12:15:00Z", temp_2m: null });
  assert.equal(h.latestReading(data.current, data.history).at, "2026-11-29T12:10:00Z");
});

test("load failures preserve displayed data and remain visible during age updates", async () => {
  const h = harness(), data = snapshot();
  h.setTransport(async () => response(data));
  await h.load();
  const html = h.sections.current.innerHTML;
  h.setTransport(async () => { throw new Error("offline"); });
  await h.load();
  h.refreshAges();
  assert.match(h.status.textContent, /offline/);
  assert.equal(h.sections.current.innerHTML, html);
  assert.equal(h.getData(), data);
  h.setTransport(async () => response(data));
  await h.load();  // same generated_at must still clear the error
  assert.doesNotMatch(h.status.textContent, /fehlgeschlagen/);
});

test("service errors are shown even when collection time and cached readings are unchanged", async () => {
  const h = harness(), data = snapshot();
  h.setTransport(async () => response(data));
  await h.load();
  const html = h.sections.current.innerHTML;
  const failed = { ...data, service: { error: "Abruf abgebrochen: broken" } };
  h.setTransport(async () => response(failed));
  await h.load();
  h.refreshAges();
  assert.match(h.status.textContent, /Abruf abgebrochen: broken/);
  assert.equal(h.sections.current.innerHTML, html);
  assert.equal(h.getData().generated_at, data.generated_at);
});

test("visible tabs poll each minute, hidden tabs wait and returning tabs refresh", async () => {
  const h = harness();
  h.setTransport(async (url, options) => {
    assert.equal(url, "https://weather.example/weather.json");
    assert.equal(options.cache, "no-store");
    assert.ok(options.signal instanceof AbortSignal);
    return response(snapshot());
  });
  assert.equal(h.intervals.length, 2);
  assert.ok(h.intervals.every((i) => i.delay === 60000));
  h.context.document.hidden = true;
  await h.load();
  assert.equal(h.calls(), 0);
  h.context.document.hidden = false;
  h.events.visibilitychange();
  await Promise.resolve();
  await Promise.resolve();
  assert.equal(h.calls(), 1);
});

test("concurrent loads share a single bounded request", async () => {
  const h = harness();
  let complete;
  h.setTransport(() => new Promise((resolve) => { complete = resolve; }));
  const first = h.load();
  await h.load();
  assert.equal(h.calls(), 1);
  assert.equal(h.timers.size, 1);
  complete(response(snapshot()));
  await first;
  assert.equal(h.timers.size, 0);
});

test("a stalled response times out and permits the next refresh", async () => {
  const h = harness();
  h.setTransport((url, { signal }) => new Promise((resolve, reject) => {
    signal.addEventListener("abort", () => reject(new Error("timeout")), { once: true });
  }));
  const pending = h.load();
  [...h.timers.values()][0]();
  await pending;
  assert.match(h.status.textContent, /timeout/);
  h.setTransport(async () => response(snapshot()));
  await h.load();
  assert.equal(h.calls(), 2);
  assert.doesNotMatch(h.status.textContent, /timeout/);
});

test("invalid JSON and first-collection failures never replace a good snapshot", async () => {
  const h = harness(), data = snapshot();
  h.setTransport(async () => response(data));
  await h.load();
  h.setTransport(async () => response({ generated_at: "invalid" }));
  await h.load();
  assert.equal(h.getData(), data);
  assert.match(h.status.textContent, /Ungültige Wetterdaten/);
  const malformed = snapshot();
  malformed.history.data = {};
  h.setTransport(async () => response(malformed));
  await h.load();
  assert.equal(h.getData(), data);
  assert.match(h.status.textContent, /Ungültige Wetterdaten/);
  h.setTransport(async () => ({ ok: false, status: 503 }));
  await h.load();
  assert.equal(h.getData(), data);
  assert.match(h.status.textContent, /HTTP 503/);
});
