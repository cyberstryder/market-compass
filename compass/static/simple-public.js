/* Market Compass public results page — plain-English accordion layout.
   Reads /api/simple (scoreboards, week history, futures week, tracking)
   and /api/simple/calendar; detail levels load /api/simple/detail. */
(function(){
'use strict';

var TYPES = [
  { id:'all',       label:'All trackers' },
  { id:'smoothers', label:'Weeklies',   api:'smoothers' },
  { id:'futures',   label:'Futures',     api:'futures' },
  { id:'zeroDte',   label:'0DTE',        api:'0dte' },
  { id:'swings',    label:'Swings',      api:'swings' },
  { id:'flowPulse', label:'Flow Pulse',  api:'flow_pulse' }
];
var TYPE_LABEL = { smoothers:'Weeklies', futures:'Futures', zeroDte:'0DTE', swings:'Swings', flowPulse:'Flow Pulse' };
var DOLLAR = ['smoothers','futures','flowPulse','zeroDte','swings']; /* ids that carry P&L */

var activeFilter = 'all';
var selectedDay = null;
var calYear = null, calMonth = null; /* 1-12 */
var calDays = {};   /* 'YYYY-MM-DD' -> day record */
var SUMMARY = null;

function esc(s){ return String(s == null ? '' : s).replace(/[&<>"']/g, function(c){ return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]; }); }
function money(n){
  if(n === null || n === undefined || isNaN(n)) return '—';
  var v = Math.round(n);
  if(v === 0) return '$0';
  return (v < 0 ? '-$' : '+$') + Math.abs(v).toLocaleString('en-US');
}
function signCls(n){ return (n === null || n === undefined || isNaN(n)) ? '' : (n > 0 ? 'pos' : (n < 0 ? 'neg' : '')); }
function pct(x){ return (x === null || x === undefined) ? '—' : (Math.round(x*10)/10) + '%'; }
function num(x){ return (x === null || x === undefined) ? '—' : Number(x).toLocaleString('en-US'); }
function expR(v){
  if(v === null || v === undefined) return '';
  var s = (v >= 0 ? '+' : '') + Number(v).toFixed(2) + 'R';
  return ' · <b class="' + (v >= 0 ? 'pos' : 'neg') + '">' + s + ' expectancy</b>';
}

function todayKey(){
  var d = new Date();
  return d.getFullYear() + '-' + String(d.getMonth()+1).padStart(2,'0') + '-' + String(d.getDate()).padStart(2,'0');
}
function fmtDay(key){
  var d = new Date(key + 'T12:00:00');
  return d.toLocaleDateString('en-US', { weekday:'short', month:'short', day:'numeric' });
}
function fmtDayLong(key){
  var d = new Date(key + 'T12:00:00');
  return d.toLocaleDateString('en-US', { weekday:'long', month:'long', day:'numeric', year:'numeric' });
}

/* ---------------- today strip (from /api/simple glance) ---------------- */
function renderToday(){
  var g = SUMMARY && SUMMARY.glance;
  var strip = document.getElementById('todayStrip');
  if(!g){ strip.style.display = 'none'; return; }
  document.getElementById('t0l').textContent = 'Today · ' + fmtDay(g.today.date);
  var v0 = document.getElementById('t0v');
  v0.textContent = money(g.today.pnl); v0.className = signCls(g.today.pnl);
  var ps = g.today.setups || 0;
  document.getElementById('t0s').textContent = ps + (ps === 1 ? ' setup logged' : ' setups logged') + ' today';

  var v1 = document.getElementById('t1v');
  v1.textContent = money(g.week.pnl); v1.className = signCls(g.week.pnl);
  document.getElementById('t1s').textContent = g.week.days + (g.week.days === 1 ? ' trading day' : ' trading days') + ' so far';

  var months = ['January','February','March','April','May','June','July','August','September','October','November','December'];
  var mIdx = Number(g.today.date.slice(5,7)) - 1;
  document.getElementById('t2l').textContent = months[mIdx] + ' so far';
  var v2 = document.getElementById('t2v');
  v2.textContent = money(g.month.pnl); v2.className = signCls(g.month.pnl);
  document.getElementById('t2s').textContent = g.month.days + (g.month.days === 1 ? ' trading day' : ' trading days');

  var wr = g.win_rate || {};
  var v3 = document.getElementById('t3v');
  if(wr.pct === null || wr.pct === undefined){
    v3.textContent = 'No closed trades yet'; v3.className = '';
    document.getElementById('t3s').textContent = '';
  } else {
    v3.textContent = pct(wr.pct); v3.className = '';
    document.getElementById('t3s').textContent = num(wr.wins) + ' wins · ' + num(wr.tracked - wr.wins) + ' losses';
  }
}

/* ---------------- accordion books ---------------- */
var DOT_SVG = {
  smoothers:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 17c4-8 8 2 12-4 2-3 4-4 6-4"/><circle cx="19" cy="9" r="1.6" fill="currentColor"/></svg>',
  futures:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 19V5M4 15l5-6 4 3 7-8"/><path d="M15 4h5v5"/></svg>',
  zeroDte:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>',
  swings:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 20h18M6 16l4-8 4 5 4-9"/></svg>',
  flowPulse:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M13 2L4 14h6l-1 8 9-12h-6l1-8z" stroke-linejoin="round"/></svg>'
};
var DOT_CLASS = { smoothers:'d-smooth', futures:'d-futures', zeroDte:'d-0dte', swings:'d-swings', flowPulse:'d-flow' };

var BOOK_EXPLAIN = {
  smoothers:{ aka:'The patient one',
    lead:'<b>Buys options with a few days to breathe and rides a steady move.</b> Not a same-day gamble — it looks for stocks already moving smoothly in one direction.',
    rows:[['Watches','A shortlist of liquid stocks & ETFs'],['Fires when','Trend + momentum line up for a multi-day hold'],['Then','Real-time alert — 30-min entry window']] },
  futures:{ aka:'The prop-firm practice',
    lead:'<b>Trades tiny futures contracts (MNQ, MES, gold, crude) using intraday price patterns.</b> Everything is forced flat by 3:45pm CT — nothing held overnight.',
    rows:[['Watches','Micros only — never full-size contracts'],['Fires when','A method\u2019s intraday setup triggers — the engine\u2019s survivor and ICT detector methods below, plus the opening-range Futures Sweep books'],['Then','Tracked and scored, with alerts — no orders sent, measurement only']] },
  zeroDte:{ aka:'The same-day sprint',
    lead:'<b>Options that expire today.</b> Cheap, fast, and unforgiving — drawn from the whole 162-name list, not a fixed watchlist. In and out the same session or it\u2019s worthless.',
    rows:[['Watches','The whole 162-name list, all day'],['Fires when','A scanner setup passes the funnel\u2019s gates'],['Then','The funnel publishes a tracked trade — entries and exits both posted']] },
  swings:{ aka:'The multi-day hold',
    lead:'<b>Multi-day option holds, holds over one week.</b> Two forward scorers: C2 weekly momentum baskets and Connors RSI(2) short-dated calls, each measured on real option premium.',
    rows:[['Watches','The 162-name list (C2 weekly) and uptrend dips (Connors)'],['Fires when','C2 rebalances each week; Connors fires on an RSI(2) dip in an uptrend'],['Then','Scored on premium; a Connors-wide tracking book is scored weekly alongside']] },
  flowPulse:{ aka:'Following the big money',
    lead:'<b>Spots when someone drops $1M+ on one directional options bet in 30 minutes.</b> If the bet is lopsided enough (score ≥90, 2× the other side), it flags it and tracks the outcome for 2 weeks.',
    rows:[['Watches','Unusual options flow, all tickers'],['Fires when','≥$1M premium, one direction, ≤45 days out'],['Then','A two-week track opens — win or lose, it\u2019s logged']] }
};

function acc(level, id, dotCls, svg, name, aka, totalHtml, subHtml, bodyHtml, extraAttrs){
  return '<div class="acc ' + level + '"' + (id ? ' id="' + id + '"' : '') + (extraAttrs || '') + '>'
    + '<button type="button" class="acc-head" aria-expanded="false">'
    + (dotCls ? '<span class="dot ' + dotCls + '">' + svg + '</span>' : '')
    + '<span class="acc-titles"><span class="nm">' + name + '</span>'
    + (aka ? '<span class="aka">' + aka + '</span>' : '') + '</span>'
    + '<span class="acc-total">' + totalHtml + (subHtml ? '<span>' + subHtml + '</span>' : '') + '</span>'
    + '<span class="chev" aria-hidden="true">›</span></button>'
    + '<div class="acc-body">' + bodyHtml + '</div></div>';
}
function accPlain(level, name, aka, totalHtml, subHtml, bodyHtml, extraAttrs){
  return acc(level, null, null, '', name, aka, totalHtml, subHtml, bodyHtml, extraAttrs);
}
function explainerHtml(id){
  var ex = BOOK_EXPLAIN[id];
  var rows = ex.rows.map(function(r){ return '<div><dt>' + esc(r[0]) + '</dt><dd>' + r[1] + '</dd></div>'; }).join('');
  return '<p class="acc-lead">' + ex.lead + '</p><dl class="rows">' + rows + '</dl>';
}
function sumLine(items){
  return '<div class="drill-sum">' + items.map(function(s){ return '<span>' + s + '</span>'; }).join('') + '</div>';
}
function tableHtml(head, rowsHtml){
  return '<div class="board static"><table><thead><tr>' + head + '</tr></thead><tbody>' + rowsHtml + '</tbody></table></div>';
}
/* ----- Weeklies ----- */
var STATUS_LABEL = { WIN:'Target hit', LOSS:'Missed', UNRESOLVED:'Unresolved', OPEN:'Still open' };
function weekAcc(w){
  var total = '<b class="' + signCls(w.net) + '">' + money(w.net) + '</b>';
  var board = (w.picks || 0) + (w.undelivered || 0);
  var sub = 'tracked P&L · ' + num(w.scored) + ' of ' + num(board) + ' board picks scored · '
    + num(w.hits) + ' target hits';
  var items = ['<b>' + num(w.picks) + '</b> alerts delivered of <b>' + num(board) + '</b> board picks',
    '<b>' + num(w.hits) + '</b> target hits · <b>' + num(w.losses) + '</b> misses'
      + (w.scored ? ' · ' + pct(w.win_rate) : ''),
    '<b>' + money(w.net) + '</b> tracked P&L over <b>' + num(w.measured) + '</b> measured picks'];
  if(w.open) items.push('<b>' + num(w.open) + '</b> still open');
  if(w.excluded) items.push('<b>' + num(w.excluded) + '</b> resolved without a usable quote pair (excluded)');
  if(w.undelivered) items.push('<b>' + num(w.undelivered) + '</b> never alerted (excluded from stats)');
  var body = sumLine(items);
  if(w.tiers && w.tiers.length){
    var trows = w.tiers.map(function(t){
      return '<tr><td data-l="Tier"><b>' + esc(t.tier) + '</b></td>'
        + '<td class="num" data-l="Picks">' + num(t.n) + '</td>'
        + '<td class="num" data-l="Hits">' + num(t.wins) + '–' + num(t.losses) + '</td>'
        + '<td class="num" data-l="Net"><b class="' + signCls(t.net) + '">' + money(t.net) + '</b></td></tr>';
    }).join('');
    body += '<h4 class="sub-h">By tier</h4>' + tableHtml('<th>Tier</th><th class="num">Picks</th><th class="num">Hits–misses</th><th class="num">Net</th>', trows);
  }
  if(w.current){
    if(w.groups && w.groups.length){
      var gtxt = w.groups.map(function(g){
        return '<span><b>' + num(g.n) + '</b> ' + esc(STATUS_LABEL[g.status] || g.status)
          + ' · <b class="' + signCls(g.net) + '">' + money(g.net) + '</b></span>';
      }).join('');
      body += '<h4 class="sub-h">How the week ended</h4><div class="drill-sum">' + gtxt + '</div>';
    }
    if(w.picks_detail && w.picks_detail.length){
      var prows = w.picks_detail.map(function(p){
        var st = STATUS_LABEL[p.status] || p.status || '';
        if(p.undelivered) st += ' · alert not delivered';
        return '<tr><td data-l="Ticker"><b>' + esc(p.ticker) + '</b></td>'
          + '<td data-l="Dir">' + esc(p.direction || '') + '</td>'
          + '<td data-l="Tier">' + esc(p.tier || '') + '</td>'
          + '<td data-l="Status">' + esc(st) + '</td>'
          + '<td class="num" data-l="Net">' + (p.pnl === null || p.pnl === undefined ? '—'
              : '<b class="' + signCls(p.pnl) + '">' + money(p.pnl) + '</b>') + '</td></tr>';
      }).join('');
      body += '<h4 class="sub-h">Every pick</h4>' + tableHtml('<th>Ticker</th><th>Dir</th><th>Tier</th><th>Status</th><th class="num">Net</th>', prows);
    }
  }
  return accPlain('lvl2', esc(w.label) + (w.current ? ' · this week' : ''), null, total, sub, body);
}
function weekliesBody(block){
  var st = block.stats;
  var items = ['<b>' + num(st.tracked) + '</b> picks resolved all time',
    '<b>' + num(st.wins) + '</b> target hits · ' + pct(st.win_rate),
    '<b>' + money(st.pnl) + '</b> tracked P&L (measured subset)'];
  if(st.excluded) items.push('<b>' + num(st.excluded) + '</b> excluded — no usable quote pair');
  if(st.undelivered) items.push('<b>' + num(st.undelivered) + '</b> excluded — alert never delivered (' + money(st.undelivered_pnl) + ')');
  var html = explainerHtml('smoothers') + sumLine(items);
  var weeks = block.weeks || [];
  if(weeks.length){
    html += weeks.map(weekAcc).join('');
  } else {
    html += '<p class="muted-note">No board weeks on record yet.</p>';
  }
  return html;
}

/* ----- Futures ----- */
function futuresBody(){
  var T = SUMMARY.tracking || {};
  var fw = T.futures_week, fs = T.futures_sweep;
  var html = explainerHtml('futures');
  var legacy = SUMMARY.types.futures && SUMMARY.types.futures.stats;
  if(legacy && legacy.tracked){
    html += '<p class="track-note">The older sent-trades record (when sends ran, Oct–Nov 2026): <b>' + num(legacy.tracked) + '</b> trades · <b class="' + signCls(legacy.pnl) + '">' + money(legacy.pnl) + '</b> all time. Sends are off for good — everything below is tracking.</p>';
  }
  if(fs){
    html += '<h4 class="sub-h">Futures Sweep books — cumulative</h4>';
    if(!fs.available){
      html += '<p class="track-note">Tracking armed — no forward trades yet. The opening-range sweep &amp; reclaim on 8 micro roots, tracked as-written (one trade a day) and unlimited (re-entries allowed), plus an MGC extended-window book.</p>';
    } else {
      var pooled = fs.pooled || {};
      var cfgRows = [['as_written','As-written (alerts on)'], ['unlimited','Unlimited (silent)'], ['mgc_extended','MGC extended window']].map(function(pair){
        var s = pooled[pair[0]] || {};
        return '<tr><td data-l="Book"><b>' + pair[1] + '</b></td>'
          + '<td class="num" data-l="Trades">' + num(s.n) + '</td>'
          + '<td class="num" data-l="Net"><b class="' + signCls(s.net) + '">' + money(s.net) + '</b></td>'
          + '<td class="num" data-l="PF">' + pfFmt(s.pf) + '</td></tr>';
      }).join('');
      var fc = fs.counts || {};
      html += '<p class="track-line">Accruing since <b>' + esc(fs.first_session || '—') + '</b> · <b>' + num(fc.created) + '</b> episodes · <b>' + num(fc.closed) + '</b> closed.</p>'
        + tableHtml('<th>Book</th><th class="num">Trades</th><th class="num">Net</th><th class="num">PF</th>', cfgRows)
        + '<p class="track-note">The full per-root table is under “What we\u2019re tracking” below.</p>';
    }
  }
  html += '<h4 class="sub-h">This week, session by session</h4>';
  if(fw && fw.sessions && fw.sessions.length){
    var sess = fw.sessions.slice().reverse().map(function(s){
      var groups = s.groups.map(function(g){
        var trows = g.trades.map(function(t){
          return '<tr><td data-l="Contract"><b>' + esc(t.symbol) + '</b></td>'
            + '<td data-l="Method">' + esc(t.strategy) + '</td>'
            + '<td class="num" data-l="Net"><b class="' + signCls(t.net) + '">' + money(t.net) + '</b></td></tr>';
        }).join('');
        return accPlain('lvl3', esc(g.name), null,
          '<b class="' + signCls(g.net) + '">' + money(g.net) + '</b>',
          num(g.closes) + (g.closes === 1 ? ' close' : ' closes'),
          tableHtml('<th>Contract</th><th>Method</th><th class="num">Net</th>', trows));
      }).join('');
      return accPlain('lvl2', esc(fmtDay(s.date)), null,
        '<b class="' + signCls(s.net) + '">' + money(s.net) + '</b>',
        num(s.closes) + (s.closes === 1 ? ' close' : ' closes'), groups);
    }).join('');
    html += sess;
  } else {
    html += '<p class="muted-note">No futures closes logged yet this week.</p>';
  }
  return html;
}

/* ----- generic books (0DTE / Swings / Flow Pulse) ----- */
var GENERIC_SUB = {
  zeroDte:'The whole 162-name list through the setup funnel: published tracked trades first, then the legacy scanner scorecard. Tracked at 1 contract at the ask — exits at the premium stop/target or the session flatten.',
  swings:'The current program: C2 weekly momentum and Connors RSI(2) short-dated calls, forward-scored on premium — plus the retired idea generator\u2019s preserved history.',
  flowPulse:'Split by which way the big money bet. Open a direction to see the actual pulses — each opens a two-week track when a contract can be suggested.'
};
function drillHeadline(it){
  var st = it.stats || {};
  var n = st.tracked || 0, w = st.wins || 0;
  if(n > 0){
    return { total:'<b class="' + signCls(st.pnl) + '">' + money(st.pnl) + '</b>',
      sub: num(n) + ' trades · ' + pct(st.win_rate) + ' wins'
        + (st.data_gaps ? ' · ' + num(st.data_gaps) + ' excluded (no data)' : '')
        + (st.undelivered ? ' · ' + num(st.undelivered) + ' excluded (not alerted)' : '') };
  }
  if((st.pulses || 0) > 0){
    return { total:'<b>' + num(st.pulses) + '</b>', sub:'pulses · no tracks closed yet' };
  }
  return { total:'<b>No trades yet</b>', sub:'watching' };
}
function genericBody(id){
  var api = TYPES.filter(function(x){ return x.id === id; })[0].api;
  var block = SUMMARY.types[api];
  var st = block.stats, n = st.tracked || 0, w = st.wins || 0;
  var items = ['<b>' + num(n) + '</b> trades',
    '<b>' + num(w) + '</b> wins · ' + pct(st.win_rate),
    '<b>' + money(st.pnl) + '</b> net'];
  if(st.open) items.push('<b>' + num(st.open) + '</b> still open');
  if(st.data_gaps) items.push('<b>' + num(st.data_gaps) + '</b> excluded — no data recorded (' + money(st.data_gap_pnl) + ')');
  if(st.undelivered) items.push('<b>' + num(st.undelivered) + '</b> excluded — alert not delivered (' + money(st.undelivered_pnl) + ')');
  if(id === 'zeroDte'){
    var pb = st.publications || {};
    items.push('<b>' + num(pb.published) + '</b> published · <b>' + num(pb.closed) + '</b> closed · <b>' + num(pb.open) + '</b> open (funnel, 30d)');
    items.push('<b>' + num(st.plans) + '</b> plans · <b>' + num(st.alerts) + '</b> alerts');
  }
  if(id === 'flowPulse') items.push('<b>' + num(st.pulses) + '</b> pulses');
  var html = explainerHtml(id) + '<p class="track-note">' + esc(GENERIC_SUB[id]) + '</p>' + sumLine(items);
  var drill = (block.drill || []).slice().sort(function(a,b){ return (b.stats.pnl||0) - (a.stats.pnl||0); });
  if(!drill.length){
    html += '<p class="muted-note">Nothing logged yet.</p>';
    return html;
  }
  html += drill.map(function(it){
    var h = drillHeadline(it);
    var canDeep = ((it.stats.tracked || 0) + (it.stats.pulses || 0) > 0);
    var attrs = canDeep ? ' data-detail="1" data-type="' + esc(api) + '" data-name="' + esc(it.name) + '"' : '';
    var body = '<p>' + esc(it.watches || '') + '</p>'
      + (canDeep ? '<div class="detail-host"><p class="muted-note">Loading…</p></div>' : '');
    return accPlain('lvl2', esc(it.name), null, h.total, h.sub, body, attrs);
  }).join('');
  return html;
}

async function loadDetailInto(accEl){
  var host = accEl.querySelector('.detail-host');
  if(!host) return;
  var api = accEl.getAttribute('data-type'), name = accEl.getAttribute('data-name');
  try{
    var res = await fetch('/api/simple/detail?type=' + encodeURIComponent(api) + '&name=' + encodeURIComponent(name));
    if(!res.ok) throw new Error('HTTP ' + res.status);
    var d = await res.json();
    var items = d.items || [];
    if(!items.length){ host.innerHTML = '<p class="muted-note">Nothing logged here yet.</p>'; return; }
    host.innerHTML = items.map(function(it){
      var rows = (it.rows || []).map(function(r){
        return '<div><dt>' + esc(r[0]) + '</dt><dd>' + esc(r[1]) + '</dd></div>';
      }).join('');
      return '<div class="ditem"><div class="ditem-main"><b>' + esc(it.title) + '</b>'
        + (it.sub ? '<span>' + esc(it.sub) + '</span>' : '') + '</div>'
        + (rows ? '<dl class="rows">' + rows + '</dl>' : '')
        + '<span class="ditem-res ' + (it.result_cls || '') + '">' + esc(it.result || '') + '</span></div>';
    }).join('');
  }catch(err){
    host.innerHTML = '<p class="muted-note">Couldn\u2019t load the detail — close and reopen to retry.</p>';
    accEl.removeAttribute('data-loaded');
  }
}

/* ----- book assembly ----- */
function bookHeadline(id){
  var T = SUMMARY.types;
  if(id === 'smoothers'){
    var weeks = T.smoothers.weeks || [];
    if(weeks.length){
      return { total:'<b class="' + signCls(weeks[0].net) + '">' + money(weeks[0].net) + '</b>',
        sub: esc(weeks[0].label) + ' · tracked P&L' };
    }
    var sm = T.smoothers.stats;
    return { total:'<b class="' + signCls(sm.pnl) + '">' + money(sm.pnl) + '</b>', sub:'all time' };
  }
  if(id === 'futures'){
    var fw = (SUMMARY.tracking || {}).futures_week;
    if(fw){
      return { total:'<b class="' + signCls(fw.net) + '">' + money(fw.net) + '</b>',
        sub:'this week · ' + num(fw.closes) + ' closes' };
    }
    var fu = T.futures.stats;
    return { total:'<b class="' + signCls(fu.pnl) + '">' + money(fu.pnl) + '</b>', sub:'all time' };
  }
  if(id === 'zeroDte'){
    var zd = T['0dte'].stats;
    if(zd.tracked > 0) return { total:'<b class="' + signCls(zd.pnl) + '">' + money(zd.pnl) + '</b>', sub:'all time' };
    return { total:'<b>' + num(zd.plans) + '</b>', sub:'plans · ' + num(zd.alerts) + ' alerts' };
  }
  if(id === 'swings'){
    var sw = T.swings.stats;
    if((sw.tracked || 0) > 0) return { total:'<b class="' + signCls(sw.pnl) + '">' + money(sw.pnl) + '</b>', sub:'all time' };
    return { total:'<b>No trades yet</b>', sub:'watching' };
  }
  var fl = T.flow_pulse.stats;
  if(fl.tracked > 0) return { total:'<b class="' + signCls(fl.pnl) + '">' + money(fl.pnl) + '</b>', sub:'all time' };
  return { total:'<b>No tracks closed yet</b>', sub:num(fl.pulses) + ' pulses' };
}

function renderBooks(){
  var order = ['smoothers','futures','zeroDte','swings','flowPulse'];
  var bodies = {
    smoothers: weekliesBody(SUMMARY.types.smoothers),
    futures: futuresBody(),
    zeroDte: genericBody('zeroDte'),
    swings: genericBody('swings'),
    flowPulse: genericBody('flowPulse')
  };
  var html = order.map(function(id){
    var h = bookHeadline(id);
    var ex = BOOK_EXPLAIN[id];
    return acc('lvl1', 'book-' + id, DOT_CLASS[id], DOT_SVG[id],
      esc(TYPE_LABEL[id] === 'Futures' ? 'Futures (Micros)' : TYPE_LABEL[id]),
      esc(ex.aka), h.total, h.sub, bodies[id]);
  }).join('');
  var host = document.getElementById('books');
  host.innerHTML = html;
  host.addEventListener('click', function(e){
    var head = e.target.closest('.acc-head');
    if(!head || !host.contains(head)) return;
    var accEl = head.parentElement;
    var open = accEl.classList.toggle('open');
    head.setAttribute('aria-expanded', open ? 'true' : 'false');
    if(open && accEl.hasAttribute('data-detail') && !accEl.hasAttribute('data-loaded')){
      accEl.setAttribute('data-loaded', '1');
      loadDetailInto(accEl);
    }
  });
}

function openBook(id){
  var el = document.getElementById('book-' + id);
  if(!el) return;
  if(!el.classList.contains('open')){
    el.classList.add('open');
    el.querySelector('.acc-head').setAttribute('aria-expanded', 'true');
  }
  var reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  el.scrollIntoView({ behavior: reduce ? 'auto' : 'smooth', block:'start' });
}

/* ---------------- scoreboard ---------------- */
var BOARD = [
  { id:'smoothers', api:'smoothers',  status:'Tracking',      pill:'live' },
  { id:'futures',   api:'futures',    status:'Tracking',      pill:'test' },
  { id:'zeroDte',   api:'0dte',       status:'Tracking',      pill:'test' },
  { id:'flowPulse', api:'flow_pulse', status:'Tracking',      pill:'test' }
];

function renderBoard(){
  var html = '';
  BOARD.forEach(function(r){
    var st = SUMMARY.types[r.api].stats;
    var n = st.tracked || 0, w = st.wins || 0;
    var rateNum = n ? w/n : 0;
    var rate = n ? Math.round(100*w/n) + '%' : '—';
    var result = '<b class="' + signCls(st.pnl) + '">' + money(st.pnl) + '</b>';
    var barPct = Math.round(rateNum*100);
    html += '<tr data-drill="' + r.id + '" title="Open ' + TYPE_LABEL[r.id] + ' above">'
      + '<td><span class="tname"><i class="t-' + r.id + '"></i>' + TYPE_LABEL[r.id] + '</span></td>'
      + '<td class="num" data-l="Trades">' + num(n) + '</td>'
      + '<td class="num" data-l="Win rate">' + rate + '</td>'
      + '<td data-l="Record"><div class="bar"><i class="b-' + r.id + '" data-w="' + barPct + '"></i></div>'
      + '<span class="rec-note">' + num(w) + 'W · ' + num(n-w) + 'L</span></td>'
      + '<td class="num" data-l="Result">' + result + '</td>'
      + '<td data-l="Status"><span class="pill ' + r.pill + '">' + r.status + '</span></td>'
      + '</tr>';
  });
  var body = document.getElementById('boardBody');
  body.innerHTML = html;
  /* bar widths via CSSOM (CSP: no inline styles) */
  body.querySelectorAll('.bar i').forEach(function(el){ el.style.width = el.getAttribute('data-w') + '%'; });
  body.querySelectorAll('tr[data-drill]').forEach(function(r){
    r.addEventListener('click', function(){ openBook(r.getAttribute('data-drill')); });
  });
}

/* ---------------- what we're tracking ---------------- */
var FAMILY_LABEL = { session_sweep_reclaim:'Session sweep reclaim', trend_pullback:'Trend pullback',
  volume_breakout:'Volume breakout', level_breakdown:'Level breakdown',
  exposure_level_break:'Exposure level break', flow_price_breakout:'Flow price breakout' };
function famLabel(f){ return FAMILY_LABEL[f] || f; }
function pfFmt(x){ return (x === null || x === undefined) ? '—' : Number(x).toFixed(2); }
function rateFmt(x){ return (x === null || x === undefined) ? '—' : (Math.round(x*10)/10) + '%'; }
function dollars(n){
  if(n === null || n === undefined || isNaN(n)) return '—';
  var v = Math.round(n);
  return (v < 0 ? '-$' : '$') + Math.abs(v).toLocaleString('en-US');
}
function whenFmt(ts){
  if(!ts) return '—';
  return new Date(ts*1000).toLocaleString('en-US', { month:'short', day:'numeric', hour:'numeric', minute:'2-digit' });
}
function strikeFmt(x){
  if(x === null || x === undefined) return '';
  var v = Number(x);
  return isNaN(v) ? String(x) : (Math.round(v*100)/100).toLocaleString('en-US');
}

function renderTracking(){
  var host = document.getElementById('trackingBody');
  if(!host) return;
  var T = SUMMARY && SUMMARY.tracking;
  if(!T){ host.innerHTML = '<p class="track-note">Tracking view unavailable right now — refresh to retry.</p>'; return; }
  var html = '';

  /* ---- futures sweep forward shadow (replaced the survivors-era
         live-combo book 2026-11-16) ---- */
  var fs = T.futures_sweep;
  html += '<div class="track-block"><h3 class="track-h3">Futures Sweep tracking — opening-range sweep &amp; reclaim, forward-scored</h3>';
  if(fs){
    var fsRoots = (fs.roots || []).map(function(x){ return x.root; }).join(' · ');
    if(!fs.available){
      html += '<p class="track-note">Tracking armed — first eligible session <b>Tue Nov 17, 2026</b>; no forward trades yet. The opening-range sweep &amp; reclaim on 8 micro roots (' + esc(fsRoots) + '), tracked two ways: <b>as-written</b> (one trade a day — the alerting book, posts to #futures) and <b>unlimited</b> (re-entries allowed, scored silently), plus a third book on MGC only — the <b>extended window</b> (entries until 15:45 ET instead of 11:30 ET). Measurement only — no orders are sent.</p>';
    } else {
      var fc = fs.counts || {};
      html += '<p class="track-line">Accruing since <b>' + esc(fs.first_session || '—') + '</b>'
        + (fs.weeks != null ? ' · week <b>' + num(fs.weeks) + '</b> of 12+' : '')
        + ' · <b>' + num(fc.created) + '</b> episodes · <b>' + num(fc.open) + '</b> open · <b>' + num(fc.closed) + '</b> closed.</p>';
      html += '<div class="board static"><table><thead><tr>'
        + '<th>Root</th><th>Book</th><th class="num">Trades</th>'
        + '<th class="num">Net</th><th class="num">PF</th><th class="num">Stress net</th>'
        + '</tr></thead><tbody>';
      (fs.roots || []).forEach(function(x){
        var pairs = [['as_written','As-written'], ['unlimited','Unlimited']];
        /* the extended-window book trades MGC only — its row rides
           on the MGC root (every other root's bucket stays zero) */
        if(x.root === 'MGC') pairs.push(['mgc_extended','Extended window']);
        pairs.forEach(function(pair){
          var s = x[pair[0]] || {};
          html += '<tr>'
            + '<td data-l="Root"><b>' + esc(x.root) + '</b></td>'
            + '<td data-l="Book">' + pair[1] + '</td>'
            + '<td class="num" data-l="Trades">' + num(s.n) + '</td>'
            + '<td class="num" data-l="Net"><b class="' + signCls(s.net) + '">' + money(s.net) + '</b></td>'
            + '<td class="num" data-l="PF">' + pfFmt(s.pf) + '</td>'
            + '<td class="num" data-l="Stress net"><b class="' + signCls(s.stress_net) + '">' + money(s.stress_net) + '</b></td>'
            + '</tr>';
        });
      });
      html += '</tbody></table></div>';
      var ext = fs.mgc_extended;
      if(ext){
        var es = ext.stats || {}, ev = ext.verdict || {};
        var eMinT = ev.min_trades || 50, eMinW = ev.min_weeks || 12;
        html += '<p class="track-line">MGC extended window — the same sweep &amp; reclaim on <b>MGC only</b>, entries allowed until the <b>15:45 ET</b> cutoff instead of 11:30 ET: '
          + (ext.first_session ? 'accruing since <b>' + esc(ext.first_session) + '</b>' : 'armed — no forward trades yet')
          + ' · <b>' + num(es.n) + '</b> trades · <b class="' + signCls(es.net) + '">' + money(es.net) + '</b>'
          + ' · PF ' + pfFmt(es.pf)
          + ' · stress net <b class="' + signCls(es.stress_net) + '">' + money(es.stress_net) + '</b>'
          + ' · verdict progress: <b>' + num(es.n) + '</b> of ' + num(eMinT) + ' trades'
          + (ext.weeks != null ? ' · <b>' + num(ext.weeks) + '</b> of ' + num(eMinW) + ' weeks' : '')
          + ' (verdict at ≥' + num(eMinW) + ' weeks AND ≥' + num(eMinT) + ' trades — net &gt; 0, PF &gt; 1.0, stress net &gt; 0).</p>';
      }
    }
    html += '<p class="track-note">Verdict per root, per book: at <b>≥12 weeks AND ≥50 forward trades</b> — net &gt; 0, PF &gt; 1.0, stress net &gt; 0. A pass is a works verdict only; nothing here sends orders.</p>';
  } else {
    html += '<p class="track-note">Futures Sweep tracking unavailable right now.</p>';
  }
  html += '</div>';

  /* ---- MYM turn-of-month tracking ---- */
  var mt = T.mym_tom;
  html += '<div class="track-block"><h3 class="track-h3">MYM Turn-of-Month tracking — long MYM across the month turn, forward-scored</h3>';
  if(mt){
    var mv = mt.verdict || {};
    var mMinT = mv.min_trades || 50, mMinW = mv.min_weeks || 12,
        mFirst = mv.first_read_trades || 12;
    var mc = mt.counts || {};
    html += '<p class="track-line">Long <b>1 MYM</b> from the session open to the 15:00 CT exit on the <b>last trading day of the month and the first three of the next</b> — about 4 trades a month. Measurement only — no orders are sent.</p>';
    var mStarted = !!mt.first_session || (mt.n || 0) > 0 || (mc.open || 0) > 0;
    if(!mStarted){
      html += '<p class="track-note">Tracking armed — no forward trades yet; the first eligible window is the <b>Nov → Dec 2026 turn</b>. Verdict at <b>≥' + num(mMinT) + ' forward trades AND ≥' + num(mMinW) + ' weeks</b> (net &gt; 0, PF &gt; 1.0, stress net &gt; 0); first read at ' + num(mFirst) + ' trades.</p>';
    } else {
      html += '<p class="track-line">Accruing since <b>' + esc(mt.first_session || '—') + '</b>'
        + (mt.weeks != null ? ' · week <b>' + num(mt.weeks) + '</b> of ' + num(mMinW) + '+' : '')
        + ' · <b>' + num(mc.created) + '</b> episodes · <b>' + num(mc.open) + '</b> open · <b>' + num(mc.closed) + '</b> closed.</p>'
        + '<p class="track-line"><b>' + num(mt.n) + '</b> scored trades · <b class="' + signCls(mt.net) + '">' + money(mt.net) + '</b> · PF ' + pfFmt(mt.pf)
        + ' · stress net <b class="' + signCls(mt.stress_net) + '">' + money(mt.stress_net) + '</b>.</p>';
      html += '<p class="track-note">'
        + ((mt.n || 0) === 0 ? 'No trades yet — the book only trades the month turn (first window: the <b>Nov → Dec 2026 turn</b>). ' : '')
        + 'Verdict at <b>≥' + num(mMinT) + ' forward trades AND ≥' + num(mMinW) + ' weeks</b> — net &gt; 0, PF &gt; 1.0, stress net &gt; 0. Progress: <b>' + num(mt.n) + '</b> of ' + num(mMinT) + ' trades'
        + (mt.weeks != null ? ' · <b>' + num(mt.weeks) + '</b> of ' + num(mMinW) + ' weeks' : '')
        + ((mt.n || 0) < mFirst ? ' · first read at ' + num(mFirst) + ' trades' : '')
        + '. A pass is a works verdict only.</p>';
    }
  } else {
    html += '<p class="track-note">MYM Turn-of-Month tracking unavailable right now.</p>';
  }
  html += '</div>';

  /* ---- stock sweeps forward shadow ---- */
  var ss = T.stock_sweeps;
  html += '<div class="track-block"><h3 class="track-h3">Stock Sweeps tracking — opening-range sweeps on the 23 names that passed</h3>';
  if(ss){
    if(!ss.available){
      html += '<p class="track-note">Tracking armed — first eligible session <b>Tue Nov 17, 2026</b>; no forward trades yet. The same sweep &amp; reclaim on <b>' + num(ss.book_n) + ' stocks</b> (' + esc((ss.book || []).join(' · ')) + '), alerts to #0dte, scored on the underlying with the nearest-expiry premium leg measured alongside. Measurement only.</p>';
    } else {
      var sc2 = ss.counts || {}, su = ss.underlying || {}, sp = ss.premium || {};
      html += '<p class="track-line">Accruing since <b>' + esc(ss.first_session || '—') + '</b>'
        + ' · <b>' + num(sc2.created) + '</b> episodes · <b>' + num(sc2.open) + '</b> open · <b>' + num(sc2.closed) + '</b> closed'
        + (sc2.data_gap ? ' · ' + num(sc2.data_gap) + ' data gaps (excluded)' : '') + '.</p>'
        + '<p class="track-line">Underlying: <b>' + num(su.n) + '</b> scored · <b class="' + signCls(su.net) + '">' + money(su.net) + '</b> · PF ' + pfFmt(su.pf)
        + ' · Premium leg: <b>' + num(sp.n) + '</b> scored · <b class="' + signCls(sp.net) + '">' + money(sp.net) + '</b> · PF ' + pfFmt(sp.pf) + '.</p>';
      var per = ss.per_symbol || [];
      if(per.length){
        html += '<div class="board static"><table><thead><tr>'
          + '<th>Name</th><th class="num">Trades</th><th class="num">Net (underlying)</th>'
          + '</tr></thead><tbody>';
        per.forEach(function(x){
          html += '<tr>'
            + '<td data-l="Name"><b>' + esc(x.symbol) + '</b></td>'
            + '<td class="num" data-l="Trades">' + num(x.n) + '</td>'
            + '<td class="num" data-l="Net"><b class="' + signCls(x.net) + '">' + money(x.net) + '</b></td>'
            + '</tr>';
        });
        html += '</tbody></table></div>';
      }
    }
    html += '<p class="track-note">Verdict after <b>two consecutive 4-week windows</b>: pooled underlying net &gt; 0 AND PF &gt; 1.0 AND pooled premium net &gt; 0 in both. First read after 4 weeks; a pass is a works verdict only.</p>';
  } else {
    html += '<p class="track-note">Stock Sweeps tracking unavailable right now.</p>';
  }
  html += '</div>';

  /* ---- 0DTE scanner: seats + shadow ---- */
  var sc = T.scanner;
  html += '<div class="track-block"><h3 class="track-h3">0DTE scanner — who is in the published book, who is tracked-only</h3>';
  if(sc){
    var seatBits = [];
    Object.keys(sc.paper_seats || {}).forEach(function(fam){
      seatBits.push('<b>' + esc(famLabel(fam)) + ' — ' + esc((sc.paper_seats[fam] || []).join(' · ')) + '</b>');
    });
    html += '<p class="track-line">' + (sc.available ? 'In the book: ' : 'Book decided Oct 25 (split deploying): ')
      + (seatBits.length ? seatBits.join('; ') : 'none') + '. '
      + 'Every other scanner cell is tracked-only — alerts and evidence recorded, outcomes scored on fresh quotes, nothing booked.</p>';
    var seated = sc.seated || [];
    var anySeated = seated.some(function(x){ return (x.trades || 0) > 0 || (x.open || 0) > 0; });
    if(anySeated){
      html += '<div class="board static"><table><thead><tr>'
        + '<th>Booked cell</th><th class="num">Trades</th><th class="num">Win rate</th>'
        + '<th class="num">PF</th><th class="num">Net</th><th class="num">Open</th>'
        + '</tr></thead><tbody>';
      seated.forEach(function(x){
        html += '<tr>'
          + '<td data-l="Booked cell"><b>' + esc(x.family_label) + ' × ' + esc(x.underlying) + '</b></td>'
          + '<td class="num" data-l="Trades">' + num(x.trades) + '</td>'
          + '<td class="num" data-l="Win rate">' + rateFmt(x.win_rate) + '</td>'
          + '<td class="num" data-l="PF">' + pfFmt(x.pf) + '</td>'
          + '<td class="num" data-l="Net"><b class="' + signCls(x.net) + '">' + money(x.net) + '</b></td>'
          + '<td class="num" data-l="Open">' + num(x.open) + '</td>'
          + '</tr>';
      });
      html += '</tbody></table></div>';
    } else {
      html += '<p class="track-note">No booked trades yet — the book starts with the next session\'s qualifying alerts.</p>';
    }
    var sh = sc.shadow;
    if(sh){
      var tot = sh.totals || {};
      if((tot.alerts || 0) > 0){
        html += '<p class="track-line">Tracked-only scorecard: <b>' + num(tot.alerts) + '</b> alerts tracked across <b>'
          + num(sh.cells_tracking) + '</b> cells · <b>' + num(tot.scored) + '</b> scored · <b>' + num(tot.open)
          + '</b> still open' + (tot.data_gaps ? ' · ' + num(tot.data_gaps) + ' data gaps (excluded)' : '') + '.</p>';
        if(sh.cells && sh.cells.length){
          var bar = sh.bar || { min_scored:20, min_pf:1.2 };
          html += '<div class="board static"><table><thead><tr>'
            + '<th>Tracked-only cell</th><th class="num">Alerts</th><th class="num">Scored</th>'
            + '<th class="num">PF</th><th>Book bar — ' + num(bar.min_scored) + ' scored · PF ≥ ' + pfFmt(bar.min_pf) + '</th>'
            + '</tr></thead><tbody>';
          sh.cells.forEach(function(x){
            var grad;
            if(x.ready) grad = '<span class="pill live">Cleared the bar — flagged for Josh</span>';
            else {
              grad = num(x.scored) + '/' + num(bar.min_scored) + ' scored';
              if((x.scored_needed || 0) === 0 && !x.pf_met) grad += ' · PF below the bar';
              else if((x.scored_needed || 0) === 0) grad += ' · family not in the book';
            }
            html += '<tr>'
              + '<td data-l="Tracked-only cell"><b>' + esc(x.family_label) + ' × ' + esc(x.underlying) + '</b></td>'
              + '<td class="num" data-l="Alerts">' + num(x.alerts) + '</td>'
              + '<td class="num" data-l="Scored">' + num(x.scored) + '</td>'
              + '<td class="num" data-l="PF">' + pfFmt(x.pf) + '</td>'
              + '<td data-l="Book bar">' + grad + '</td>'
              + '</tr>';
          });
          html += '</tbody></table></div>';
        }
        if(sh.ready && sh.ready.length){
          html += '<p class="track-note">Cleared the book bar: <b>' + esc(sh.ready.join(', ')) + '</b> — flagged for Josh; joining the book is never automatic.</p>';
        }
      } else {
        html += '<p class="track-note">No tracked-only alerts yet — tracked-only scoring starts with the next session: every alert outside the book is recorded here and scored on fresh quotes instead of booked.</p>';
      }
    } else if(sc.available){
      html += '<p class="track-note">Tracked-only scorecard has not reported yet — it starts with the next session\'s alerts.</p>';
    }
  } else {
    html += '<p class="track-note">Scanner split unavailable right now.</p>';
  }
  html += '</div>';

  /* ---- iceberg watch ---- */
  var ib = T.iceberg;
  html += '<div class="track-block"><h3 class="track-h3">Iceberg watch — hidden institutional options flow</h3>';
  if(ib){
    if(ib.diag_present){
      html += '<p class="track-line">Detector ' + (ib.enabled === false ? 'off' : 'on')
        + ' · <b>' + num(ib.prints_seen) + '</b> prints seen · tracking <b>' + num(ib.contracts_tracked)
        + '</b> contracts · <b>' + num(ib.alerts_fired) + '</b> alerts fired'
        + ((ib.errors || 0) > 0 ? ' · <b class="neg">' + num(ib.errors) + ' errors</b>' : ' · 0 errors') + '.</p>';
    } else {
      html += '<p class="track-line">The detector reports in from the Collector while markets stream — no report yet today.</p>';
    }
    var latest = ib.latest || [];
    if(latest.length){
      html += '<div class="board static"><table><thead><tr>'
        + '<th>When</th><th>Contract</th><th class="num">Est. size</th>'
        + '<th class="num">Est. premium</th><th class="num">Score</th><th class="num">At close</th>'
        + '</tr></thead><tbody>';
      latest.forEach(function(a){
        var contract = esc(a.underlying) + ' ' + strikeFmt(a.strike) + ' ' + (a.type === 'call' ? 'Call' : 'Put')
          + ' <span class="rec-note">exp ' + esc(a.expiry || '') + '</span>';
        var close = (a.close_ret_pct === null || a.close_ret_pct === undefined) ? 'pending'
          : '<b class="' + signCls(a.close_ret_pct) + '">' + (a.close_ret_pct >= 0 ? '+' : '') + Number(a.close_ret_pct).toFixed(1) + '%</b>';
        html += '<tr>'
          + '<td data-l="When">' + whenFmt(a.alert_ts) + '</td>'
          + '<td data-l="Contract"><b>' + contract + '</b></td>'
          + '<td class="num" data-l="Est. size">~' + num(a.est_contracts) + '</td>'
          + '<td class="num" data-l="Est. premium">' + dollars(a.est_premium) + '</td>'
          + '<td class="num" data-l="Score">' + (a.score === null || a.score === undefined ? '—' : Number(a.score).toFixed(2)) + '</td>'
          + '<td class="num" data-l="At close">' + close + '</td>'
          + '</tr>';
      });
      html += '</tbody></table></div>';
    } else {
      html += '<p class="track-note">No iceberg alerts yet — the detector watches the live options stream for a sliced institutional order (≥500 contracts and ≥$25k of premium, mostly at the ask, inside 30 minutes). When accumulation fires, the alert and its scored outcome land here.</p>';
    }
    var promo = ib.promotion || {};
    var closeH = ib.close || {};
    if((ib.alerts_window || 0) > 0){
      html += '<p class="track-note">Scored at the close: <b>' + num(closeH.scored) + '</b> alerts'
        + (closeH.mean_contract_ret_pct !== null && closeH.mean_contract_ret_pct !== undefined
            ? ' · average contract move <b class="' + signCls(closeH.mean_contract_ret_pct) + '">'
              + (closeH.mean_contract_ret_pct >= 0 ? '+' : '') + Number(closeH.mean_contract_ret_pct).toFixed(1) + '%</b>' : '')
        + '. Promotion bar: ≥40 scored with two straight positive 4-week windows — currently <b>'
        + num(promo.scored_total) + ' scored</b>, ' + (promo.meets_bar ? '<b class="pos">bar met</b>' : 'not met yet') + '.</p>';
    }
  } else {
    html += '<p class="track-note">Iceberg watch unavailable right now.</p>';
  }
  html += '</div>';

  host.innerHTML = html;
}

/* ---------------- calendar ---------------- */
function apiKey(id){ return TYPES.filter(function(x){ return x.id === id; })[0].api; }

function dayTotal(d, filter){
  if(!d) return 0;
  if(filter === 'all') return DOLLAR.reduce(function(t,id){ var k=apiKey(id); return t + (d[k] ? d[k].pnl||0 : 0); }, 0);
  var k = apiKey(filter);
  return d[k] ? d[k].pnl||0 : 0;
}
function dayCount(d, filter){
  if(!d) return 0;
  var k = apiKey(filter);
  return d[k] ? d[k].count||0 : 0;
}
function hasActivity(d, id){
  if(!d) return false;
  var k = apiKey(id);
  if(!d[k]) return false;
  return (d[k].pnl && d[k].pnl !== 0) || (d[k].count && d[k].count > 0);
}

function renderFilters(){
  var html = '';
  TYPES.forEach(function(t){
    var dot = t.id === 'all' ? '' : '<i class="f-' + t.id + '"></i>';
    html += '<button type="button" class="fbtn" data-f="' + t.id + '" aria-pressed="' + (t.id === activeFilter) + '">' + dot + t.label + '</button>';
  });
  document.getElementById('filters').innerHTML = html;
}

function monthName(){ return ['January','February','March','April','May','June','July','August','September','October','November','December'][calMonth-1]; }

function renderCalendar(){
  var grid = document.getElementById('calGrid');
  var html = '';
  var first = new Date(calYear, calMonth-1, 1);
  var lead = (first.getDay()+6)%7; /* Mon-first */
  var daysInMonth = new Date(calYear, calMonth, 0).getDate();
  var prevDays = new Date(calYear, calMonth-1, 0).getDate();
  for(var l=lead; l>0; l--){
    var pk = pad(calYear, calMonth-1 < 1 ? 12 : calMonth-1) + '-' + String(prevDays-l+1).padStart(2,'0');
    if(calMonth === 1) pk = (calYear-1) + '-' + pk.slice(5);
    html += dayCell(pk, prevDays-l+1, true);
  }
  for(var d=1; d<=daysInMonth; d++){
    var key = calYear + '-' + String(calMonth).padStart(2,'0') + '-' + String(d).padStart(2,'0');
    html += dayCell(key, d, false);
  }
  var trail = (7 - ((lead + daysInMonth) % 7)) % 7;
  for(var t2=1; t2<=trail; t2++){
    html += '<div class="day weekend" aria-hidden="true"><span class="d">' + t2 + '</span></div>';
  }
  grid.innerHTML = html;

  /* summary */
  var label = activeFilter === 'all' ? 'All trackers' : TYPE_LABEL[activeFilter];
  var win = monthName() + ' ' + calYear;
  var total = 0, best = null, worst = null, days = 0;
  monthDays().forEach(function(k){
    var v = dayTotal(calDays[k], activeFilter);
    total += v; days++;
    if(best === null || v > best.v) best = { k:k, v:v };
    if(worst === null || v < worst.v) worst = { k:k, v:v };
  });
  var sumHtml = '<span>' + win + ' · ' + label + ': <b class="' + signCls(total) + '">' + money(total) + '</b></span>'
    + '<span>Best day <b>' + (best ? money(best.v) : '—') + '</b></span>'
    + '<span>Roughest day <b>' + (worst ? money(worst.v) : '—') + '</b></span>'
    + '<span>' + days + ' trading days with data</span>';
  document.getElementById('calSummary').innerHTML = sumHtml;
  renderDetail();
}
function pad(y,m){ return y + '-' + String(m).padStart(2,'0'); }

function dayCell(key, dnum, isLead){
  var d = calDays[key];
  var date = new Date(key + 'T12:00:00');
  var dow = date.getDay();
  var isWeekend = (dow === 0 || dow === 6);
  var isFuture = key > todayKey();
  var isToday = key === todayKey();
  var cls = 'day' + (isWeekend ? ' weekend' : '') + (isFuture ? ' future' : '') + (isToday ? ' today' : '') + (key === selectedDay ? ' selected' : '');
  if(isFuture || !d){
    return '<button type="button" class="' + cls + '" data-day="' + key + '"' + (isFuture ? ' disabled' : '') + '>'
      + '<span class="d">' + dnum + (isToday ? ' · today' : '') + '</span>'
      + '<span class="sub">' + (isWeekend ? 'Market closed' : (isFuture ? '—' : 'No trades logged')) + '</span></button>';
  }
  var mid = '<span class="total ' + signCls(dayTotal(d, activeFilter)) + '">' + money(dayTotal(d, activeFilter)) + '</span>';
  var sub = (activeFilter === 'all') ? 'all trackers'
    : TYPE_LABEL[activeFilter] + ' only';
  var dots = '';
  TYPES.forEach(function(t){
    if(t.id === 'all') return;
    if((activeFilter === 'all' || activeFilter === t.id) && hasActivity(d, t.id)){
      dots += '<i class="dt-' + t.id + '" title="' + t.label + '"></i>';
    }
  });
  return '<button type="button" class="' + cls + '" data-day="' + key + '">'
    + '<span class="d">' + dnum + (isToday ? ' · today' : '') + (isLead ? ' · ' + date.toLocaleDateString('en-US',{month:'short'}) : '') + '</span>'
    + mid + '<span class="sub">' + sub + '</span>'
    + '<span class="dots">' + dots + '</span></button>';
}

function renderDetail(){
  var el = document.getElementById('dayDetail');
  var d = calDays[selectedDay];
  if(!d){
    el.innerHTML = '<h3>' + esc(fmtDayLong(selectedDay)) + '</h3><p>No trades logged for this day.</p>';
    return;
  }
  var total = dayTotal(d, 'all');
  var html = '<h3>' + esc(fmtDayLong(selectedDay)) + ' — <span class="' + signCls(total) + '">' + money(total) + '</span> total</h3>'
    + '<p>Every tracker below is scored in dollars.</p>'
    + '<div class="detail-grid">';
  DOLLAR.forEach(function(id){
    var k = apiKey(id), rec = d[k] || { pnl:0, count:0 };
    var v = rec.pnl || 0;
    html += '<div class="mini"><label><i class="m-' + id + '"></i>' + TYPE_LABEL[id] + '</label>'
      + '<strong class="' + signCls(v) + '">' + money(v) + '</strong>'
      + '<span>' + (v > 0 ? 'Made money' : (v < 0 ? 'Lost money' : 'No trades / flat')) + '</span></div>';
  });
  html += '</div>';
  el.innerHTML = html;
}


/* ---------------- boot ---------------- */
function monthStr(){ return calYear + '-' + String(calMonth).padStart(2,'0'); }
function monthDays(){
  var prefix = monthStr() + '-';
  return Object.keys(calDays).filter(function(k){ return k.indexOf(prefix) === 0; });
}

async function loadMonth(){
  var res = await fetch('/api/simple/calendar?month=' + monthStr());
  if(!res.ok) throw new Error('calendar HTTP ' + res.status);
  var j = await res.json();
  calDays = j.days || {};
  /* merge the previous month too, so leading grid days and week-to-date have real data */
  try{
    var py = calMonth === 1 ? calYear - 1 : calYear;
    var pm = calMonth === 1 ? 12 : calMonth - 1;
    var pres = await fetch('/api/simple/calendar?month=' + py + '-' + String(pm).padStart(2,'0'));
    if(pres.ok){
      var pj = await pres.json();
      Object.keys(pj.days || {}).forEach(function(k){ if(!calDays[k]) calDays[k] = pj.days[k]; });
    }
  }catch(e){ /* previous month is a nice-to-have */ }
  var t = todayKey();
  if(monthStr() === t.slice(0,7)){
    selectedDay = calDays[t] ? t : Object.keys(calDays).sort().pop() || t;
  } else {
    selectedDay = Object.keys(calDays).sort().pop() || null;
  }
  renderCalendar();
}

async function init(){
  try{
    var res = await fetch('/api/simple');
    if(!res.ok) throw new Error('HTTP ' + res.status);
    SUMMARY = await res.json();
    var now = new Date();
    calYear = now.getFullYear(); calMonth = now.getMonth()+1;
    selectedDay = null;
    renderToday();
    renderBooks();
    renderBoard();
    renderTracking();
    renderFilters();
    await loadMonth();

    document.getElementById('filters').addEventListener('click', function(e){
      var b = e.target.closest('.fbtn'); if(!b) return;
      activeFilter = b.getAttribute('data-f');
      var btns = this.querySelectorAll('.fbtn');
      for(var i=0;i<btns.length;i++) btns[i].setAttribute('aria-pressed', btns[i] === b ? 'true' : 'false');
      renderCalendar();
    });
    document.getElementById('calGrid').addEventListener('click', function(e){
      var b = e.target.closest('.day[data-day]'); if(!b || b.disabled) return;
      selectedDay = b.getAttribute('data-day');
      renderCalendar();
    });
    document.getElementById('calPrev').addEventListener('click', function(){
      calMonth--; if(calMonth < 1){ calMonth = 12; calYear--; }
      loadMonth();
    });
    document.getElementById('calNext').addEventListener('click', function(){
      var t = todayKey().slice(0,7);
      if(monthStr() >= t) return; /* don't go past the current month */
      calMonth++; if(calMonth > 12){ calMonth = 1; calYear++; }
      loadMonth();
    });
  }catch(err){
    document.getElementById('books').innerHTML = '<p class="muted-note">Couldn\u2019t load results — refresh to retry.</p>';
    var strip = document.getElementById('todayStrip');
    if(strip) strip.style.display = 'none';
  }
}

if(document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
else init();

})();
