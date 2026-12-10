"""Alert charts: turn a stored alert/signal record into the drawing its
detector published at alert time.

Design rule (Josh, 2026-12-10): the chart renders what the detector
PUBLISHED, read from the stored record — never a recomputation with
hindsight data. Every line, band and point below is copied out of the
record's own payload (or, for sweep episodes, the episode record the
alert describes, whose `signal` block was frozen at creation). When a
record carries no drawable geometry, drawing_for returns None and the
chart says so plainly instead of inventing lines.

Families are drawing packs, one per alert type (Josh: "a weeklies
chart, a futures chart — a different chart for each type of alert",
one page): the family is derived from the record, never from the URL.
The deep link is uniform: /chart?symbol=<sym>&alert=<event id>.
"""
import os
from urllib.parse import quote

from .alert_format import FUTURE, ICT_SETUP_NAMES, SETUPS

DEFAULT_BASE = 'https://marketcompass.up.railway.app'

# ICT/YouTube detector signal event kinds (mirrors the /api/chart-markers
# kind map in app.py): these rows are the detectors' own signal records.
SIGNAL_KIND_LABELS = {
    'ict_aoi_fade_signal': 'AOI Fade',
    'ict_aoi_signal': 'AOI Zones',
    'ict_bos_fvg_signal': 'BOS+FVG',
    'ict_bos_gz_vwap_signal': 'BOS+GZ/VWAP',
    'ict_continuation_signal': 'Continuation',
    'ict_golden_zone_signal': 'Golden Zone',
    'ict_session_liquidity_signal': 'Session Liquidity',
    'ict_turtle_soup_signal': 'Turtle Soup',
    'ict_smt_signal': 'SMT Divergence',
    'morning_drive_signal': 'Morning Drive',
    'icc_signal': 'ICC',
    'rumers_box_signal': 'Rumers Box',
}

# Sweep lifecycle event kinds -> the episodes table the endpoint
# resolves the full episode record from.
SWEEP_KINDS = ('stock_sweeps', 'futures_sweep')

# Statuses whose Discord bodies are not trade alerts (briefs, prompts,
# delivery tests): never link them, whatever their payloads hold.
NO_LINK_STATUSES = frozenset(
    {'spy_morning_brief', 'spy_chart_prompt', 'notification_test'})


def public_base_url(cfg=None):
    """Public origin of the dashboard for outbound links.

    PUBLIC_BASE_URL wins, then Railway's injected RAILWAY_PUBLIC_DOMAIN,
    then the known production domain — links must never silently vanish
    because an env var moved. Config.public_base_url resolves the same
    chain at startup; this helper covers callers without a Config
    (the sweep formatters)."""
    value = getattr(cfg, 'public_base_url', None) if cfg is not None else None
    if not value:
        value = os.environ.get('PUBLIC_BASE_URL', '').strip()
    if not value:
        domain = os.environ.get('RAILWAY_PUBLIC_DOMAIN', '').strip()
        value = 'https://' + domain if domain else DEFAULT_BASE
    return value.rstrip('/')


def chart_url(cfg, symbol, alert_id):
    return '%s/chart?symbol=%s&alert=%d' % (
        public_base_url(cfg), quote(str(symbol), safe=''), int(alert_id))


def _num(value):
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    return n if n == n and n not in (float('inf'), float('-inf')) else None


def _line(lines, role, label, value):
    price = _num(value)
    if price is not None:
        lines.append({'role': role, 'label': label, 'price': price})


def _panel(panel, label, value):
    if value is not None and value != '':
        panel.append({'label': label, 'value': value})


def _fmt(value):
    n = _num(value)
    return None if n is None else round(n, 4)


def _method_for_alert(p, source):
    """Human method name for an 'alert' row, from its own fields."""
    detector = p.get('detector')
    if detector:
        return ICT_SETUP_NAMES.get(detector, str(detector).replace('_', ' ').title())
    rule = p.get('rule') or str(p.get('strategy', '')).rsplit(':', 1)[-1]
    if rule:
        return SETUPS.get(rule) or ICT_SETUP_NAMES.get(
            rule, str(rule).replace('_', ' '))
    return {'scanner': 'Scanner setup', 'setup_study': 'Setup study',
            'mu_scalp': 'MU Scalp', 'trend_day': 'Trend-Day Watcher',
            'engine': 'Compass engine'}.get(source, source or 'Alert')


