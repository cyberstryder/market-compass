'use strict';
/* Compass Chart: live Compass bars with the levels the system trades
 * on — GEX call/put walls, concentration, and the gamma flip — drawn
 * as price lines. Data: /api/bars, /api/gamma-levels, /api/gamma-flip.
 *
 * Alert charts (2026-12-10): /chart?symbol=<sym>&alert=<event id>
 * opens the drawing ONE alert's detector published, read from the
 * stored record via /api/alert-detail — never recomputed. The drawing
 * layer is a registry of per-family packs (futures/ICT, sweeps, 0DTE,
 * weeklies): each pack owns its bar window, focus span, line styling
 * and panel. The family comes from the alert record, not the URL.
 * Chart library: TradingView Lightweight Charts (vendored, Apache-2.0).
 * Times are rendered in America/Chicago wall-clock by shifting each
 * timestamp by the CT UTC offset (Lightweight Charts axes are UTC). */

var SYMBOLS = [
  { key: 'SPY', label: 'SPY', lvl: 'SPY' },
  { key: 'QQQ', label: 'QQQ', lvl: 'QQQ' },
  { key: 'IWM', label: 'IWM', lvl: 'IWM' },
  { key: 'NVDA', label: 'NVDA', lvl: 'NVDA' },
  { key: 'AAPL', label: 'AAPL', lvl: 'AAPL' },
  { key: 'TSLA', label: 'TSLA', lvl: 'TSLA' },
  { key: 'META', label: 'META', lvl: 'META' },
  { key: 'MSFT', label: 'MSFT', lvl: 'MSFT' },
  { key: 'MU', label: 'MU', lvl: 'MU' },
  { key: 'MNQ.c.0', label: 'MNQ', lvl: 'NQ' },
  { key: 'MES.c.0', label: 'MES', lvl: 'ES' },
  { key: 'MGC.v.0', label: 'MGC', lvl: null },
  { key: 'MCL.v.0', label: 'MCL', lvl: null },
  { key: 'MYM.c.0', label: 'MYM', lvl: null },
  { key: 'M2K.c.0', label: 'M2K', lvl: null },
  { key: 'M6A.c.0', label: 'M6A', lvl: null },
  { key: 'M6E.c.0', label: 'M6E', lvl: null }
];

var TZ = 'America/Chicago';
var dtf = new Intl.DateTimeFormat('en-US', {
  timeZone: TZ, hourCycle: 'h23', year: 'numeric', month: '2-digit',
  day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit'
});

function tzOffsetSeconds(epochSec) {
  var parts = {};
  var pieces = dtf.formatToParts(new Date(epochSec * 1000));
  for (var i = 0; i < pieces.length; i++) parts[pieces[i].type] = pieces[i].value;
  var wall = Date.UTC(+parts.year, +parts.month - 1, +parts.day,
    +parts.hour % 24, +parts.minute, +parts.second) / 1000;
  return wall - epochSec;
}

function ctClock(epochSec) {
  return new Intl.DateTimeFormat('en-US', {
    timeZone: TZ, hour: '2-digit', minute: '2-digit', hour12: false
  }).format(new Date(epochSec * 1000));
}

function ctStamp(epochSec) {
  return new Intl.DateTimeFormat('en-US', {
    timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', hour12: false
  }).format(new Date(epochSec * 1000)) + ' CT';
}

function num(v) {
  var n = typeof v === 'number' ? v : parseFloat(v);
  return isFinite(n) && n > 0 ? n : null;
}

function fmtPx(v) {
  var n = num(v);
  return n === null ? '' : (Math.round(n * 100) / 100).toFixed(2);
}

function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, function (ch) {
    return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch];
  });
}

/* /api/bars rows: [{ts, payload:{o,h,l,c,v}}], newest first. */
function normalizeBars(rows) {
  var byTime = {};
  (rows || []).forEach(function (r) {
    var p = (r && r.payload) || {};
    var ts = num(r && r.ts);
    var o = num(p.o), h = num(p.h), l = num(p.l), c = num(p.c);
    if (!ts || !o || !h || !l || !c) return;
    var t = ts + tzOffsetSeconds(ts);
    byTime[t] = { time: t, open: o, high: h, low: l, close: c, rawTs: ts };
  });
  return Object.keys(byTime).map(function (k) { return byTime[k]; })
    .sort(function (a, b) { return a.time - b.time; });
}

