"use strict";

const DATA_URL = globalThis.WEATHER_API_URL || "";
const TZ = "Europe/Berlin";
const RELOAD_MS = 60 * 1000;
const STALE_DATA_MIN = 10;
const STALE_MEASURE_MIN = 20;

const fmtTime = new Intl.DateTimeFormat("de-DE", { timeZone: TZ, hour: "2-digit", minute: "2-digit" });
const fmtDateTime = new Intl.DateTimeFormat("de-DE", {
  timeZone: TZ, weekday: "short", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit",
});
const fmtDay = new Intl.DateTimeFormat("de-DE", { timeZone: TZ, weekday: "short", day: "2-digit", month: "2-digit" });

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const has = (v) => v !== null && v !== undefined && !Number.isNaN(v);
const n = (v, digits = 1) => (has(v) ? Number(v).toLocaleString("de-DE", { minimumFractionDigits: digits, maximumFractionDigits: digits }) : "–");
const withUnit = (v, unit, digits = 1) => (has(v) ? `${n(v, digits)}\u202f${unit}` : "–");
const minutesAgo = (iso) => (Date.now() - new Date(iso).getTime()) / 60000;
const dayFromIso = (d) => new Date(`${d}T12:00:00Z`);

function ago(iso) {
  const m = Math.round(minutesAgo(iso));
  if (m < 1) return "gerade eben";
  if (m < 60) return `vor ${m} Min.`;
  const h = Math.floor(m / 60);
  if (h < 48) return `vor ${h} Std. ${m % 60} Min.`;
  return `vor ${Math.floor(h / 24)} Tagen`;
}

function notice(sec, label) {
  if (!sec || sec.status === "ok") return "";
  if (sec.status === "stale") {
    return `<p class="note stale">⚠️ ${esc(label)} konnte zuletzt nicht abgerufen werden (${esc(sec.error)}). Angezeigt: Stand ${sec.updated_at ? esc(fmtDateTime.format(new Date(sec.updated_at))) : "unbekannt"}.</p>`;
  }
  return `<p class="note error">❌ ${esc(label)} derzeit nicht verfügbar${sec.error ? ` (${esc(sec.error)})` : ""}.</p>`;
}

function kv(k, v) {
  return `<div class="kv"><div class="k">${esc(k)}</div><div class="v">${v}</div></div>`;
}

function latestReading(sec, hist) {
  const c = sec?.data;
  const sample = hist?.data?.samples?.findLast((s) => has(s.temp_2m) && Number.isFinite(new Date(s.t).getTime()));
  const useSample = sample && (!c || new Date(sample.t) > new Date(c.measured_at));
  return { sample, useSample, at: useSample ? sample.t : c?.measured_at };
}

function renderCurrent(sec, hist) {
  const c = sec?.data;
  if (!c) return notice(sec, "Aktuelle Werte");
  // Newest 5-minute sample is more recent than the hourly overview.
  const { sample: s, useSample, at } = latestReading(sec, hist);
  const t = useSample ? s.temp_2m : c.temp_2m;
  const old = `<p class="note stale" data-measure-warning${minutesAgo(at) > STALE_MEASURE_MIN ? "" : " hidden"}>⚠️ Letzte Messung ${esc(ago(at))}; älter als 20 Minuten.</p>`;
  return `${notice(sec, "Aktuelle Werte")}${old}
    <div class="hero">
      <span class="temp">${n(t)}°</span>
      <span class="feels">gefühlt ${withUnit(c.feels_like, "°C", 0)}</span>
    </div>
    <div class="grid">
      ${kv("Luftfeuchte", withUnit(useSample && has(s.humidity) ? s.humidity : c.humidity, "%", 0))}
      ${kv("Wind", `${withUnit(useSample && has(s.wind_ms) ? s.wind_ms : c.wind_ms, "m/s")}${has(c.wind_bft) ? ` · ${n(c.wind_bft, 0)} Bft` : ""}`)}
      ${kv("Temp. 20 cm", withUnit(useSample && has(s.temp_20cm) ? s.temp_20cm : c.temp_20cm, "°C"))}
      ${kv(`Bodentemperatur 5 cm (bis ${fmtTime.format(new Date(c.measured_at))} Uhr)`, withUnit(c.temp_5cm, "°C"))}
      ${kv("Blattnässe", withUnit(useSample && has(s.leaf_wetness) ? s.leaf_wetness : c.leaf_wetness, "%", 0))}
      ${kv("Regen letzte Std.", withUnit(c.rain_hour, "mm"))}
      ${kv("Strahlung heute", withUnit(c.radiation, "Wh/m²", 0))}
    </div>
    <p class="meta">Gemessen ${esc(fmtDateTime.format(new Date(at)))} (<span data-measured-at="${esc(at)}">${esc(ago(at))}</span>)${useSample ? " · 5-Min-Wert" : " · Stundenmittel"}</p>`;
}