def _direction(p):
    d = str(p.get('direction') or p.get('side') or '').lower()
    if d in ('long', 'short'):
        return d
    if p.get('underlying_side') in ('long', 'short'):
        return p['underlying_side']
    return None


def _base(row, family, method, chart_symbol, anchor_ts):
    p = row.get('payload') or {}
    return {
        'id': row.get('id'), 'kind': row.get('kind'),
        'source': row.get('source'), 'symbol': chart_symbol,
        'raw_symbol': row.get('symbol'), 'ts': row.get('ts'),
        'anchor_ts': anchor_ts or row.get('ts'),
        'family': family, 'method': method,
        'direction': _direction(p), 'status': p.get('status'),
        'lines': [], 'bands': [], 'points': [], 'panel': [], 'gaps': [],
    }


def _futures_drawing(row):
    p = row.get('payload') or {}
    kind = row.get('kind')
    if kind in SIGNAL_KIND_LABELS:
        method = SIGNAL_KIND_LABELS[kind]
        anchor = _num(p.get('signal_ts')) or row.get('ts')
    else:
        method = _method_for_alert(p, row.get('source'))
        anchor = _num(p.get('entered_at')) or row.get('ts')
    d = _base(row, 'futures', method, row.get('symbol'), anchor)
    lines, bands, points, panel, gaps = d['lines'], d['bands'], d['points'], d['panel'], d['gaps']
    _line(lines, 'entry', 'Entry', p.get('entry'))
    _line(lines, 'stop', 'Stop', p.get('stop'))
    _line(lines, 'target', 'Target', p.get('target'))
    _line(lines, 'exit', 'Exit', p.get('exit'))
    if kind == 'ict_golden_zone_signal':
        lo, hi = _num(p.get('zone_lo')), _num(p.get('zone_hi'))
        if lo is not None and hi is not None:
            bands.append({'role': 'zone', 'label': 'Golden Zone',
                          'lo': min(lo, hi), 'hi': max(lo, hi),
                          'from_ts': _num(p.get('leg_origin_ts'))})
        _line(lines, 'level', 'Zone midpoint', p.get('level_price'))
        _line(lines, 'vwap', 'VWAP', p.get('vwap'))
        for role, label, ts_key, px_key in (
                ('leg_origin', 'Leg origin', 'leg_origin_ts', 'leg_origin'),
                ('leg_extreme', 'Leg extreme', 'leg_extreme_ts', 'leg_extreme')):
            ts, px = _num(p.get(ts_key)), _num(p.get(px_key))
            if ts is not None and px is not None:
                points.append({'role': role, 'label': label, 'ts': ts, 'price': px})
    elif kind == 'ict_turtle_soup_signal':
        kind_label = str(p.get('level_kind') or 'level').replace('_', ' ')
        _line(lines, 'level', 'Swept level · ' + kind_label, p.get('level_price'))
        ts, px = _num(p.get('sweep_ts')), _num(p.get('sweep_extreme'))
        if ts is not None and px is not None:
            points.append({'role': 'sweep', 'label': 'Sweep extreme',
                           'ts': ts, 'price': px})
    elif kind == 'ict_aoi_fade_signal':
        _line(lines, 'level', 'AOI zone midpoint', p.get('level_price'))
        gaps.append('The AOI fade signal record stores only the zone '
                    'midpoint (level_price) — the zone bounds were not '
                    'published on the record, so no zone band is drawn.')
    elif kind in SIGNAL_KIND_LABELS:
        _line(lines, 'level', 'Level', p.get('level_price'))
    if not lines and not bands:
        return None
    if _num(p.get('entry')) is not None and _num(p.get('stop')) is None \
            and _num(p.get('target')) is None and kind == 'alert':
        gaps.append('This record carries no stop/target bracket '
                    '(timed/horizon exit) — only the entry is drawn.')
    _panel(panel, 'Entry', _fmt(p.get('entry')))
    _panel(panel, 'Stop', _fmt(p.get('stop')))
    _panel(panel, 'Target', _fmt(p.get('target')))
    _panel(panel, 'Exit', _fmt(p.get('exit')))
    _panel(panel, 'R:R', _fmt(p.get('rr') or p.get('signal_rr')))
    _panel(panel, 'Exit reason', p.get('exit_reason'))
    return d


