"use strict";

const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { test } = require("node:test");
const vm = require("node:vm");

const source = readFileSync(join(__dirname, "../site/app.js"), "utf8");
const { setupInteractiveCharts, renderCurrent } = vm.runInNewContext(`${source}\n({ setupInteractiveCharts, renderCurrent })`, {
  document: { addEventListener() {} },
  WEATHER_API_URL: "https://weather.example/weather.json",
  URL, AbortController,
  setTimeout() {}, clearTimeout() {},
  fetch: () => new Promise(() => {}),
  setInterval() {},
});

class Element {
  constructor() {
    this.attributes = {};
    this.handlers = {};
  }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  addEventListener(name, handler) { this.handlers[name] = handler; }
}

function chart(series, unit, samples) {
  const svg = new Element();
  svg.getBoundingClientRect = () => ({ left: 20, width: 720 });
  const selection = new Element();
  const points = series.map(() => new Element());
  const readout = { textContent: "" };
  const figure = {
    dataset: { series: JSON.stringify(series), unit, yMin: "-10", yMax: "10" },
    querySelector: (selector) => ({ svg, ".chart-selection": selection, ".chart-readout": readout }[selector]),
    querySelectorAll: () => points,
  };
  setupInteractiveCharts({ querySelectorAll: () => [figure] }, samples, 5);
  return { svg, selection, points, readout };
}

function clickAtFraction(svg, fraction) {
  const chartX = 30 + fraction * (360 - 30 - 6);
  svg.handlers.click({ clientX: 20 + chartX * 720 / 360 });
}

test("ground temperature remains visible and identifies its hourly timestamp", () => {
  const current = {
    status: "ok",
    data: { measured_at: "2026-11-28T12:00:00+01:00", temp_2m: 1, temp_5cm: 0 },
  };
  const history = { data: { samples: [{ t: "2026-11-28T12:05:00+01:00", temp_2m: 2 }] } };
  const html = renderCurrent(current, history);
  assert.match(html, /Bodentemperatur 5 cm \(bis 12:00 Uhr\).*0,0\s*°C/);

  current.data.temp_5cm = null;
  assert.match(renderCurrent(current, history), /Bodentemperatur 5 cm.*<div class="v">–<\/div>/);
});

test("click selects the nearest timestamp and shows both temperature series", () => {
  const samples = [
    { t: "2026-11-28T12:00:00+01:00", temp_2m: 1.2, temp_20cm: -2.3 },
    { t: "2026-11-28T12:05:00+01:00", temp_2m: 3.4, temp_20cm: null },
    { t: "2026-11-28T12:10:00+01:00", temp_2m: -5.6, temp_20cm: 2 },
  ];
  const c = chart([{ key: "temp_2m", label: "2 m" }, { key: "temp_20cm", label: "20 cm" }], "°C", samples);
  assert.match(c.readout.textContent, /12:10.*2 m: -5,6/);

  clickAtFraction(c.svg, 0.53);
  assert.match(c.readout.textContent, /12:05.*2 m: 3,4.*20 cm: nicht verfügbar/);
  assert.equal(c.svg.attributes["aria-valuenow"], "1");
  assert.equal(c.svg.attributes["aria-valuetext"], c.readout.textContent);
  assert.equal(c.points[0].attributes.visibility, "visible");
  assert.equal(c.points[1].attributes.visibility, "hidden");
});

test("rainfall zero is selectable and gaps do not invent a measurement", () => {
  const samples = [
    { t: "2026-11-28T12:00:00+01:00", rain: 0 },
    { t: "2026-11-28T12:10:00+01:00", rain: 1.2 },
  ];
  const c = chart([{ key: "rain", label: "Niederschlag" }], "mm", samples);
  clickAtFraction(c.svg, 0);
  assert.match(c.readout.textContent, /12:00.*Niederschlag: 0,0.*mm/);
  assert.equal(c.points[0].attributes.visibility, "visible");

  clickAtFraction(c.svg, 0.5);
  assert.match(c.readout.textContent, /12:05.*Keine Messung/);
  assert.equal(c.points[0].attributes.visibility, "hidden");
  assert.equal(c.selection.attributes.visibility, "visible");
});

test("keyboard controls select previous, first and last samples", () => {
  const samples = [
    { t: "2026-11-28T12:00:00+01:00", humidity: 0 },
    { t: "2026-11-28T12:05:00+01:00", humidity: 60 },
    { t: "2026-11-28T12:10:00+01:00", humidity: 75 },
  ];
  const c = chart([{ key: "humidity", label: "Luftfeuchte", digits: 0 }], "%", samples);
  let prevented = false;
  const press = (key) => c.svg.handlers.keydown({ key, preventDefault: () => { prevented = true; } });

  press("ArrowLeft");
  assert.equal(prevented, true);
  assert.match(c.readout.textContent, /12:05.*Luftfeuchte: 60.*%/);
  press("Home");
  assert.match(c.readout.textContent, /12:00.*Luftfeuchte: 0.*%/);
  press("End");
  assert.match(c.readout.textContent, /12:10.*Luftfeuchte: 75.*%/);
});