function renderRain(sec) {
  const r = sec?.data;
  if (!r) return notice(sec, "Niederschlag");
  const today = r.today || {};
  const y = r.yesterday || {};
  return `${notice(sec, "Niederschlag")}
    <div class="rain">
      ${kv(`Heute (${fmtDay.format(dayFromIso(today.date))})`, withUnit(today.mm, "mm"))}
      ${kv(`Gestern (${fmtDay.format(dayFromIso(y.date))})`, has(y.mm) ? withUnit(y.mm, "mm") : "noch nicht verfügbar")}
    </div>
    <p class="meta">Heute: Summe ab 0 Uhr, Stand ${today.as_of ? esc(fmtTime.format(new Date(today.as_of))) + " Uhr" : "–"}. Gestern: Tagessumme der Station.</p>`;
}

function icon(text = "") {
  const t = text.toLowerCase();
  if (t.includes("gewitter")) return "⛈️";
  if (t.includes("schnee")) return "🌨️";
  if (t.includes("regen") || t.includes("schauer")) return "🌧️";
  if (t.includes("nebel")) return "🌫️";
  if (t.includes("bedeckt")) return "☁️";
  if (t.includes("wechselnd") || t.includes("heiter")) return "⛅";
  if (t.includes("bewölkt")) return "🌥️";
  if (t.includes("sonnig") || t.includes("klar")) return "☀️";
  return "🌡️";
}

function renderForecast(sec) {
  const f = sec?.data;
  if (!f) return notice(sec, "Vorhersage");
  const days = f.days.map((d) => `
    <article class="day" aria-label="${esc(fmtDay.format(dayFromIso(d.date)))}">
      <div class="d">${esc(d.weekday)}, ${esc(fmtDay.format(dayFromIso(d.date)).split(", ")[1] || "")}</div>
      <div class="icon" aria-hidden="true">${icon(d.text)}</div>
      <div class="txt">${esc(d.text || "")}</div>
      <div class="t"><span class="max">${n(d.temp_max, 0)}°</span> / <span class="min">${n(d.temp_min, 0)}°</span></div>
      <ul>
        <li>💧 ${withUnit(d.rain_mm, "mm", 0)} · ${withUnit(d.rain_risk, "%", 0)}</li>
        <li>💨 ${esc(d.wind_dir || "")} ${withUnit(d.wind_kmh, "km/h", 0)}</li>
        <li>☀️ ${withUnit(d.sunshine_h, "h", 0)}${d.ground_frost === "ja" ? " · Bodenfrost" : ""}</li>
      </ul>
    </article>`).join("");
  return `${notice(sec, "Vorhersage")}<div class="days">${days}</div>
    <p class="meta">Vorhersage der Station (meteoblue), erstellt ${f.issued_at ? esc(fmtDateTime.format(new Date(f.issued_at))) : "–"}.</p>`;
}

// ---------- SVG charts -------------------------------------------------------

const W = 360, H = 150, PAD = { l: 30, r: 6, t: 8, b: 18 };