function fetchJSON(url) {
  return fetch(url, { cache: 'no-store' }).then(function (res) {
    if (!res.ok) throw new Error(url + ' -> ' + res.status);
    return res.json();
  });
}

var container = document.getElementById('chart');
var statusEl = document.getElementById('status');
var legendEl = document.getElementById('legend');
var symbolsEl = document.getElementById('symbols');
var panelEl = document.getElementById('alertPanel');

var chart = LightweightCharts.createChart(container, {
  layout: { background: { color: '#0f141a' }, textColor: '#c9d4e0' },
  grid: {
    vertLines: { color: '#1c2833' },
    horzLines: { color: '#1c2833' }
  },
  timeScale: { timeVisible: true, secondsVisible: false, borderColor: '#2d3f4e' },
  rightPriceScale: { borderColor: '#2d3f4e' },
  crosshair: { mode: LightweightCharts.CrosshairMode.Normal }
});
var series = chart.addCandlestickSeries({
  upColor: '#2ebd85', downColor: '#e5534b',
  wickUpColor: '#2ebd85', wickDownColor: '#e5534b', borderVisible: false
});

var current = SYMBOLS[0];
var priceLines = [];
var lastBarTime = 0;
var barCount = 0;
var firstBarTime = 0;
var lastBarShifted = 0;
var barLimitWanted = 600;

/* ---------------- alert drawing state ---------------- */

var alertLines = [];
var alertBands = [];
var alertMarkers = [];
var detectorMarkers = [];
var markerRows = [];
var currentAlertId = null;
var currentDrawing = null;
var pendingFocus = null;

/* Per-family drawing packs: bar pull size + focus span around the
 * alert anchor. The drawing itself (lines/bands/points/panel) is
 * normalized server-side from the stored record; the pack decides
 * how the page frames it. */
var PACKS = {
  futures: { title: 'Futures / ICT', barLimit: 600, before: 3 * 3600, after: 3 * 3600 },
  sweeps: { title: 'Sweeps', barLimit: 600, before: 5 * 3600, after: 5 * 3600 },
  odte: { title: '0DTE / intraday', barLimit: 600, before: 5 * 3600, after: 5 * 3600 },
  weeklies: { title: 'Weeklies', barLimit: 1000, before: 4 * 86400, after: 2 * 86400 },
  generic: { title: 'Alert', barLimit: 600, before: 3 * 3600, after: 3 * 3600 }
};

var ROLE_STYLE = {
  entry: { color: '#f0b90b', style: 'solid' },
  stop: { color: '#e5534b', style: 'solid' },
  target: { color: '#2ebd85', style: 'solid' },
  exit: { color: '#b083f0', style: 'dashed' },
  level: { color: '#7cc7ff', style: 'dotted' },
  vwap: { color: '#d29922', style: 'dashed' },
  strike: { color: '#8b98a5', style: 'dotted' },
  breakeven: { color: '#e6c229', style: 'dashed' }
};

function lineStyle(name) {
  return name === 'dashed' ? LightweightCharts.LineStyle.Dashed
    : name === 'dotted' ? LightweightCharts.LineStyle.Dotted
    : LightweightCharts.LineStyle.Solid;
}

/* Shaded band between two prices (zone / opening range), drawn with
 * a Lightweight Charts series primitive. Spans from the band's own
 * start time (shifted) to the right edge when a start is known. */
function BandRenderer(source) { this._source = source; }
BandRenderer.prototype.draw = function (target) {
  var src = this._source;
  target.useBitmapCoordinateSpace(function (scope) {
    if (!src._chart || !src._series) return;
    var yTop = src._series.priceToCoordinate(src._hi);
    var yBottom = src._series.priceToCoordinate(src._lo);
    if (yTop === null || yBottom === null) return;
    var x1 = 0, x2 = scope.mediaSize.width;
    if (src._from !== null && src._from !== undefined) {
      var c1 = src._chart.timeScale().timeToCoordinate(src._from);
      if (c1 === null) return;
      x1 = c1;
    }
    var ctx = scope.context;
    ctx.fillStyle = src._color;
    ctx.fillRect(x1 * scope.horizontalPixelRatio, yTop * scope.verticalPixelRatio,
      (x2 - x1) * scope.horizontalPixelRatio,
      (yBottom - yTop) * scope.verticalPixelRatio);
  });
};
function BandPaneView(source) {
  this._source = source;
  this._renderer = new BandRenderer(source);
}
BandPaneView.prototype.update = function () {};
BandPaneView.prototype.renderer = function () { return this._renderer; };
BandPaneView.prototype.zOrder = function () { return 'bottom'; };

