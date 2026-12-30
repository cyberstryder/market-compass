"""Discord cleanup gates (Josh, 2026-12-29): real-time Discord is
for live trades and same-day action items only. Shadow books report
in the EOD digest; their real-time posts are silenced at the push
layer while recording/scoring continue untouched."""
import pytest

from compass.alerts import (SHADOW_PUBLICATION_GATE,
                            shadow_publication_silence)
from compass.config import Config


def _row(source, status='option_setup_new'):
    return {'source': source, 'symbol': 'SPY',
            'payload': {'status': status}}


def test_trend_day_publications_silenced():
    d = shadow_publication_silence(_row('trend_day'), now=1.0)
    assert d is not None
    assert d['action'] == 'suppressed'
    assert d['gate'] == SHADOW_PUBLICATION_GATE


def test_swing_idea_publications_silenced():
    d = shadow_publication_silence(
        _row('swing_ideas', 'swing_idea_new'), now=1.0)
    assert d is not None and d['action'] == 'suppressed'


def test_live_and_reserved_surfaces_not_silenced():
    # The scanner funnel (route reserved) and the Weeklies lifecycle
    # (Josh's hand-traded book, stays real-time) are outside the class.
    assert shadow_publication_silence(_row('setup_study')) is None
    assert shadow_publication_silence(_row('smoothers')) is None
    assert shadow_publication_silence(_row('engine', 'closed')) is None


def test_new_push_flags_default_off(monkeypatch):
    for name in ('DAILY_SPREAD_PUSH_ENABLED',
                 'FUTURES_SWEEP_SHADOW_ALERTS_ENABLED',
                 'DISCORD_TEST_ALERTS_ENABLED'):
        monkeypatch.delenv(name, raising=False)
    cfg = Config()
    assert cfg.daily_spread_push_enabled is False
    assert cfg.futures_sweep_shadow_alerts is False
    assert cfg.discord_test_alerts_enabled is False


def test_new_push_flags_can_be_reenabled(monkeypatch):
    monkeypatch.setenv('DAILY_SPREAD_PUSH_ENABLED', 'true')
    monkeypatch.setenv('FUTURES_SWEEP_SHADOW_ALERTS_ENABLED', 'true')
    cfg = Config()
    assert cfg.daily_spread_push_enabled is True
    assert cfg.futures_sweep_shadow_alerts is True


def test_futures_sweep_shadow_alert_gate_spares_kill_switch():
    """The scan-time shadow gate must not be the variable the
    kill-switch card reads: the trip card queues via _queue_alert_row
    directly and the live-card path via queue_alert, both gated by
    futures_sweep_alerts only."""
    import inspect
    from compass import futures_sweep
    src = inspect.getsource(futures_sweep)
    trip = src[src.index("'type': 'kill_switch'") - 400:
               src.index("'type': 'kill_switch'")]
    assert '_queue_alert_row' in trip
    queue_src = inspect.getsource(futures_sweep.queue_alert)
    assert 'futures_sweep_shadow_alerts' not in queue_src