function scales(samples, { min, max, span = 1 }) {
  const xs = samples.map((s) => new Date(s.t).getTime());
  const x0 = Math.min(...xs), x1 = Math.max(...xs);
  let y0 = min, y1 = max;
  if (y1 - y0 < span) {
    const extra = span - (y1 - y0);
    if (y0 === 0) y1 += extra; else { y0 -= extra / 2; y1 += extra / 2; }
  }
  const X = (t) => PAD.l + ((t - x0) / Math.max(1, x1 - x0)) * (W - PAD.l - PAD.r);
  const Y = (v) => H - PAD.b - ((v - y0) / (y1 - y0)) * (H - PAD.t - PAD.b);
  return { X, Y, x0, x1, y0, y1 };
}

function axes({ X, Y, x0, x1, y0, y1 }, unit) {
  let g = "";
  for (let i = 0; i <= 3; i++) {
    const v = y0 + ((y1 - y0) * i) / 3;
    g += `<line class="axis" x1="${PAD.l}" x2="${W - PAD.r}" y1="${Y(v)}" y2="${Y(v)}"/>`;
    g += `<text x="${PAD.l - 4}" y="${Y(v) + 4}" text-anchor="end">${n(v, Math.abs(y1 - y0) <= 6 ? 1 : 0)}</text>`;
  }
  const step = 6 * 3600e3;
  const first = Math.ceil(x0 / step) * step;
  for (let t = first; t <= x1; t += step) {
    g += `<text x="${X(t)}" y="${H - 6}" text-anchor="middle">${fmtTime.format(new Date(t))}</text>`;
  }
  g += `<text x="${PAD.l + 2}" y="${PAD.t + 2}" dominant-baseline="hanging">${esc(unit)}</text>`;
  return g;
}

function linePath(samples, key, X, Y) {
  let d = "", prev = null;
  for (const s of samples) {
    const t = new Date(s.t).getTime();
    if (!has(s[key])) { prev = null; continue; }
    const gap = prev !== null && t - prev > 11 * 60e3; // missing samples stay visible as gaps
    d += `${!prev || gap ? "M" : "L"}${X(t).toFixed(1)},${Y(s[key]).toFixed(1)}`;
    prev = t;
  }
  return d;
}

function chartFigure(samples, series, title, unit, sc, description, heading, content) {
  const chartSeries = series.map(({ key, label, digits }) => ({ key, label, digits }));
  const points = series.map((se) =>
    `<circle class="chart-point" r="3" fill="${esc(se.color)}" visibility="hidden"/>`).join("");
  return `<figure class="chart" data-series="${esc(JSON.stringify(chartSeries))}" data-unit="${esc(unit)}"
      data-y-min="${sc.y0}" data-y-max="${sc.y1}">
    <h3>${esc(title)} ${heading}</h3>
    <svg viewBox="0 0 ${W} ${H}" role="slider" tabindex="0"
      aria-label="${esc(title)}. ${esc(description)}. Messzeitpunkt mit Pfeiltasten wählen."
      aria-valuemin="0" aria-valuemax="${samples.length - 1}" aria-valuenow="${samples.length - 1}">
      ${axes(sc, unit)}${content}
      <line class="chart-selection" y1="${PAD.t}" y2="${H - PAD.b}" visibility="hidden"/>
      ${points}
      <rect class="chart-hit" x="${PAD.l}" y="${PAD.t}" width="${W - PAD.l - PAD.r}" height="${H - PAD.t - PAD.b}"/>
    </svg>
    <figcaption class="chart-readout" aria-live="polite"></figcaption>
  </figure>`;
}