function BandPrimitive(hi, lo, color, fromShifted) {
  this._hi = hi; this._lo = lo; this._color = color; this._from = fromShifted;
  this._chart = null; this._series = null; this.requestUpdate = null;
  this._view = new BandPaneView(this);
}
BandPrimitive.prototype.attached = function (param) {
  this._chart = param.chart; this._series = param.series;
  this.requestUpdate = param.requestUpdate;
};
BandPrimitive.prototype.detached = function () {
  this._chart = null; this._series = null;
};
BandPrimitive.prototype.paneViews = function () { return [this._view]; };
BandPrimitive.prototype.updateAllViews = function () { this._view.update(); };

function clearPriceLines() {
  priceLines.forEach(function (pl) { series.removePriceLine(pl); });
  priceLines = [];
}

function clearAlertDrawing() {
  alertLines.forEach(function (pl) { series.removePriceLine(pl); });
  alertLines = [];
  alertBands.forEach(function (b) { series.detachPrimitive(b); });
  alertBands = [];
  alertMarkers = [];
  currentDrawing = null;
  pendingFocus = null;
  renderMarkers();
}

function addLine(price, color, style, title) {
  if (!price) return null;
  var pl = series.createPriceLine({
    price: price, color: color, lineWidth: 1, lineStyle: style,
    axisLabelVisible: true, title: title
  });
  priceLines.push(pl);
  return pl;
}

function addAlertLine(line) {
  var price = num(line.price);
  if (!price) return;
  var st = ROLE_STYLE[line.role] || ROLE_STYLE.level;
  var pl = series.createPriceLine({
    price: price, color: st.color, lineWidth: 1,
    lineStyle: lineStyle(st.style), axisLabelVisible: true,
    title: line.label || line.role
  });
  alertLines.push(pl);
}

function focusOnDrawing(d) {
  var pack = PACKS[d.family] || PACKS.generic;
  var anchor = num(d.anchor_ts);
  if (!anchor || !firstBarTime) { pendingFocus = d; return; }
  var from = anchor - pack.before + tzOffsetSeconds(anchor - pack.before);
  var to = anchor + pack.after + tzOffsetSeconds(anchor + pack.after);
  from = Math.max(from, firstBarTime);
  to = Math.min(to, lastBarShifted);
  if (to - from < 300) { chart.timeScale().fitContent(); return; }
  chart.timeScale().setVisibleRange({ from: from, to: to });
}

function renderPanel(d, resp) {
  if (!d) {
    panelEl.hidden = false;
    panelEl.innerHTML = '<div class="alert-panel-head"><b>Alert #' +
      esc(resp && resp.id) + '</b></div><div class="alert-panel-note">' +
      esc((resp && resp.reason) || 'This alert has no drawing.') + '</div>';
    return;
  }
  var pack = PACKS[d.family] || PACKS.generic;
  var dir = d.direction ? ' · ' + esc(d.direction.toUpperCase()) : '';
  var fields = (d.panel || []).map(function (f) {
    var v = typeof f.value === 'number' ? fmtPx(f.value) || String(f.value) : String(f.value);
    return '<span><b>' + esc(f.label) + '</b> ' + esc(v) + '</span>';
  }).join('');
  var gaps = (d.gaps || []).map(function (g) {
    return '<div class="alert-panel-note">' + esc(g) + '</div>';
  }).join('');
  panelEl.hidden = false;
  panelEl.innerHTML =
    '<div class="alert-panel-head"><b>' + esc(d.method) + '</b>' + dir +
    ' · ' + esc(pack.title) + ' · ' + esc(ctStamp(d.anchor_ts)) +
    '<span class="alert-panel-nav">' +
    '<button type="button" id="alertPrev">← Prev alert</button>' +
    '<button type="button" id="alertNext">Next alert →</button></span></div>' +
    (fields ? '<div class="alert-panel-fields">' + fields + '</div>' : '') + gaps;
  document.getElementById('alertPrev').addEventListener('click', function () { stepAlert(-1); });
  document.getElementById('alertNext').addEventListener('click', function () { stepAlert(1); });
}