def _odte_drawing(row):
    p = row.get('payload') or {}
    source = row.get('source')
    publication = p.get('publication') or {}
    contract = publication.get('contract') or p.get('contract') or {}
    chart_symbol = (contract.get('underlying') or p.get('underlying')
                    or row.get('symbol'))
    anchor = (_num(p.get('signal_time')) or _num(p.get('trigger_ts'))
              or _num((p.get('trend_day') or {}).get('trigger_ts'))
              or _num(p.get('opened_at')) or row.get('ts'))
    d = _base(row, 'odte', _method_for_alert(p, source), chart_symbol, anchor)
    lines, panel, gaps = d['lines'], d['panel'], d['gaps']
    if _num(p.get('underlying_stop')) is not None or _num(p.get('underlying_target')) is not None:
        # Option-idea shape: premium entry, underlying bracket.
        _line(lines, 'stop', 'Underlying invalidation', p.get('underlying_stop'))
        _line(lines, 'target', 'Underlying target', p.get('underlying_target'))
        strike = _num(contract.get('strike') or p.get('strike'))
        _line(lines, 'strike', 'Strike', strike)
        _panel(panel, 'Strike', _fmt(strike))
        _panel(panel, 'Premium entry', _fmt(p.get('entry')))
        _panel(panel, 'Premium stop', _fmt(p.get('premium_stop')))
        _panel(panel, 'Premium target', _fmt(p.get('premium_target')))
        if not lines:
            return None
        return d
    if source == 'trend_day' or 'premium_stop' in p or 'premium_target' in p:
        # The bracket on these alerts is in OPTION PREMIUM, which is not
        # a price on the underlying chart. What the record does publish
        # in chart space is the trigger spot (trend-day) — draw that,
        # and carry the premium bracket in the panel as text.
        spot = _num((p.get('trend_day') or {}).get('spot'))
        _line(lines, 'level', 'Trigger spot', spot)
        _panel(panel, 'Trigger spot', _fmt(spot))
        _panel(panel, 'Premium entry', _fmt(p.get('entry')))
        _panel(panel, 'Premium stop', _fmt(p.get('premium_stop')))
        _panel(panel, 'Premium target', _fmt(p.get('premium_target')))
        gaps.append('This alert published its bracket in option premium; '
                    'premium prices are not drawn on the underlying chart.')
        if not lines:
            return None
        return d
    _line(lines, 'entry', 'Entry', p.get('entry'))
    _line(lines, 'stop', 'Stop', p.get('stop'))
    _line(lines, 'target', 'Target', p.get('target'))
    _line(lines, 'exit', 'Exit', p.get('exit'))
    if _num(p.get('invalidation')) is not None and _num(p.get('invalidation')) != _num(p.get('stop')):
        _line(lines, 'level', 'Invalidation', p.get('invalidation'))
    if source == 'mu_scalp':
        _line(lines, 'level', 'Extreme', p.get('extreme'))
    if not lines:
        return None
    _panel(panel, 'Entry', _fmt(p.get('entry')))
    _panel(panel, 'Stop', _fmt(p.get('stop')))
    _panel(panel, 'Target', _fmt(p.get('target')))
    _panel(panel, 'Exit', _fmt(p.get('exit')))
    _panel(panel, 'Outcome', p.get('outcome'))
    return d


def _weeklies_drawing(row):
    p = row.get('payload') or {}
    contract = p.get('contract') or (p.get('publication') or {}).get('contract') or {}
    chart_symbol = p.get('underlying') or contract.get('underlying') or row.get('symbol')
    anchor = _num(p.get('opened_at')) or row.get('ts')
    d = _base(row, 'weeklies', _method_for_alert(p, row.get('source')),
              chart_symbol, anchor)
    lines, panel = d['lines'], d['panel']
    strike = _num(contract.get('strike') or p.get('strike'))
    _line(lines, 'strike', 'Strike', strike)
    _line(lines, 'breakeven', 'Breakeven', p.get('breakeven'))
    _line(lines, 'stop', 'Underlying invalidation', p.get('underlying_stop'))
    _line(lines, 'target', 'Underlying target', p.get('underlying_target'))
    if not lines:
        return None
    _panel(panel, 'Strike', _fmt(strike))
    _panel(panel, 'Expiry', contract.get('expiry') or p.get('expiry'))
    _panel(panel, 'Premium entry', _fmt(p.get('entry')))
    _panel(panel, 'Premium stop', _fmt(p.get('premium_stop')))
    _panel(panel, 'Premium target', _fmt(p.get('premium_target')))
    return d


