from . import observation_recovery as recovery
"""Independent forward trials for intraday stock/futures setups, one unit each.

Trials never read or write portfolio risk/positions. Overlapping setups are
separate experiments, not a realizable account equity curve. Only observations
received after activation may open a trial; missing paths are not reconstructed.
"""
import time
from sqlalchemy import Table, Column, String, Float, JSON, Index, select, update, and_, or_
from .store import meta, identity
from .scanner_tm_ab import COVERED as TM_AB_COVERED
from .market import fresh, number, session, day, CT
from datetime import datetime
from .futures import futures_session, research_session
from .instruments import tick_price
from .simulation import bracket, exit_price, FILL_VERSION, FILL_DESCRIPTION
from .quote_path import recorded_path
from .gap_tolerance import scaled_tolerance
from . import futures_variants, futures_assessment, futures_feed_study, futures_feed_reporting
from .setup_reporting import summaries, WINDOW_DAYS

VERSION = 'setup-outcomes-v4'
MAX_GAP = 15
trials = Table('setup_trials_v1', meta,
    Column('id', String(64), primary_key=True), Column('source_id', String(100), nullable=False),
    Column('symbol', String(100), nullable=False), Column('strategy', String(150), nullable=False),
    Column('side', String(10), nullable=False), Column('version', String(50), nullable=False),
    Column('status', String(24), nullable=False), Column('started', Float, nullable=False),
    Column('finished', Float), Column('payload', JSON, nullable=False))
Index('setup_trials_active_symbol', trials.c.status, trials.c.symbol)
Index('setup_trials_started', trials.c.started)