function applyDrawing(d) {
  clearAlertDrawing();
  currentDrawing = d;
  var pack = PACKS[d.family] || PACKS.generic;
  barLimitWanted = pack.barLimit;
  (d.lines || []).forEach(addAlertLine);
  (d.bands || []).forEach(function (band) {
    var hi = num(band.hi), lo = num(band.lo);
    if (hi === null || lo === null) return;
    var from = band.from_ts ? band.from_ts + tzOffsetSeconds(band.from_ts) : null;
    var prim = new BandPrimitive(hi, lo, 'rgba(124,199,255,0.13)', from);
    series.attachPrimitive(prim);
    alertBands.push(prim);
    addAlertLine({ role: 'level', label: (band.label || 'Zone') + ' hi', price: hi });
    addAlertLine({ role: 'level', label: (band.label || 'Zone') + ' lo', price: lo });
  });
  var markers = [];
  var anchor = num(d.anchor_ts);
  if (anchor) {
    var isLong = d.direction === 'long';
    markers.push({
      time: anchor + tzOffsetSeconds(anchor),
      position: isLong ? 'belowBar' : 'aboveBar',
      shape: isLong ? 'arrowUp' : 'arrowDown',
      color: '#f0b90b', text: d.method
    });
  }
  (d.points || []).forEach(function (pt) {
    var ts = num(pt.ts), px = num(pt.price);
    if (!ts || !px) return;
    markers.push({
      time: ts + tzOffsetSeconds(ts), position: 'inBar', shape: 'circle',
      color: '#7cc7ff', text: pt.label + ' ' + fmtPx(px)
    });
  });
  alertMarkers = markers;
  renderMarkers();
  renderPanel(d, null);
  if (barCount) focusOnDrawing(d); else pendingFocus = d;
}

function loadAlertDetail(id) {
  fetchJSON('/api/alert-detail?id=' + encodeURIComponent(id))
    .then(function (resp) {
      currentAlertId = resp.id;
      var d = resp.drawing;
      if (!d) { clearAlertDrawing(); renderPanel(null, resp); return; }
      var entry = resolveCustomSymbol(d.symbol);
      if (entry && entry.key !== current.key) {
        pendingDrawing = d;
        selectSymbol(entry);
      } else {
        applyDrawing(d);
      }
      try {
        history.replaceState(null, '', '/chart?symbol=' +
          encodeURIComponent(d.symbol) + '&alert=' + encodeURIComponent(resp.id));
      } catch (e) { /* history is cosmetic here */ }
    })
    .catch(function (err) {
      panelEl.hidden = false;
      panelEl.innerHTML = '<div class="alert-panel-note">Alert detail failed to load (' +
        esc(err.message) + ')</div>';
    });
}

var pendingDrawing = null;

function stepAlert(delta) {
  var ids = markerRows.filter(function (m) { return m.id != null; })
    .sort(function (a, b) { return a.ts - b.ts; });
  if (!ids.length) return;
  var idx = -1;
  for (var i = 0; i < ids.length; i++) {
    if (ids[i].id === currentAlertId) { idx = i; break; }
  }
  var next;
  if (idx === -1) {
    next = delta > 0 ? ids[0] : ids[ids.length - 1];
  } else {
    next = ids[idx + delta];
  }
  if (next) loadAlertDetail(next.id);
}

/* ---------------- levels (gamma) ---------------- */