function lineChart(samples, series, title, unit, opts) {
  const vals = series.flatMap((se) => samples.map((s) => s[se.key]).filter(has));
  if (!vals.length) return "";
  const sc = scales(samples, {
    span: opts?.span, min: opts?.min ?? Math.floor(Math.min(...vals)), max: Math.ceil(Math.max(...vals)),
  });
  const paths = series.map((se) => `<path d="${linePath(samples, se.key, sc.X, sc.Y)}" fill="none" stroke="${se.color}" stroke-width="2" stroke-linejoin="round"/>`).join("");
  const legend = series.length > 1 ? series.map((se) => `<span style="color:${se.color}">● ${esc(se.label)}</span>`).join(" ") : "";
  const desc = series.map((se) => {
    const v = samples.map((s) => s[se.key]).filter(has);
    return v.length ? `${se.label}: min ${n(Math.min(...v))}, max ${n(Math.max(...v))} ${unit}` : `${se.label}: keine Werte`;
  }).join("; ");
  return chartFigure(samples, series, title, unit, sc, desc, legend, paths);
}

function barChart(samples, key, title, unit, color) {
  const vals = samples.map((s) => s[key]).filter(has);
  if (!vals.length) return "";
  const sc = scales(samples, { min: 0, max: Math.max(...vals), span: 0.5 });
  const bw = Math.max(1, (W - PAD.l - PAD.r) / 288);
  const bars = samples.filter((s) => has(s[key]) && s[key] > 0).map((s) => {
    const x = sc.X(new Date(s.t).getTime()), y = sc.Y(s[key]);
    return `<rect x="${(x - bw / 2).toFixed(1)}" y="${y.toFixed(1)}" width="${bw.toFixed(1)}" height="${(H - PAD.b - y).toFixed(1)}" fill="${color}"/>`;
  }).join("");
  const sum = vals.reduce((a, b) => a + b, 0);
  const series = [{ key, label: title, color }];
  return chartFigure(samples, series, title, unit, sc, `Summe ${n(sum)} ${unit}`,
    `<small>(Σ 24 h: ${withUnit(sum, unit)})</small>`, bars);
}

function setupInteractiveCharts(container, samples, intervalMinutes) {
  const times = samples.map((sample) => new Date(sample.t).getTime());
  const firstTime = times[0], lastTime = times[times.length - 1];
  const halfInterval = (intervalMinutes || 5) * 60e3 / 2;
  for (const figure of container.querySelectorAll(".chart")) {
    const series = JSON.parse(figure.dataset.series);
    const unit = figure.dataset.unit;
    const yMin = Number(figure.dataset.yMin), yMax = Number(figure.dataset.yMax);
    const svg = figure.querySelector("svg");
    const selection = figure.querySelector(".chart-selection");
    const points = figure.querySelectorAll(".chart-point");
    const readout = figure.querySelector(".chart-readout");
    let selected = samples.length - 1;

    function show(time, sample) {
      const x = PAD.l + ((time - firstTime) / Math.max(1, lastTime - firstTime)) * (W - PAD.l - PAD.r);
      selection.setAttribute("x1", x);
      selection.setAttribute("x2", x);
      selection.setAttribute("visibility", "visible");
      const values = series.map((se, i) => {
        const value = sample?.[se.key];
        const visible = has(value);
        points[i].setAttribute("visibility", visible ? "visible" : "hidden");
        if (visible) {
          points[i].setAttribute("cx", x);
          points[i].setAttribute("cy", H - PAD.b - ((value - yMin) / (yMax - yMin)) * (H - PAD.t - PAD.b));
        }
        return `${se.label}: ${visible ? withUnit(value, unit, se.digits ?? 1) : "nicht verfügbar"}`;
      });
      const timestamp = fmtDateTime.format(new Date(time));
      const text = sample ? `${timestamp} · ${values.join(" · ")}` : `${timestamp} · Keine Messung`;
      readout.textContent = text;
      svg.setAttribute("aria-valuenow", selected);
      svg.setAttribute("aria-valuetext", text);
    }

    svg.addEventListener("click", (event) => {
      const bounds = svg.getBoundingClientRect();
      const x = (event.clientX - bounds.left) * W / bounds.width;
      const fraction = Math.max(0, Math.min(1, (x - PAD.l) / (W - PAD.l - PAD.r)));
      const time = firstTime + fraction * (lastTime - firstTime);
      selected = times.reduce((best, candidate, i) =>
        Math.abs(candidate - time) < Math.abs(times[best] - time) ? i : best, 0);
      if (Math.abs(times[selected] - time) <= halfInterval) {
        show(times[selected], samples[selected]);
      } else {
        const missingTime = Math.round(time / (halfInterval * 2)) * (halfInterval * 2);
        show(missingTime, null);
      }
    });

    svg.addEventListener("keydown", (event) => {
      if (event.key === "ArrowLeft" || event.key === "ArrowDown") selected = Math.max(0, selected - 1);
      else if (event.key === "ArrowRight" || event.key === "ArrowUp") selected = Math.min(samples.length - 1, selected + 1);
      else if (event.key === "Home") selected = 0;
      else if (event.key === "End") selected = samples.length - 1;
      else return;
      event.preventDefault();
      show(times[selected], samples[selected]);
    });

    show(times[selected], samples[selected]);
  }
}

