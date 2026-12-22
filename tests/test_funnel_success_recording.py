"""Funnel success-path recording (2026-12-22, funnel-silence diagnosis).

Before this change a successful research selection emitted no diagnostic
event: the audit lived only in the pending state row, which no API serves,
so the funnel's records could not distinguish (a) eligible selections
stopped occurring, (b) selections occur but notify_eligible is never true,
(c) study.start excludes every eligible selection. These tests pin the
recording: every research options() audit is mirrored to
option_selection_diagnostic events, and a selection emits one terminal
'observed' event carrying notify_eligible and whether the
option_setup_new publication append happened. Gate behavior is unchanged
-- the existing funnel suites pin that; here the state-row outcomes are
asserted alongside the events.
"""
from compass.engine import Engine
from test_setup_study import db, cfg, NOW, quote, signal
from test_unrestricted_evaluation import seed_options, CALL


def _research_pending(engine,c,sig_id='fx',eligible=False):
    s={**signal(sig_id,symbol='SPY'),'invalidation':99,'context':{'atr14':1}}
    engine.observe_setup(c,s,NOW,alerted=eligible,primary=eligible)
    return s


def _events(db,c):
    return [r['payload'] for r in db.recent(c,'option_selection_diagnostic')]


def _terminals(db,c):
    return [p for p in _events(db,c) if p.get('terminal_status')=='observed']


def test_research_selection_success_is_mirrored_with_terminal_observed_event(db,cfg):
    engine=Engine(db,cfg)
    with db.tx() as c:
        seed_options(db,c)
        _research_pending(engine,c)
        engine.scanner.retry_options(c,{'SPY':quote()},NOW,engine)
        # Gate outcome unchanged: selected, pending observed, audit in the row.
        pending=db.get(c,'pending_research_options:fx')
        assert pending['status']=='observed'
        assert pending['last_selection']['selected_contract']==CALL
        # The attempt audit is mirrored (non-final), as non-research audits are.
        mirrors=[p for p in _events(db,c) if not p['final']]
        assert len(mirrors)==1
        m=mirrors[0]
        assert m['version']=='funnel-recording-v2' and m['research_only'] is True
        assert m['audit_status']=='observed' and m['selected_contract']==CALL
        assert m['notify_eligible'] is False and m['published'] is False
        assert m['setup_trial_id']
        # Exactly one terminal 'observed' event, carrying the fork fields.
        terminals=_terminals(db,c)
        assert len(terminals)==1
        t=terminals[0]
        assert t['final'] is True and t['expiry_reason'] is None
        assert t['signal_id']=='fx' and t['pending_key']=='pending_research_options:fx'
        assert t['notify_eligible'] is False and t['published'] is False
        assert t['selected_contract']==CALL and t['setup_trial_id']==m['setup_trial_id']
        # notify_eligible False -> no publication append happened.
        assert not [r for r in db.recent(c,'alert') if r['payload'].get('status')=='option_setup_new']


def test_research_selection_terminal_event_records_publication_when_notify_eligible(db,cfg):
    engine=Engine(db,cfg)
    with db.tx() as c:
        seed_options(db,c)
        _research_pending(engine,c,sig_id='loud',eligible=True)
        engine.scanner.retry_options(c,{'SPY':quote()},NOW,engine)
        assert db.get(c,'pending_research_options:loud')['status']=='observed'
        terminals=_terminals(db,c)
        assert len(terminals)==1
        t=terminals[0]
        assert t['notify_eligible'] is True and t['published'] is True
        assert t['selected_contract']==CALL and t['setup_trial_id']
        pubs=[r for r in db.recent(c,'alert') if r['payload'].get('status')=='option_setup_new']
        assert len(pubs)==1


def test_research_selection_failure_audit_is_mirrored_too(db,cfg):
    engine=Engine(db,cfg)
    with db.tx() as c:
        seed_options(db,c)
        chain=db.get(c,'chain:SPY');chain['asof']=NOW-901;db.put(c,'chain:SPY',chain)
        _research_pending(engine,c)
        engine.scanner.retry_options(c,{'SPY':quote()},NOW,engine)
        # Gate outcome unchanged: still waiting, audit kept in the state row.
        pending=db.get(c,'pending_research_options:fx')
        assert pending['status']=='waiting'
        assert pending['last_selection']['reason']=='No recent options chain'
        events=_events(db,c)
        assert len(events)==1
        p=events[0]
        assert p['final'] is False and p['terminal_status'] is None
        assert p['research_only'] is True and p['notify_eligible'] is False
        assert p['audit_reason']=='No recent options chain'
        assert p['chain_age_seconds']==901 and p['selected_contract'] is None
        assert _terminals(db,c)==[]
        assert not db.prefix(c,'trade:') and not db.prefix(c,'position:')


def test_research_failure_mirror_is_deduped_like_other_diagnostics(db,cfg):
    # The save/append path's signature/5s dedupe bounds the new volume:
    # repeated identical research attempts emit one mirrored event.
    engine=Engine(db,cfg)
    with db.tx() as c:
        seed_options(db,c)
        chain=db.get(c,'chain:SPY');chain['asof']=NOW-901;db.put(c,'chain:SPY',chain)
        _research_pending(engine,c)
        engine.scanner.retry_options(c,{'SPY':quote()},NOW,engine)
        engine.scanner.retry_options(c,{'SPY':quote(NOW+1)},NOW+1,engine)
        assert len(_events(db,c))==1
        assert db.get(c,'pending_research_options:fx')['status']=='waiting'