class SetupStudy:
    def __init__(self, db, cfg, clock=None):
        self.db, self.cfg = db, cfg
        self.clock = clock

    def start(self, c, signal, now, spec, alerted=True, primary=True,
              tm_stamp=None, tm_arm=None, bracket_override=None):
        if not self.cfg.setup_study or spec['asset'] not in ('future', 'stock', 'option') or signal.get('track') == 'swing':
            return None
        if spec['asset']=='option' and not (signal.get('strategy','').startswith('0dte-') or signal.get('strategy','').startswith('swing-')):
            return None
        key = identity(VERSION, signal['id'])
        previous = c.execute(select(trials.c.id).where(trials.c.source_id == signal['id'])).first()
        if previous:
            return previous[0]
        activation = self.db.get(c, 'setup_study:activation')
        if activation is None:
            activation = {'at':now, 'version':VERSION}
            self.db.put(c, 'setup_study:activation', activation)
        q = self.db.get(c, 'quote:'+signal['symbol'])
        if self.clock:
            now = self.clock()
        if self.db.get(c, 'setup_study:model_activation:'+VERSION) is None:
            self.db.put(c, 'setup_study:model_activation:'+VERSION, {'at':now,'version':VERSION,'fill_version':FILL_VERSION})
        future = spec['asset'] == 'future'
        hours = research_session(now, signal['symbol']) if future else None
        cash = session(day(now)) if not future else None
        deadline = hours['flatten_at'] if future else (cash[1] if cash else now)
        opened = hours['entry_open'] if future else bool(cash and cash[0] <= now < cash[1]-60)
        cause = None
        stamp = number(signal.get('signal_time'))
        if stamp is None or not 0 <= now-stamp <= 90:
            cause = 'Signal is not a fresh completed-bar candidate'
        elif not opened:
            cause = 'Outside the configured research entry session'
        elif not fresh(q, now) or not stamp <= q['ts'] <= now:
            cause = 'Fresh two-sided quote after the signal is required'
        long = signal['side'] == 'long'
        entry = stop = target = risk = risk_basis = None
        if cause is None:
            try:
                prices = bracket(signal, q, spec)
                entry,stop,target = (prices[k] for k in ('entry','stop','target'))
                if bracket_override is not None:
                    # Scanner x TM B2 construction (registration
                    # 2026-12-14): stop/target come from the TM record
                    # (flip / magnet), entry stays A's basis. Geometry
                    # is validated against the live quote exactly as
                    # bracket() validates its own: a degenerate or
                    # already-invalidated construction is an excluded
                    # trial with its cause, never a repaired bracket.
                    o_stop = number(bracket_override.get('stop'))
                    o_target = number(bracket_override.get('target'))
                    if o_stop is None or o_target is None:
                        raise ValueError('TM construction levels are not numeric')
                    o_stop = tick_price(o_stop, spec['tick'], not long)
                    o_target = tick_price(o_target, spec['tick'], long)
                    if long and not (o_stop < entry < o_target and q['bid'] > o_stop):
                        raise ValueError('TM construction bracket invalid or already invalidated')
                    if not long and not (o_stop > entry > o_target and q['ask'] < o_stop):
                        raise ValueError('TM construction bracket invalid or already invalidated')
                    stop, target = o_stop, o_target
                    prices = {**prices, 'stop': stop, 'target': target,
                              'distance': (entry-stop)*(1 if long else -1)}
                if spec['asset']=='option':
                    # A long option's worst case is the premium paid, not the
                    # modeled stop distance: a full premium loss must read as
                    # -1R, not -3R.
                    risk = entry*spec['multiplier']+2*spec['fee']
                    risk_basis = 'premium_paid'
                else:
                    risk = prices['distance']*spec['multiplier']+2*spec['fee']
                    risk_basis = 'stop_distance'
            except ValueError as error:
                cause = str(error)
        p = {**{k:signal[k] for k in ('id','symbol','side','strategy','rule','signal_time','signal_price','track','underlying','underlying_side') if k in signal},
            **spec, 'id':key, 'source_id':signal['id'], 'version':VERSION, 'qty':1,
            'status':'excluded' if cause else 'open', 'reason':cause,
            'started':now, 'finished':now if cause else None, 'entry':entry, 'stop':stop, 'target':target,
            'evaluation_policy':'independent-all-setups-v1', 'entry_spread':q['ask']-q['bid'] if fresh(q,now) else None, 'initial_risk':risk, 'risk_basis':risk_basis, 'flatten_at':deadline, 'alerted':alerted, 'primary':primary,
            'fill_version':FILL_VERSION, 'fill_model':FILL_DESCRIPTION, 'observation_model':'recorded-quotes-v2',
            'replayed_samples':0,
            'last_quote_ts':q['ts'] if fresh(q, now) else None, 'samples':0, 'max_gap_seconds':0,
            'mfe_r':0, 'mae_r':0, 'pnl':None, 'r_multiple':None,
            'basis':'Independent one-unit trial; sampled executable quotes, one adverse entry/stop tick, illustrative fees; not account P&L'}
        if tm_stamp is not None:
            # Scanner x TM A/B shadow (registration 2026-12-14): the TM
            # snapshot (or its miss marker) rides on the trial record;
            # B-arm clones additionally carry tm_arm. Neither field is
            # read by the outcome machinery — scoring is unchanged.
            p['tm'] = tm_stamp
        if tm_arm is not None:
            p['tm_arm'] = tm_arm
        p['collection_version']=(q or {}).get('collection_version','unversioned')
        if p['collection_version'] in ('option-reliability-v5','option-reliability-v6','option-reliability-v7','option-reliability-v8'):recovery.enable(p)
        # Signal-to-fill delay: how long between signal generation and position entry.
        # Tracks whether data feed latency causes late entries.
        _sig_time = signal.get('signal_time')
        if _sig_time and not cause:
            p['signal_to_fill_seconds'] = round(now - _sig_time, 2)
            # Log if delay exceeds 5 seconds (potential late entry)
            if p['signal_to_fill_seconds'] > 5:
                p['late_entry'] = True
        cash_hours=session(day(now))
        context=signal.get('context',{})
        p['research_context']={
            'version':'entry-context-v1', 'frozen_at':now,
            'session':'cash' if cash_hours and cash_hours[0]<=now<cash_hours[1] else 'overnight',
            'hour_ct':datetime.fromtimestamp(now,CT).hour,
            'market_state':futures_assessment.assess(context,now).get('state','unknown'),
            'inputs':{k:context[k] for k in ('asof','vwap','ema9','ema21','htf15_bias','atr14','rvol20') if k in context}}
        if future:
            p['market_assessment'] = futures_assessment.freeze(self.db, c, signal, now, q, spec)
            p['research_context']['market_state']=p['market_assessment'].get('state','unknown')
            p['entry_variants'] = futures_variants.classify(self.db, c, signal, now, cause is None)
            comparison = futures_feed_study.freeze(self.db, c, signal, now, cause is None, p['market_assessment'])
            if comparison is not None:
                p['feed_comparison'] = comparison
        c.execute(self.db.insert(trials).values(id=key, source_id=signal['id'], symbol=p['symbol'],
            strategy=p['strategy'], side=p['side'], version=VERSION, status=p['status'], started=now,
            finished=p['finished'], payload=p).on_conflict_do_nothing(index_elements=['id']))
        return key

    def save(self, c, p):
        c.execute(update(trials).where(trials.c.id == p['id']).values(
            status=p['status'], finished=p.get('finished'), payload=p))

    def finish(self, c, p, now, reason, price=None, quote_ts=None):
        if price is None and recovery.defer(self.db,c,p,now,reason):
            self.save(c,p)
            return
        if (price is None and recovery.is_gap(reason)
                and p.get('gap_policy') == recovery.VERSION
                and p.get('flatten_at') and now < p['flatten_at']):
            # Pause-not-terminate (2026-10-26): same rule as option_ideas —
            # past the storage grace the trial stays open and paused; a
            # resuming quote resolves it naturally (data_gap-excluded).
            # At/after flatten_at the backstop below terminates it.
            recovery.pause(p, now)
            self.save(c,p)
            return
        recovery.settle_open_hole(p, now)
        if price is None:recovery.register(self.db,c,p,now,reason)
        else:recovery.clear(p)
        p.update(status='closed' if price is not None else 'unresolved', finished=now,
                 exit_reason=reason, exit=price, exit_quote_ts=quote_ts, elapsed_seconds=now-p['started'])
        if price is not None:
            p['pnl'] = (price-p['entry'])*(1 if p['side']=='long' else -1)*p['multiplier']-2*p['fee']
            p['r_multiple'] = p['pnl']/p['initial_risk']
            p['outcome'] = 'win' if p['pnl']>0 else 'loss' if p['pnl']<0 else 'breakeven'
        else:
            p['outcome'] = 'unresolved'
        self.save(c, p)
        if p['alerted'] and p['primary']:
            self.db.append(c, 'alert', 'setup_study', p['symbol'], now,
                {**p, 'status':'setup_result', 'mode':'SIMULATED', 'study_status':p['status']}, 'setup-result:'+p['id'])

    def tick(self, c, now):
        if not self.cfg.setup_study:
            return
        futures_feed_study.activate(self.db, c, now)
        if self.db.get(c, 'setup_study:activation') is None:
            self.db.put(c, 'setup_study:activation', {'at':now, 'version':VERSION})
        rows = c.execute(select(trials.c.payload).where(trials.c.status == 'open')).scalars().all()
        quotes = {}
        paths = {}
        for p in rows:
            symbol = p['symbol']
            if symbol not in quotes:
                quotes[symbol] = self.db.get(c, 'quote:'+symbol)
            q = quotes[symbol]
            observed = self.clock() if self.clock else now
            if p.get('observation_model') == 'recorded-quotes-v2':
                if symbol not in paths:
                    after = min(r['last_quote_ts'] for r in rows if r['symbol'] == symbol)
                    paths[symbol] = recorded_path(self.db,c,symbol,after,observed)
                path, truncated, archive_check = paths[symbol]
                p['archive_check'] = archive_check
                # The cached history only covers this cutoff. Advancing the
                # decision clock after a slow query (or for another trial)
                # would treat time we never queried as missing market data.
                observed = archive_check['checked_at']
                p['observation_evidence_at'] = observed
                p['evidence_checked_at'] = observed
                if truncated and not path:
                    p['gap_detail'] = {'reason':'recorded_batch_contains_no_usable_quotes','checked_at':observed,
                        'subscriptions':recovery.subscription_evidence(self.db,c,[symbol])}
                    self.finish(c,p,observed,'observation_gap')
                    continue
                for recorded in path:
                    if recorded['ts'] <= p['last_quote_ts']:
                        continue
                    p['replayed_samples'] += 1
                    self.observe(c,p,recorded,observed,recorded=True)
                    if p['status'] != 'open' or recovery.blocked(p):
                        break
                if (p['status'] == 'open' and observed >= p['flatten_at']
                        and (truncated or recovery.blocked(p) or p.get('data_gap'))):
                    # Flatten backstop for gap-impeded trials (2026-10-27):
                    # a paused trial whose recorded path stays truncated, or
                    # whose hole never fills, never reaches observe()'s own
                    # flatten branch and hangs open past its session (the
                    # Oct 27 futures aggregate carried 124 such trials as
                    # unresolved observation_gap). Terminate it at the
                    # flatten, priced from the freshest quote on record when
                    # one exists; an unpriced finish keeps the trial
                    # data_gap-excluded (neither win nor loss).
                    last_q = self.db.get(c, 'quote:'+symbol) or {}
                    price = last_q.get('bid') if p['side'] == 'long' else last_q.get('ask')
                    if price is not None:
                        self.finish(c, p, observed, 'session_flatten', price=price, quote_ts=last_q.get('ts'))
                    else:
                        self.finish(c, p, observed, 'session_flatten')
                    continue
                if recovery.blocked(p):
                    self.save(c,p)
                    continue
                if p['status'] == 'open' and not truncated:
                    self.observe(c,p,q,observed)
                elif p['status'] == 'open':
                    p['replay_pending'] = True
                if p['status'] == 'open':
                    recovery.clear(p)
                    self.save(c,p)
                continue
            self.observe(c,p,q,observed)
        self.db.put(c, 'setup_study:worker', {'at':now, 'version':VERSION})

    def build_report(self, c, now):
        feed_activation = self.db.get(c, futures_feed_study.KEY)
        report = report_for(c, now)
        report['feed_comparison'] = futures_feed_reporting.report(c, trials, now, feed_activation)
        return report

    def report_tick(self, now=None):
        from .setup_report_worker import ReportWorker
        return ReportWorker(self).refresh(now)

    async def run_reports(self):
        from .setup_report_worker import run
        await run(self)

    def observe(self, c, p, q, observed, recorded=False):
        # Legacy trials keep their original latest-quote method. V2 may
        # replay quotes that were already recorded fresh by the collector.
        checked = q['recorded_at'] if recorded else observed
        last = p['last_quote_ts']
        if not fresh(q, checked) or q['ts'] > checked or q['ts'] <= last:
            # Flatten deadline takes precedence over quote gaps: if we're past
            # flatten_at, close the position now using the last available price
            # rather than leaving it open with session_quote_missing.
            if observed >= p['flatten_at'] and p['status'] == 'open':
                last_q = self.db.get(c, 'quote:'+p['symbol']) or {}
                price = last_q.get('bid') if p['side'] == 'long' else last_q.get('ask')
                if price is not None:
                    self.finish(c, p, observed, 'session_flatten', price=price, quote_ts=last_q.get('ts'))
                else:
                    self.finish(c, p, observed, 'session_flatten')
                return
            if observed-last > scaled_tolerance(p.get('quote_gaps')) and not recorded:
                from .gap_tolerance import tolerance_detail
                p['gap_detail'] = {'last_quote_ts':last, 'checked_at':observed,
                                   'latest_quote_ts':(q or {}).get('ts'), 'reason':'no_usable_quote',
                                   'gap_tol':scaled_tolerance(p.get('quote_gaps')),
                                   'tol_detail':tolerance_detail(p.get('quote_gaps')),
                                   'subscriptions':recovery.subscription_evidence(
                                       self.db,c,[p['symbol']]),
                                   'hole_disqualified':[
                                       row for row in (p.get('archive_check') or {}).get('disqualified',[])
                                       if last < row['ts'] <= observed][:20]}
                self.finish(c, p, observed, 'observation_gap')
            return
        gap = q['ts']-last
        p['max_gap_seconds'] = max(p['max_gap_seconds'], gap)
        # Judge this hole against the symbol's own print cadence (rolling
        # gaps between accepted quotes), not the flat 15s index standard.
        tol = scaled_tolerance(p.get('quote_gaps'))
        if gap > tol or q['ts'] > p['flatten_at']+5:
            from .gap_tolerance import tolerance_detail
            p['gap_detail'] = {'last_quote_ts':last, 'next_quote_ts':q['ts'],
                               'checked_at':observed, 'gap_seconds':gap, 'gap_tol':tol,
                               'tol_detail':tolerance_detail(p.get('quote_gaps')),
                               'subscriptions':recovery.subscription_evidence(
                                   self.db,c,[p['symbol']]),
                               'hole_disqualified':[
                                   row for row in (p.get('archive_check') or {}).get('disqualified',[])
                                   if last < row['ts'] <= q['ts']][:20],
                               'reason':'missing_recorded_path'}
            if (p.get('gap_policy') == recovery.VERSION and gap > tol
                    and q['ts'] <= p['flatten_at']+5):
                # Pause-not-terminate (2026-10-26): this quote CLOSES the
                # hole — charge it and evaluate the quote (the trial
                # resolves on its natural stop/target/flatten, still
                # data_gap-excluded) instead of dying on the hole.
                recovery.account_hole(p, gap)
                p.pop('measurement_paused_from', None)
            else:
                self.finish(c, p, observed, 'session_quote_missing' if observed >= p['flatten_at'] else 'observation_gap')
                return
        gaps = p.setdefault('quote_gaps', [])
        gaps.append(gap)
        del gaps[:-32]
        p['last_quote_ts'] = q['ts']
        p['samples'] += 1
        long = p['side']=='long'
        executable = q['bid'] if long else q['ask']
        marked = (executable-p['entry'])*(1 if long else -1)*p['multiplier']-2*p['fee']
        p['mfe_r'] = max(p['mfe_r'], marked/p['initial_risk'])
        p['mae_r'] = min(p['mae_r'], marked/p['initial_risk'])
        stopped = executable <= p['stop'] if long else executable >= p['stop']
        target = executable >= p['target'] if long else executable <= p['target']
        session_clock = q['ts'] if p.get('observation_model') == 'recorded-quotes-v2' else observed
        reason = 'stop' if stopped else 'target' if target else 'session_flatten' if session_clock >= p['flatten_at'] else None
        if reason:
            # Never award a favorable gap beyond a resting target price.
            price = p['target'] if reason == 'target' else tick_price(
                executable+(-p['tick'] if long else p['tick']), p['tick'], not long)
            if p.get('fill_version') == FILL_VERSION:
                price = exit_price(p,q,reason)
            p['exit_observed_at'] = checked
            self.finish(c, p, observed, reason, price, q['ts'])
        else:
            p['replay_pending'] = False
            if not recorded:
                self.save(c, p)