function loadLevels() {
  if (!current.lvl) {
    legendEl.textContent = 'Gamma levels are computed for equities, NQ and ES only — ' + current.label + ' shows bars alone for now.';
    return;
  }
  var lvl = encodeURIComponent(current.lvl);
  Promise.all([
    fetchJSON('/api/gamma-levels?symbol=' + lvl).catch(function () { return null; }),
    fetchJSON('/api/gamma-flip?symbol=' + lvl).catch(function () { return null; })
  ]).then(function (results) {
    clearPriceLines();
    var gl = results[0] || {};
    var gf = results[1] || {};
    var levels = (gl && gl.levels) || {};
    var parts = [];
    var cw = num(levels.call_wall), pw = num(levels.put_wall),
        conc = num(levels.concentration), flip = num(gf && gf.flip);
    var fmt = function (v) { return v == null ? '' : (Math.round(v * 100) / 100).toFixed(2); };
    if (cw) { addLine(cw, '#2ebd85', LightweightCharts.LineStyle.Solid, 'Call wall'); parts.push('<span><b style="color:#2ebd85">Call wall</b> ' + fmt(cw) + '</span>'); }
    if (pw) { addLine(pw, '#e5534b', LightweightCharts.LineStyle.Solid, 'Put wall'); parts.push('<span><b style="color:#e5534b">Put wall</b> ' + fmt(pw) + '</span>'); }
    if (conc) { addLine(conc, '#d29922', LightweightCharts.LineStyle.Dotted, 'GEX concentration'); parts.push('<span><b style="color:#d29922">Concentration</b> ' + fmt(conc) + '</span>'); }
    if (flip) { addLine(flip, '#b083f0', LightweightCharts.LineStyle.Dashed, 'Gamma flip'); parts.push('<span><b style="color:#b083f0">Gamma flip</b> ' + fmt(flip) + (gf.regime ? ' (' + gf.regime + ')' : '') + '</span>'); }
    legendEl.innerHTML = parts.length
      ? parts.join('')
      : 'Levels: waiting (no gamma data for ' + current.lvl + ' yet)';
  });
}

/* ---------------- bars + markers ---------------- */

function applyBars(bars, initial) {
  if (!bars.length) {
    if (initial) {
      statusEl.textContent = current.label + ': no bars stored yet';
      barCount = 0; lastBarTime = 0;
    }
    return;
  }
  if (initial || !lastBarTime) {
    series.setData(bars);
    chart.timeScale().fitContent();
  } else {
    bars.forEach(function (b) {
      if (b.time >= lastBarTime) series.update(b);
    });
  }
  var last = bars[bars.length - 1];
  lastBarTime = last.time;
  firstBarRawTs = bars[0].rawTs;
  firstBarTime = bars[0].time;
  lastBarShifted = last.time;
  barCount = bars.length;
  statusEl.textContent = current.label + ' · ' + barCount + ' bars · last ' +
    ctClock(last.rawTs) + ' CT · poll 10s';
  if (pendingFocus) {
    var d = pendingFocus;
    pendingFocus = null;
    focusOnDrawing(d);
  }
}

function loadBars(initial) {
  fetchJSON('/api/bars?symbol=' + encodeURIComponent(current.key) + '&limit=' + barLimitWanted)
    .then(function (rows) { applyBars(normalizeBars(rows), initial); })
    .catch(function (err) {
      statusEl.textContent = current.label + ': bars failed to load (' + err.message + ')';
    });
}

var firstBarRawTs = 0;

function renderMarkers() {
  var all = detectorMarkers.concat(alertMarkers);
  all.sort(function (a, b) { return a.time - b.time; });
  series.setMarkers(all);
}

/* Detector markers: engine signal events for the current symbol
 * (scalp fades for stocks, ICT detectors for futures), refreshed on
 * the same 10s poll as the bars — a marker lands within seconds of
 * the detector firing, the same record the alerts use. Rows carry
 * their event id so the panel can step between alerts. */
function loadMarkers() {
  fetchJSON('/api/chart-markers?symbol=' + encodeURIComponent(current.key) + '&limit=200')
    .then(function (rows) {
      markerRows = rows || [];
      var markers = [];
      markerRows.forEach(function (m) {
        var ts = num(m && m.ts);
        if (!ts || (firstBarRawTs && ts < firstBarRawTs)) return;
        var isLong = m.direction === 'long';
        var isShort = m.direction === 'short';
        if (!isLong && !isShort) return;
        var entry = num(m.entry);
        markers.push({
          time: ts + tzOffsetSeconds(ts),
          position: isLong ? 'belowBar' : 'aboveBar',
          shape: isLong ? 'arrowUp' : 'arrowDown',
          color: isLong ? '#2ebd85' : '#e5534b',
          text: m.label + (entry ? ' ' + (Math.round(entry * 100) / 100).toFixed(2) : '')
        });
      });
      markers.sort(function (a, b) { return a.time - b.time; });
      detectorMarkers = markers;
      renderMarkers();
    })
    .catch(function () { /* markers are additive; keep the chart as-is */ });
}