function renderHistory(sec) {
  const h = sec?.data;
  if (!h || !h.samples?.length) return notice(sec, "5-Minuten-Werte");
  const s = h.samples;
  const css = getComputedStyle(document.documentElement);
  const c = (v) => css.getPropertyValue(v).trim();
  const rows = s.slice().reverse().map((r) => `<tr><td>${esc(fmtDateTime.format(new Date(r.t)))}</td><td>${n(r.temp_2m)}</td><td>${n(r.temp_20cm)}</td><td>${n(r.humidity, 0)}</td><td>${n(r.wind_ms)}</td><td>${n(r.leaf_wetness, 0)}</td><td>${n(r.rain)}</td></tr>`).join("");
  return `${notice(sec, "5-Minuten-Werte")}
    <p class="chart-hint">Tippen oder klicken für Messwerte; mit den Pfeiltasten den Zeitpunkt ändern.</p>
    ${lineChart(s, [{ key: "temp_2m", label: "2 m", color: c("--warm") }, { key: "temp_20cm", label: "20 cm", color: c("--cold") }], "Temperatur", "°C", { span: 2 })}
    ${barChart(s, "rain", "Niederschlag", "mm", c("--rain"))}
    ${lineChart(s, [{ key: "wind_ms", label: "Wind", color: "#4a9d6f" }], "Wind", "m/s", { min: 0, span: 2 })}
    ${lineChart(s, [{ key: "humidity", label: "Luftfeuchte", color: "#8a63c4", digits: 0 }], "Luftfeuchte", "%", { span: 10 })}
    <details><summary>Tabelle (${s.length} Werte)</summary>
      <div class="tablewrap"><table>
        <thead><tr><th>Zeit</th><th>Temp. 2 m °C</th><th>20 cm °C</th><th>Feuchte %</th><th>Wind m/s</th><th>Blattn. %</th><th>Regen mm</th></tr></thead>
        <tbody>${rows}</tbody>
      </table></div>
    </details>
    <p class="meta">${s.length} Messwerte von ${esc(fmtDateTime.format(new Date(s[0].t)))} bis ${esc(fmtDateTime.format(new Date(s[s.length - 1].t)))}. Lücken = fehlende Messwerte.</p>`;
}

// ---------- main -------------------------------------------------------------

let lastData = null;
let lastLoadError = null;
let loading = false;

function render(data) {
  const set = (name, html) => { document.querySelector(`[data-section="${name}"]`).innerHTML = html; };
  set("current", renderCurrent(data.current, data.history));
  set("rain", renderRain(data.rain));
  set("forecast", renderForecast(data.forecast));
  set("history", renderHistory(data.history));
  if (data.history?.data?.samples?.length) {
    setupInteractiveCharts(document.querySelector('[data-section="history"]'),
      data.history.data.samples, data.history.data.interval_min);
  }
  updateStatus();
}