def export_tm_ab(c, since=None, after_started=None, after_id=None,
                 limit=100):
    """Paged RAW trial payloads for the Scanner x TM A/B shadow
    (registration 2026-12-14): every trial on a TM-covered symbol —
    Arm A records (with their TM stamps) and the B1/B2 clones — in
    (started, id) order. The weekly readout aggregates these rows
    itself; nothing here scores or judges. Cursor: feed the returned
    next_after_started / next_after_id back until both come back
    null."""
    q = select(trials.c.payload).where(trials.c.symbol.in_(TM_AB_COVERED))
    if since is not None:
        q = q.where(trials.c.started >= since)
    if after_started is not None:
        if after_id is not None:
            q = q.where(or_(trials.c.started > after_started,
                            and_(trials.c.started == after_started,
                                 trials.c.id > after_id)))
        else:
            q = q.where(trials.c.started > after_started)
    q = q.order_by(trials.c.started, trials.c.id).limit(limit)
    return list(c.execute(q).scalars().all())


def report_for(c, now):
    report = summaries(c, trials, now)
    records = c.execute(select(trials.c.payload).where(
        trials.c.started >= now-WINDOW_DAYS*86400, trials.c.started <= now)
        .order_by(trials.c.started.desc(), trials.c.id.desc()).limit(100)).scalars().all()
    return {**report, 'at':now, 'version':VERSION, 'records':records,
        'truncated':False, 'window_days':WINDOW_DAYS, 'limit':None,
        'coverage':'full_window', 'since':now-WINDOW_DAYS*86400,
        'records_limit':100, 'records_has_more':report['count']>len(records),
        'basis':'Independent one-unit experiments grouped by contract, strategy, direction, version and alert cohort; overlapping results are not portfolio returns'}