function selectSymbol(entry) {
  current = entry;
  lastBarTime = 0; barCount = 0; firstBarRawTs = 0;
  firstBarTime = 0; lastBarShifted = 0;
  barLimitWanted = 600;
  clearPriceLines();
  clearAlertDrawing();
  panelEl.hidden = true;
  currentAlertId = null;
  series.setData([]);
  detectorMarkers = [];
  renderMarkers();
  Array.prototype.forEach.call(symbolsEl.children, function (btn) {
    btn.classList.toggle('active', btn.dataset.key === entry.key);
  });
  statusEl.textContent = entry.label + ': loading…';
  if (pendingDrawing) {
    barLimitWanted = (PACKS[pendingDrawing.family] || PACKS.generic).barLimit;
  }
  loadBars(true);
  loadLevels();
  loadMarkers();
  if (pendingDrawing) {
    var d = pendingDrawing;
    pendingDrawing = null;
    applyDrawing(d);
  }
}

SYMBOLS.forEach(function (entry) {
  var btn = document.createElement('button');
  btn.textContent = entry.label;
  btn.dataset.key = entry.key;
  if (entry === current) btn.classList.add('active');
  btn.addEventListener('click', function () { selectSymbol(entry); });
  symbolsEl.appendChild(btn);
});

/* Free-form symbol entry: any ticker the collector stores bars for.
 * Equities load bars + gamma levels under their own ticker; futures
 * roots map to the continuous-contract aliases the bars are stored
 * under (NQ/ES get their gamma levels, the rest are bars-only). */
var FUTURES_ALIAS = {
  MNQ: 'MNQ.c.0', NQ: 'MNQ.c.0', MES: 'MES.c.0', ES: 'MES.c.0',
  MGC: 'MGC.v.0', GC: 'MGC.v.0', MCL: 'MCL.v.0', CL: 'MCL.v.0',
  MYM: 'MYM.c.0', YM: 'MYM.c.0', M2K: 'M2K.c.0', RTY: 'M2K.c.0',
  M6A: 'M6A.c.0', M6E: 'M6E.c.0'
};

function resolveCustomSymbol(raw) {
  var trimmed = String(raw || '').trim().replace(/^\$/, '');
  if (!trimmed) return null;
  var i;
  for (i = 0; i < SYMBOLS.length; i++) {
    if (SYMBOLS[i].key === trimmed) return SYMBOLS[i];
  }
  var sym = trimmed.toUpperCase();
  for (i = 0; i < SYMBOLS.length; i++) {
    if (SYMBOLS[i].label === sym) return SYMBOLS[i];
  }
  if (Object.prototype.hasOwnProperty.call(FUTURES_ALIAS, sym)) {
    var key = FUTURES_ALIAS[sym];
    var lvl = key === 'MNQ.c.0' ? 'NQ' : (key === 'MES.c.0' ? 'ES' : null);
    return { key: key, label: sym, lvl: lvl };
  }
  if (sym.indexOf('.') !== -1 || sym.indexOf('@') !== -1) {
    // Full stored keys are case-sensitive past the root (MES.c.0@123):
    // uppercase root, lowercase suffix.
    var dot = sym.indexOf('.');
    var fixed = dot === -1 ? sym : sym.slice(0, dot) + sym.slice(dot).toLowerCase();
    for (i = 0; i < SYMBOLS.length; i++) {
      if (SYMBOLS[i].key === fixed) return SYMBOLS[i];
    }
    return { key: fixed, label: fixed, lvl: null };
  }
  return { key: sym, label: sym, lvl: sym };
}

var customForm = document.getElementById('customForm');
var customInput = document.getElementById('customSymbol');
customForm.addEventListener('submit', function (ev) {
  ev.preventDefault();
  var entry = resolveCustomSymbol(customInput.value);
  if (!entry) return;
  customInput.value = '';
  customInput.blur();
  selectSymbol(entry);
});

function resize() {
  chart.applyOptions({ width: container.clientWidth, height: container.clientHeight });
}
window.addEventListener('resize', resize);
resize();

/* Boot: a deep link (?symbol=&alert=) selects the alert's symbol and
 * loads its drawing; a bare ?symbol= just opens that symbol. */
var bootParams = new URLSearchParams(location.search);
var bootSymbol = bootParams.get('symbol');
var bootAlert = bootParams.get('alert');
var bootEntry = bootSymbol ? resolveCustomSymbol(bootSymbol) : null;
selectSymbol(bootEntry || current);
if (bootAlert) loadAlertDetail(bootAlert);

setInterval(function () { loadBars(false); loadMarkers(); }, 10000);
setInterval(loadLevels, 60000);