function updateStatus(err = lastLoadError) {
  const el = document.getElementById("status");
  if (!lastData) { el.textContent = err ? `Daten konnten nicht geladen werden (${err}).` : "Lade Daten …"; return; }
  const g = lastData.generated_at;
  let txt = `Letzter Abruf ${fmtDateTime.format(new Date(g))} (${ago(g)})`;
  const { at } = latestReading(lastData.current, lastData.history);
  if (at) txt += ` · Messung ${fmtTime.format(new Date(at))} (${ago(at)})`;
  const sourceUpdated = lastData.history?.data?.source_modified;
  if (sourceUpdated) txt += ` · Stationsseite ${fmtTime.format(new Date(sourceUpdated))}`;
  if (minutesAgo(g) > STALE_DATA_MIN) txt += " – Aktualisierung verzögert";
  if (at && minutesAgo(at) > STALE_MEASURE_MIN) txt += " – Messung älter als 20 Minuten";
  if (lastData.service?.error) txt += ` – ${lastData.service.error}`;
  if (err) txt += ` – Neu laden fehlgeschlagen (${err})`;
  el.textContent = txt;
}

function refreshAges() {
  updateStatus();
  for (const element of document.querySelectorAll("[data-measured-at]")) {
    element.textContent = ago(element.dataset.measuredAt);
  }
  const warning = document.querySelector("[data-measure-warning]");
  if (warning && lastData) {
    const { at } = latestReading(lastData.current, lastData.history);
    warning.hidden = !at || minutesAgo(at) <= STALE_MEASURE_MIN;
    if (at) warning.textContent = `⚠️ Letzte Messung ${ago(at)}; älter als 20 Minuten.`;
  }
}

function validSnapshot(data) {
  const validTime = (value) => typeof value === "string" && Number.isFinite(new Date(value).getTime());
  const checks = {
    current: (c) => validTime(c.measured_at) && Number.isFinite(c.temp_2m),
    history: (h) => Array.isArray(h.samples) && h.samples.every((s) => validTime(s.t)),
    forecast: (f) => Array.isArray(f.days) && f.days.every((d) => validTime(d.date)),
    rain: (r) => validTime(r.today?.date) && validTime(r.yesterday?.date),
  };
  return data && validTime(data.generated_at) && Object.entries(checks).every(([key, check]) => {
    const section = data[key];
    if (!section || !["ok", "stale", "error"].includes(section.status)) return false;
    if (section.status === "error") return section.data === null;
    return section.data && check(section.data);
  });
}

async function load() {
  if (loading || document.hidden) return;
  loading = true;
  let timer;
  try {
    if (!DATA_URL) throw new Error("Live-Datenadresse fehlt in config.js");
    const endpoint = new URL(DATA_URL);
    if (endpoint.pathname !== "/weather.json" || endpoint.search || endpoint.hash ||
        endpoint.username || endpoint.password ||
        (endpoint.protocol !== "https:" && !(endpoint.protocol === "http:" && ["localhost", "127.0.0.1"].includes(endpoint.hostname)))) {
      throw new Error("Ungültige Live-Datenadresse");
    }
    const controller = new AbortController();
    timer = setTimeout(() => controller.abort(), 15000);
    const res = await fetch(endpoint.href, { cache: "no-store", signal: controller.signal });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    if (!validSnapshot(data)) {
      throw new Error("Ungültige Wetterdaten");
    }
    lastLoadError = null;
    if (!lastData || data.generated_at !== lastData.generated_at) {
      lastData = data;
      render(data);
    } else {
      lastData = data;
      updateStatus();
    }
  } catch (e) {
    lastLoadError = e.message;
    updateStatus();
  } finally {
    clearTimeout(timer);
    loading = false;
  }
}

load();
setInterval(load, RELOAD_MS);
setInterval(refreshAges, 60 * 1000);
document.addEventListener("visibilitychange", () => { if (!document.hidden) load(); });