def _sweeps_drawing(row, episode=None):
    p = row.get('payload') or {}
    kind = row.get('kind')
    method = 'Stock Sweeps' if kind == 'stock_sweeps' else 'Futures Sweep'
    sig = (episode or {}).get('signal') or {}
    anchor = _num(sig.get('bar_ts')) or row.get('ts')
    d = _base(row, 'sweeps', method, row.get('symbol'), anchor)
    lines, bands, panel, gaps = d['lines'], d['bands'], d['panel'], d['gaps']
    if episode:
        d['direction'] = _direction(episode) or d['direction']
        if kind == 'stock_sweeps':
            _line(lines, 'entry', 'Entry', sig.get('price'))
            _line(lines, 'target', 'TP1 · OR midpoint', sig.get('or_mid'))
            _panel(panel, 'Entry', _fmt(sig.get('price')))
        else:
            _line(lines, 'entry', 'Entry', sig.get('entry_fill') or sig.get('entry_close'))
            _line(lines, 'target', 'Target', sig.get('target'))
            _panel(panel, 'Entry', _fmt(sig.get('entry_fill') or sig.get('entry_close')))
            _panel(panel, 'Target', _fmt(sig.get('target')))
        _line(lines, 'stop', 'Stop', sig.get('stop'))
        _panel(panel, 'Stop', _fmt(sig.get('stop')))
        lo, hi = _num(sig.get('or_low')), _num(sig.get('or_high'))
        if lo is not None and hi is not None:
            bands.append({'role': 'zone', 'label': 'Opening range',
                          'lo': min(lo, hi), 'hi': max(lo, hi),
                          'from_ts': _num(sig.get('bar_ts'))})
        _panel(panel, 'Outcome', episode.get('outcome'))
    else:
        # Lifecycle event alone: it carries entry/stop (stock) or
        # entry_fill/stop/target (futures) but not the opening range —
        # that lives on the episode record.
        _line(lines, 'entry', 'Entry', p.get('price') or p.get('entry_fill'))
        _line(lines, 'stop', 'Stop', p.get('stop'))
        _line(lines, 'target', 'Target', p.get('target'))
        gaps.append('Episode record not found, so the opening-range band '
                    'is not drawn — it is stored on the episode record, '
                    'not on this lifecycle event.')
    if not lines and not bands:
        return None
    return d


def drawing_for(row, episode=None):
    """Normalized drawing for one stored event row, or None when the
    record carries no drawable geometry. `episode` is the resolved
    sweep episode payload (sweep lifecycle rows only)."""
    if not row:
        return None
    kind = row.get('kind')
    p = row.get('payload') or {}
    if kind in SIGNAL_KIND_LABELS:
        return _futures_drawing(row)
    if kind in SWEEP_KINDS:
        return _sweeps_drawing(row, episode)
    if kind != 'alert':
        return None
    symbol = row.get('symbol') or ''
    if p.get('asset') == 'future' or FUTURE.fullmatch(symbol):
        return _futures_drawing(row)
    if row.get('source') == 'swing_ideas' or (
            _num(p.get('strike')) is not None and _num(p.get('breakeven')) is not None):
        return _weeklies_drawing(row)
    if row.get('source') in ('scanner', 'setup_study', 'mu_scalp',
                             'option_ideas', 'trend_day', 'engine'):
        return _odte_drawing(row)
    return None


def no_drawing_reason(row):
    """Plain-language reason a record has no drawing (chart panel)."""
    p = (row or {}).get('payload') or {}
    status = p.get('status') or ''
    if status:
        return ('The stored record for this alert (status %s) carries no '
                'entry/stop/target geometry — nothing with prices to draw '
                'was published with it.' % status)
    return ('The stored record for this alert carries no drawable '
            'geometry — nothing with prices to draw was published with it.')


def link_line(row, cfg=None):
    """The Discord chart-link line for an alert row ('\\nChart: <url>'),
    or '' when the alert is not covered (no drawable geometry, or a
    non-trade body like the morning brief). Appended by the delivery
    path only; the alert content itself is never altered."""
    if not row or row.get('kind') != 'alert' or row.get('id') is None:
        return ''
    p = row.get('payload') or {}
    if p.get('status') in NO_LINK_STATUSES:
        return ''
    drawing = drawing_for(row)
    if not drawing:
        return ''
    return '\nChart: ' + chart_url(cfg, drawing['symbol'], row['id'])