def snapshot(db, c, cfg, now):
    return {**db.get(c, 'setup_study:report', {'groups':[], 'records':[], 'count':0}),
        'futures_census':[v['snapshot'] for k,v in db.prefix(c,'futures_research:').items() if 'snapshot' in v],
        'enabled':cfg.setup_study, 'activation':db.get(c, 'setup_study:activation'),
        'model_activation':db.get(c, 'setup_study:model_activation:'+VERSION),
        'entry_variants_activation':db.get(c, futures_variants.PREFIX+'activation'),
        'feed_comparison_activation':db.get(c, futures_feed_study.KEY),
        'worker':db.get(c, 'setup_study:worker'), 'max_entries':cfg.max_entries}


def _expiry_dte(expiry,today):
    try:
        return (datetime.fromisoformat(str(expiry)).date()
                -datetime.fromisoformat(today).date()).days
    except (ValueError,TypeError):
        return None


def option_requests(db,c,now,max_dte=7):
    """Request fresh quotes for every waiting 0DTE hypothesis; no account checks.

    The returned list is the subscription cap's pending tranche
    (active_observations.select_contracts): pendings are visited in
    window-imminence order (earliest expiry first), so under cap
    pressure the names whose selection windows close soonest name
    their contracts first.

    2026-11-14 funnel fix (Defect 2): the chain-age <= 120s gate is
    removed -- it gated this rendezvous on the very chain freshness
    it exists to compensate for (pending names' chains run a median
    ~53 min old, so the request almost never fired). Contract
    identity does not go stale the way quotes do, so the freshest
    chain on hand, whatever its age, names the contracts. Expiry
    coverage extends from today only to the nearest expiry inside
    the book's window (max_dte = cfg.option_0dte_max_dte), matching
    what Engine.options can actually select -- names without daily
    expiries previously never got their selectable contracts
    requested."""
    wanted=[]
    # Live pendings via Store.waiting_pendings (status/window filtered
    # server-side, 2026-11-04 lane repair): this loop previously
    # prefix()-hauled the entire accumulated pending population --
    # the same unbounded read that starved the pending chain lane.
    pendings=db.waiting_pendings(c,now)
    pendings.sort(key=lambda p:p.get('expires_at') or float('inf'))
    today=day(now)
    for pending in pendings:
        symbol=pending.get('symbol');price=pending.get('signal_price')
        if not symbol or price is None:
            continue
        chain=db.get(c,'chain:'+symbol,{})
        kind='call' if pending.get('side')=='long' else 'put'
        contracts=[o for o in chain.get('contracts',[])
                   if o.get('type')==kind and o.get('multiplier')==100]
        expiries=sorted({str(o.get('expiry')) for o in contracts
                         if (dte:=_expiry_dte(o.get('expiry'),today)) is not None
                         and 0<=dte<=max_dte})
        if not expiries:
            continue
        nearest=expiries[0]
        contracts=[o for o in contracts if str(o.get('expiry'))==nearest]
        contracts.sort(key=lambda o:abs(o['strike']-price))
        wanted.extend(o['symbol'] for o in contracts[:8])
    return list(dict.fromkeys(wanted))
