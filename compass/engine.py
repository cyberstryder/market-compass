"""Versioned deterministic scans and simulated fills. No order routing."""
import asyncio
import logging
import time
import uuid
import re
from datetime import date
from .market import levels,fresh,day,session,dedup
from .store import identity
from .alert_format import alert_context
from .futures import futures_session,risk_day,future_levels,active_selection,prior_rth
from .instruments import future_spec, tick_price
from .setup_study import SetupStudy
from . import scanner_tm_ab
from .option_ideas import OptionIdeas
from .simulation import bracket, exit_price, FILL_VERSION, FILL_DESCRIPTION
from . import paper_risk
from .operating_mode import policy, research_notice
from sqlalchemy import select
from .setup_study import trials

VERSION="orb15-breakout-v1"

# Selection chain gate (2026-11-05): a chain snapshot stays selectable
# while it is at most this old. Josh's 2026-11-05 decision, on the
# chain-lane diagnosis's arithmetic (total fetch supply ~177/h against
# the ~4,200/h a 120s gate needed for the ~140 names holding live
# pendings), supersedes his 2026-11-03 'move the data, the 120s gate
# stays' ruling. The gate guards the contract universe; execution
# pricing stays guarded by the 60s per-contract freshness check
# (cfg.option_quote_max_age) and G2-G4. 2026-11-12 (Josh, on that
# day's diagnosis): the freshness check now judges snapshot-pinned
# quotes relative to their snapshot (audit_fresh below) -- the Nov 5
# pairing of pinning with the unchanged 60s wall-clock bound made
# every chain older than 60s fail freshness by construction.
CHAIN_MAX_AGE_SECONDS=900
# Audit-imminence refresh requests (rendezvous, 2026-11-05; imminence
# restored 2026-11-12): a chain-blocked audit whose pending is inside
# its final CHAIN_REFRESH_IMMINENT_S of window writes one
# chain_refresh_request:<symbol> row; the pending chain lane serves
# outstanding requests first. The 2026-11-05 version wrote on EVERY
# block with a 120s TTL sized for a ~60s lane cycle; the 2026-11-12
# diagnosis measured the lane's real cadence (one chains('pending')
# run serves <=2 fetches and a Massive fetch takes ~10-30s under RTH
# load, so one rotation of the ~45-name imminent set takes ~12-23
# min) and the result was indistinguishable from chance (median next
# fetch 1,833s after a request; 7% served within 150s). The TTL is
# therefore sized to ~2 rotations of the imminent set, and the
# request additionally never outlives its pending: it expires with
# the selection window it was written for.
CHAIN_REFRESH_REQUEST_TTL_S=1200
# A blocked audit is audit-imminent when its selection window closes
# within this many seconds: the final third of the 30-minute research
# window (observe_setup). A chain fetched on service then stays
# inside the 900s gate for the rest of the window, and the
# outstanding request set is the final-third subset (~45 of ~140
# waiting names) instead of the whole universe.
CHAIN_REFRESH_IMMINENT_S=600
# Creation-time requests (funnel fix 1C, 2026-11-16; Josh's approval
# 2026-11-15 on the funnel-fix design): observe_setup writes the same
# rendezvous row when a research pending is CREATED, so one chain
# fetch early in the 30-minute window makes snapshot_asof >
# signal_time for every later audit of that pending -- the structural
# cure for the fresh-after-signal kills (Monday 2026-11-16 funnel
# read: 2,276 of 7,248 contract rejections, 97%+ of them pinned
# snapshots fetched before the signal). Same row shape, same TTL cap,
# same consumer as the audit-imminent write; the request set grows to
# ~all pending names, which already dominate the lane's live set. The
# audit-imminent write remains for pendings whose chain is still
# stale in the final third (its write lands after the creation
# request's TTL cap expires).
# Per-audit contract walk bound (2026-11-14 funnel fix, Defect 4):
# Engine.options checks eligible contracts nearest-first and stops at
# the first pass; the bound is a work bound on the tick, not a
# selection preference. At 8, every Friday 2026-11-13 audit was
# truncated (eligible median 140) and the audit became pass/fail on
# exactly the 8 nearest contracts, whose prints may be quiet while a
# further strike is printing. 24 keeps the preference order and the
# stop-at-first-pass structure; contracts_truncated stays recorded so
# the bound remains measurable.
AUDIT_CONTRACT_WALK=24

def audit_quote(chain,contract,stored):
    """Resolve the quote a selection audit judges a candidate on.

    Quote pinning (2026-11-05): the stored quote:<contract> row ages
    independently of the chain snapshot the audit is evaluating, and
    vendor timestamps on snapshot quotes already lag 65-391s at fetch
    time (chain-lane diagnosis Q4) -- a fresh snapshot's candidates
    died on 'Missing or invalid fresh quote' because their quote rows
    were older than the snapshot that contained them. A chain snapshot
    embeds a quote per contract; that row is an observation of the
    quote as of the snapshot's asof. When the stored row is older than
    the snapshot observation, the audit judges the snapshot quote;
    when a streamed row is at least as new, it wins, exactly as
    before.

    2026-11-12: the pinned quote now carries its own vendor timestamp
    (the snapshot quote's ts, falling back to asof when the vendor
    gave none) plus 'snapshot_asof', so audit_fresh can judge it
    relative to the snapshot instead of stamping it at asof and
    judging it against the wall clock.
    """
    snap=(contract or {}).get('quote') or {}
    asof=(chain or {}).get('asof')
    if asof is None or snap.get('bid') is None or snap.get('ask') is None:
        return stored
    if stored and (stored.get('ts') or 0)>=asof:
        return stored
    snap_ts=snap.get('ts')
    return {**snap,'ts':asof if snap_ts is None else snap_ts,
        'snapshot_asof':asof,'source':(chain or {}).get('source'),
        'symbol':(contract or {}).get('symbol'),
        'quote_origin':'chain_snapshot'}

def audit_fresh(q,checked_at,max_age):
    """Freshness judgment for a selection-audit quote (2026-11-12).

    Josh's 2026-11-12 decision on that day's chain-lane diagnosis:
    of the audits that cleared the 900s chain gate, 78% died on the
    60s per-contract freshness check because a pinned quote inherited
    the chain's fetch time -- any chain older than 60s failed by
    construction. A snapshot-pinned quote is therefore judged
    RELATIVE to its snapshot: fresh() evaluated at the snapshot's
    asof against the quote's own vendor timestamp measures the
    quote's age at capture (validity and the future-skew tolerance
    included), so a quote already stale when the chain was fetched
    still fails; the chain's wall-clock age at audit is the chain
    gate's job (<=CHAIN_MAX_AGE_SECONDS, enforced in options() before
    any contract is judged). Quotes from any live/streamed source
    keep the 60s wall-clock bound at the audit moment, unchanged.
    """
    if q and q.get('quote_origin')=='chain_snapshot':
        return fresh(q,q.get('snapshot_asof',checked_at),max_age)
    return fresh(q,checked_at,max_age)

def spec(symbol):
    future = future_spec(symbol)
    if future: return future
    if symbol.startswith("O:") or (len(symbol)>15 and any(x.isdigit() for x in symbol)):
        return {"tick":.01,"multiplier":100,"fee":.65,"max_qty":1,"asset":"option"}
    return {"tick":.01,"multiplier":1,"fee":0,"max_qty":100,"asset":"stock"}

def fill(q,side,tick,entering=True):
    buying=(side=="long")==entering
    return q["ask"]+tick if buying else max(tick,q["bid"]-tick)

def candidate(symbol,previous,bar,context,now):
    if not context.get("or_complete") or not context.get("atr14") or context["atr14"]<=0: return None
    if not 0<=now-(bar["ts"]+60)<=90 or bar["ts"]<context["session_open"]+900: return None
    if bar["ts"]>=context.get("entry_end",context["session_close"]-1800) or bar["ts"]-previous["ts"]!=60: return None
    p,b=previous["payload"]["c"],bar["payload"]["c"]
    high,low=context["or_high"],context["or_low"]
    side="long" if p<=high<b else "short" if p>=low>b else None
    if not side: return None
    version=context.get("rule_version",VERSION)
    return {"id":identity(version,symbol,bar["ts"],side),"strategy":version,"symbol":symbol,
        "side":side,"signal_time":bar["ts"]+60,"decided_at":now,"signal_price":b,
        "stop_distance":max(context["atr14"]*1.5,spec(symbol)["tick"]*4),
        "reason":"Closed minute crossed the completed 15-minute "+context.get("range_name","RTH")+" opening range",
        "context":context,"bar_event":bar["id"],"status":"candidate","track":"intraday"}

class Engine:
    def __init__(self,db,cfg,clock=None):
        self.db,self.cfg=db,cfg
        self.clock=clock
        self.owner=uuid.uuid4().hex
        self._bar_cache={}
        self.policy_logged=False
        from .scanner import Scanner
        self.scanner=Scanner(db,cfg)
        self.study=SetupStudy(db,cfg,clock)
        self.ideas=OptionIdeas(db,cfg,clock)
        from .ice_shadow import IceShadow
        self.ice_shadow=IceShadow(db,cfg)

    specification=staticmethod(spec)

    def alert(self,c,symbol,data,key):
        kind = 'alert' if self.cfg.paper_trading else 'paper_decision'
        self.db.append(c,kind,"engine",symbol,time.time(),{"mode":"SIMULATED",**data},key)

    def entry_check(self,c,signal,now):
        symbol,side=signal["symbol"],signal["side"]
        s=spec(symbol)
        q=self.db.get(c,"quote:"+symbol)
        if self.clock:
            now=self.clock()
        hours=session(day(now))
        reason=None
        if s["asset"]=="future":
            if not futures_session(now,symbol)["entry_open"]: reason="Outside futures entry session or exchange pause"
        else:
            # Options get a shorter late-session entry cutoff (default 5 min,
            # matching the option flatten deadline) since late-day is prime
            # 0DTE time; stocks keep the 30-minute research cutoff.
            cutoff=self.cfg.option_entry_cutoff_min*60 if s["asset"]=="option" else 1800
            if not hours or not hours[0]<=now<hours[1]-cutoff: reason="Outside research entry session"
        if reason: return reason,None
        if self.db.get(c,"position:"+symbol,{}).get("status")=="open": reason="Existing simulated position"
        # 0DTE option quotes routinely go 15-60s without an update on all but
        # the hottest strikes; options use a dedicated freshness age.
        quote_age=self.cfg.option_quote_max_age if s["asset"]=="option" else 5
        if not fresh(q,now,quote_age) or q['ts']>now: reason="Missing, stale, locked/invalid, or empty bid/ask quote"
        elif q["ts"]<signal["signal_time"]: reason="No quote after signal"
        elif q["ask"]-q["bid"]>max(s["tick"]*8,(q["ask"]+q["bid"])/2*(self.cfg.option_max_spread_pct if s["asset"]=="option" else .002)):
            reason="Spread exceeds simulation liquidity limit"
        risk=paper_risk.account(self.db,c,now,s["asset"],persist=True)
        if self.cfg.max_entries and risk["entries"]>=self.cfg.max_entries: reason="Configured simulated entry limit"
        if sum(p.get("status")=="open" and p.get("asset")==s["asset"] for p in self.db.prefix(c,"position:").values())>=3:
            reason="Portfolio cap: three simultaneous simulated positions"
        if not risk["ready"]: reason="Paper risk migration requires reconciliation"
        if reason:
            return reason,None
        try:
            prices=bracket(signal,q,s)
        except ValueError as error:
            return str(error),None
        price,distance=prices['entry'],prices['distance']
        per_unit=distance*s["multiplier"]+2*s["fee"]+2*s["tick"]*s["multiplier"]
        if s["asset"]=="option":
            # Long-option risk is defined by the premium paid, not by a
            # stop-distance dollar cap. The legacy SHADOW_RISK_DOLLARS filter
            # is intentionally not applied to options; the 1-contract cap and
            # the spread/liquidity filters above remain the option controls.
            # Futures and stocks keep dollar-based sizing (prop drawdown).
            qty=min(s["max_qty"],int(q["ask_size"] if side=="long" else q["bid_size"]))
            if qty<1 or (side=="long" and price-distance<=0):
                return "No size available or stop invalid",None
        else:
            qty=min(s["max_qty"],int(self.cfg.risk/per_unit),int(q["ask_size"] if side=="long" else q["bid_size"]))
            if qty<1 or (side=="long" and price-distance<=0):
                return "One unit exceeds risk or stop invalid",None
        flatten=futures_session(now)["flatten_at"] if s["asset"]=="future" else hours[1]-self.cfg.option_flatten_min*60
        return None,{"spec":s,"quote":q,"price":price,"distance":distance,"per_unit":per_unit,"qty":qty,"risk":risk,"flatten_at":flatten,
                     'observed_at':now,'stop':prices['stop'],'target':prices['target']}

    def observe_setup(self,c,signal,now,alerted=False,primary=False):
        """Record each hypothesis independently of account and notification gates."""
        # Scanner x TM A/B shadow (registration 2026-12-14): for a
        # covered stock setup, take the TM snapshot BEFORE the Arm A
        # trial is created so it can ride on A's record; the B arms
        # are created after A, from the same stamp. Fail-open: any
        # error here leaves stamp=None and A's path byte-identical.
        tm_stamp=None; tm_spec=None
        if getattr(self.cfg,'scanner_tm_ab',False):
            try:
                tm_spec=spec(signal['symbol'])
                if (tm_spec['asset']=='stock' and signal.get('track')!='swing'
                        and signal['symbol'] in scanner_tm_ab.COVERED):
                    tm_stamp=scanner_tm_ab.snapshot(self.db,c,signal['symbol'],signal['side'],now)
                else:
                    tm_spec=None
            except Exception:
                logging.getLogger('uvicorn.error').exception('scanner_tm_ab snapshot failed')
                tm_stamp=None; tm_spec=None
        trial=self.study.start(c,signal,now,spec(signal['symbol']),alerted=alerted,primary=primary,tm_stamp=tm_stamp)
        if tm_stamp is not None and trial:
            try:
                scanner_tm_ab.observe(self.db,c,self.study,signal,tm_spec,now,tm_stamp)
            except Exception:
                logging.getLogger('uvicorn.error').exception('scanner_tm_ab observe failed')
        if (spec(signal['symbol'])['asset']=='stock' and signal['symbol'] in self.cfg.watch_symbols
                and signal.get('track')!='swing'):
            stop=signal.get('invalidation')
            if stop is None and signal.get('stop_distance'):
                stop=signal['signal_price']-(1 if signal['side']=='long' else -1)*signal['stop_distance']
            signal={**signal,'invalidation':stop}
            if stop is not None:
                direction=1 if signal['side']=='long' else -1
                distance=(signal['signal_price']-stop)*direction
                if distance>0:
                    self.ideas.queue(c,{**signal,'stop':stop,
                        'target':signal['signal_price']+direction*2*distance,
                        'research_only':True,'notify_eligible':alerted and primary},now)
            key='pending_research_options:'+signal['id']
            if stop is not None and not self.db.get(c,key):
                # Selection window 30 minutes (2026-10-27, was 120s): the
                # funnel audit showed the 120s ticket passing ~0.3% of
                # signals, with fresh-quote timing the top killer. The
                # research selection may retry for 30 minutes; the alert
                # itself (option_setup_new) keeps its 120s freshness.
                pending_expires_at=now+1800
                self.db.put(c,key,dict(signal={**signal,'notify_eligible':alerted and primary},created_at=now,expires_at=pending_expires_at,
                    status='waiting',research_only=True))
                # Funnel fix 1C (2026-11-16): request the chain refresh
                # at CREATION, not only on a blocked audit in the final
                # 600s -- a snapshot pinned from before the signal can
                # never satisfy the post-signal rule, so the refresh
                # must already be in flight while the pending matures.
                # Inside the creation guard, so exactly one request is
                # written per pending. Same row/mechanism as the
                # audit-imminent write in Engine.options.
                chain=self.db.get(c,'chain:'+signal['symbol'],{})
                self.request_chain_refresh(c,signal['symbol'],now,pending_expires_at,
                    'pending_created',
                    now-chain['asof'] if chain.get('asof') is not None else None)
            from .weekday_candidates import capture
            capture(self.db,c,signal,now,trial)
        return trial

    def enter(self,c,signal,now,quiet=False):
        if not self.cfg.paper_trading and signal.get('track')=='swing':
            from .operating_mode import observe_daily_breakout
            trial=observe_daily_breakout(self.db,c,signal,now,self.clock)
            if not quiet: research_notice(self.db,c,signal,trial,now)
            return False
        trial_id=self.observe_setup(c,signal,now,alerted=True,primary=True)
        if not self.cfg.paper_trading:
            if not quiet:
                trial=c.execute(select(trials.c.payload).where(trials.c.id==trial_id)).scalar_one_or_none() if trial_id else None
                research_notice(self.db,c,signal,trial,now)
            return False
        if spec(signal["symbol"])["asset"]=="stock" and not self.cfg.stock_paper_trades:
            skip_reason="Stock paper entries disabled (options and futures only)"
            skipped={**signal,"status":"skipped","reason":skip_reason}
            if quiet:
                self.db.append(c,'paper_decision','engine',signal["symbol"],now,skipped,'skip:'+signal["id"])
            else:
                self.alert(c,signal["symbol"],skipped,"skip:"+signal["id"])
            return False
        reason,plan=self.entry_check(c,signal,now)
        symbol,side=signal["symbol"],signal["side"]
        if reason:
            if quiet:
                self.db.append(c,'paper_decision','engine',symbol,now,{**signal,'status':'skipped','reason':reason},'skip:'+signal['id'])
            else:
                self.alert(c,symbol,{**signal,"status":"skipped","reason":reason},"skip:"+signal["id"])
            return False
        s,q,price,distance,per_unit,qty,risk=(plan[k] for k in ("spec","quote","price","distance","per_unit","qty","risk"))
        now=plan['observed_at']
        direction=1 if side=="long" else -1
        if s["asset"]=="option":
            # A long option's worst case is the premium paid, not the modeled
            # stop distance: R accounting uses premium + round-trip fees so a
            # full premium loss reads as exactly -1R.
            initial_risk=price*s["multiplier"]*qty+2*s["fee"]*qty
            risk_basis="premium_paid"
        else:
            initial_risk=per_unit*qty
            risk_basis="stop_distance"
        trade={**signal,**s,"status":"open","entry":price,"entered_at":now,"entry_quote_ts":q["ts"],
            # Stage 1 (2026-11-01): fills carry the consulted quote's
            # bid/ask/ts/source and computed age, not just blocks.
            "entry_quote":{"bid":q.get("bid"),"ask":q.get("ask"),"ts":q.get("ts"),
                "source":q.get("source"),"age_s":round(now-q["ts"],3) if q.get("ts") is not None else None},
            "stop":plan['stop'],"target":plan['target'],"qty":qty,"initial_risk":initial_risk,
            "risk_basis":risk_basis,"fill_model":FILL_DESCRIPTION,"fill_version":FILL_VERSION,
            "last_quote_ts":q["ts"],"last_bar_checked":signal["signal_time"]-60,
            "risk_day":risk_day(now),"risk_policy":paper_risk.VERSION,
            "paper_portfolio":paper_risk.portfolio(s["asset"]),"flatten_at":plan["flatten_at"]}
        if s["asset"]=="future":
            # GEX context stamp (Build #2): evidence only, never a gate.
            try:
                from . import tm_gex
                ctx=tm_gex.gex_ctx(self.db,c,symbol,price,s["tick"],now)
                if ctx is not None: trade["gex_ctx"]=ctx
            except Exception:
                pass
        self.db.put(c,"position:"+symbol,trade)
        self.db.put(c,"trade:"+signal["id"],trade)
        risk["entries"]+=1
        self.db.put(c,paper_risk.key(now,s["asset"]),risk)
        if quiet:
            self.db.append(c,'paper_decision','engine',symbol,now,{**trade,'status':'entered'},'entry:'+signal['id'])
        else:
            self.alert(c,symbol,{**trade,"status":"entered"},"entry:"+signal["id"])
        return True

    def exits(self,c,now):
        positions=self.db.prefix(c,"position:")
        for key,p in positions.items():
            if p.get("status")!="open": continue
            q=self.db.get(c,"quote:"+p["symbol"])
            if q is None and p.get("asset")=="future":
                # Futures quotes land under dated-contract keys
                # (quote:MNQZ25@<iid>) while positions are stored under the
                # alias form (MNQ.c.0). Resolve so exit management sees them.
                from .ict_common import resolve_quote_key
                resolved=resolve_quote_key(self.db,c,p["symbol"])
                if resolved:
                    q=self.db.get(c,"quote:"+resolved)
            if self.clock:
                now=self.clock()
            hours=session(day(now))
            deadline=p.get("flatten_at",hours[1]-self.cfg.option_flatten_min*60 if hours else None)
            # Prop-firm rule: flat at end of trading day, never held between
            # sessions or over the weekend. Time-based; fires even when quotes
            # have gone stale (e.g. after the close). Exit at the last mark.
            # Also flattens any open futures position while the market is
            # closed (outside the intraday halt), so a missed deadline can
            # never carry a position into the next session.
            flatten_due = p.get("track")!="swing" and deadline and now>=deadline
            if not flatten_due and p.get("asset")=="future":
                s=futures_session(now,p["symbol"])
                if not s["is_open"] and not (s["halt_start"]<=now<s["halt_end"]):
                    flatten_due=True
            if flatten_due:
                price=p.get("mark",p["entry"])
                long=p["side"]=="long"
                pnl=(price-p["entry"])*(1 if long else -1)*p["qty"]*p["multiplier"]-2*p["fee"]*p["qty"]
                p.update(status="closed",exit=price,exited_at=now,exit_reason="session_flatten",
                         pnl=pnl,unrealized=pnl,mark=price)
                if p.get("asset")=="future":
                    # GEX context stamp at exit (Build #2): evidence only.
                    try:
                        from . import tm_gex
                        ctx=tm_gex.gex_ctx(self.db,c,p["symbol"],price,p["tick"],now)
                        if ctx is not None: p["gex_ctx_exit"]=ctx
                    except Exception:
                        pass
                risk=paper_risk.account(self.db,c,now,p["asset"],persist=True)
                risk["realized"]+=p["pnl"]
                self.db.put(c,paper_risk.key(now,p["asset"]),risk)
                p.update(exit_risk_policy=paper_risk.VERSION,exit_risk_day=risk_day(now),
                         exit_paper_portfolio=paper_risk.portfolio(p["asset"]))
                self.alert(c,p["symbol"],p,"exit:"+p["id"])
                self.db.put(c,key,p)
                self.db.put(c,"trade:"+p["id"],p)
                # ICT exit alert
                if p["id"].startswith("ict-"):
                    try:
                        from . import ict_push
                        ict_push.maybe_queue_exit(self.db, c, self.cfg, p)
                    except Exception:
                        pass
                    # TradersPost flatten (2026-10-14): send close signal so
                    # live TradersPost positions flatten at 15:45 CT, matching
                    # paper. Only send once per ticker per flatten (the T1 leg
                    # triggers it; T2/Trail legs will find no open TradersPost
                    # position and the close is a no-op).
                    # Use leg suffix to dedupe: only T1 sends the close.
                    # Audit #4: queue the close in this transaction — the
                    # POST is dispatched after the tick commits, never
                    # from inside it. ref (the position id) is the close's
                    # send-once identity.
                    # 2026-10-25: gated on traderspost_sent, same as the
                    # exits() close below — this branch previously queued a
                    # close for ANY -t1 position, including ones never sent
                    # (duplicate/hedging skips, and now paper-only detectors
                    # golden_zone/rumers_box). A never-sent position must
                    # never emit a broker close.
                    if p["id"].endswith("-t1") and p.get("traderspost_sent"):
                        try:
                            from . import traderspost
                            traderspost.queue_close_signal(self.db, c, p["symbol"], ref=p["id"])
                        except Exception:
                            pass
                continue
            # Per-symbol freshness: quote arrival gaps vary by liquidity.
            # MNQ/MES tick every ~0.5s; SIL/YM can go 2-4s between quotes.
            # Thresholds set at ~10x normal max gap (freshness) and ~30x (alert).
            sym_root = p["symbol"].split('.')[0]
            if sym_root in ('MNQ', 'MES', 'ES', 'NQ'):
                fresh_age, alert_age = 10, 30
            elif sym_root in ('SIL', 'SI', 'YM'):
                fresh_age, alert_age = 20, 60
            else:  # MGC, MCL, GC, CL, MYM, etc.
                fresh_age, alert_age = 15, 45
            if not fresh(q,now,age=fresh_age) or q['ts']>now or q["ts"]<=p["last_quote_ts"]:
                if now-p.get("last_quote_ts",now)>alert_age:
                    # Diagnose for the alert: is the quote stream missing
                    # entirely, or just stale? Drives very different fixes.
                    if q is None:
                        quote_state = "no quote stream"
                    elif q.get("ts") is None:
                        quote_state = "quote has no timestamp"
                    else:
                        age = now - q["ts"]
                        quote_state = "quote %.1fs old" % age if age >= 0 else "quote from the future"
                    # This position flew blind: stops/targets could not be
                    # verified. Mark it so the eventual exit is never counted
                    # as a strategy win or loss.
                    if not p.get("data_gap"):
                        p["data_gap"] = True
                        p["data_gap_since"] = now
                        self.db.put(c, key, p)
                    self.alert(c,p["symbol"],{**alert_context(p),"status":"management_blocked","trade_id":p["id"],
                        "reason":"No fresh exit quote; position remains unresolved",
                        "quote_state": quote_state,
                        "entry":p.get("entry"),"stop":p.get("stop"),"target":p.get("target"),
                        "qty":p.get("qty",1)},"stale:"+p["id"]+":"+str(int(now//300)))
                continue
            price=fill(q,p["side"],p["tick"],False)
            long=p["side"]=="long"
            trigger=(q['bid'] if long else q['ask']) if p.get('fill_version')==FILL_VERSION else price
            # stop=None: bracket-less horizon trades (Claude survivors
            # S1/S3, 2026-10-28) exit on their flatten_at only. Every
            # pre-existing record carries a numeric stop, so the guard
            # is inert for them.
            # Safety-stop overlay (2026-11-04): a horizon position's
            # record also carries safety_stop — the broker-resting
            # disaster stop its LIVE entry was sent with (survivors
            # stamps it at booking). For a live-sent position
            # (traderspost_sent set by dispatch), evaluate it exactly
            # like a booked stop below, so a broker-side safety fill
            # is detected — and the fail-closed close send fires —
            # the same way a bracket stop fill is. Gated on
            # traderspost_sent: a paper-only booking carries the
            # field too but must never exit on it; its construction
            # is the frozen stop-less horizon.
            stop_level=p.get("stop")
            safety_active=False
            if stop_level is None and p.get("traderspost_sent") \
                    and p.get("safety_stop") is not None:
                stop_level=p["safety_stop"]
                safety_active=True
            stopped=(trigger<=stop_level if long else trigger>=stop_level) if stop_level is not None else False
            # A position with no fixed target (target None) never
            # target-exits in this loop; it exits on its stop or the
            # session flatten. (The 2/2/1 trailer legs this comment used
            # to describe were removed 2026-10-18 — single 2-contract leg.)
            tgt = p.get("target")
            target = (trigger>=tgt if long else trigger<=tgt) if tgt is not None else False
            reason="stop" if stopped else "target" if target else None
            if p.get('underlying_invalidation') is not None:
                underlying=self.db.get(c,'quote:'+p['underlying'])
                if fresh(underlying,now):
                    invalidated=(underlying['bid']<=p['underlying_invalidation'] if p.get('underlying_side')=='long'
                                 else underlying['ask']>=p['underlying_invalidation'])
                    if invalidated: reason=reason or 'underlying_invalidation'
            bars=self.db.recent(c,"bar",p["symbol"],limit=120,since=p["last_bar_checked"])
            for b in sorted(bars,key=lambda b:b["ts"]):
                if b["ts"]<=p["last_bar_checked"] or b["ts"]<p["entered_at"] or b["ts"]+60>now: continue
                p["last_bar_checked"]=b["ts"]
                payload=b["payload"]
                stop_crossed=(payload["l"]<=stop_level if long else payload["h"]>=stop_level) if stop_level is not None else False
                target_touched=(payload["h"]>=tgt if long else payload["l"]<=tgt) if tgt is not None else False
                if stop_crossed:
                    # A bar touching both levels is ambiguous intrabar; the
                    # stop wins by conservative convention.
                    reason="stop_detected_in_bar"
                    price=min(price,stop_level-p["tick"]) if long else max(price,stop_level+p["tick"])
                    break
                if target_touched:
                    # First touch in chronological bar order wins: a target
                    # touched in a completed bar fills before any later quote
                    # or bar can stop the position out.
                    reason="target_detected_in_bar"
                    price=max(price,p["target"]) if long else min(price,p["target"])
                    break
            if p.get('fill_version')==FILL_VERSION and reason and reason not in ('stop_detected_in_bar','target_detected_in_bar'):
                price=exit_price(p,q,reason)
            p["last_quote_ts"]=q["ts"]
            p["mark"]=price
            p["unrealized"]=(price-p["entry"])*(1 if long else -1)*p["qty"]*p["multiplier"]-2*p["fee"]*p["qty"]
            if reason:
                if safety_active and reason in ("stop","stop_detected_in_bar"):
                    # The close was driven by the broker-resting
                    # safety stop, not a booked strategy stop — the
                    # record says so, for the 50-fill review.
                    p["safety_stop_hit"]=True
                p.update(status="closed",exit=price,exited_at=now,exit_reason=reason,pnl=p["unrealized"])
                if p.get("asset")=="future":
                    # GEX context stamp at exit (Build #2): evidence only.
                    try:
                        from . import tm_gex
                        ctx=tm_gex.gex_ctx(self.db,c,p["symbol"],price,p["tick"],now)
                        if ctx is not None: p["gex_ctx_exit"]=ctx
                    except Exception:
                        pass
                risk=paper_risk.account(self.db,c,now,p["asset"],persist=True)
                risk["realized"]+=p["pnl"]
                self.db.put(c,paper_risk.key(now,p["asset"]),risk)
                p.update(exit_risk_policy=paper_risk.VERSION,exit_risk_day=risk_day(now),
                         exit_paper_portfolio=paper_risk.portfolio(p["asset"]))
                self.alert(c,p["symbol"],p,"exit:"+p["id"])
                # Variant B progressive stops (Josh 2026-10-08):
                # T1 (1R) hit → T2 and runner stops → breakeven
                # T2 (2R) hit → runner stop → 1R profit (ratchet up only)
                # NOTE: mutate the loop's `positions` snapshot objects, not a
                # fresh db.get copy. The loop's bottom put() persists the
                # snapshot object, so updates to a detached copy are clobbered
                # when this tick later reaches that key. The immediate db.put
                # covers the case where that key already ran earlier this tick.
                if reason in ("target", "target_detected_in_bar"):
                    try:
                        leg = p.get("leg")
                        entry = p.get("entry")
                        side_long = p.get("side") == "long"
                        if leg == "t1":
                            # Move T2 to breakeven
                            t2_key = key.replace(":t1", ":t2") if key.endswith(":t1") else None
                            if t2_key:
                                t2 = positions.get(t2_key) or self.db.get(c, t2_key)
                                if t2 and t2.get("status") == "open":
                                    t2["stop"] = t2["entry"]
                                    t2["breakeven_moved"] = True
                                    t2["breakeven_at"] = now
                                    t2["breakeven_reason"] = "t1_target_hit"
                                    self.db.put(c, t2_key, t2)
                                    self.db.put(c, "trade:"+t2["id"], t2)
                            # Ensure runner stop is at least breakeven
                            trail_key = key.replace(":t1", ":trail") if key.endswith(":t1") else None
                            if trail_key:
                                tr = positions.get(trail_key) or self.db.get(c, trail_key)
                                if tr and tr.get("status") == "open":
                                    be = tr["entry"]
                                    cur = tr.get("stop")
                                    # Only ratchet up (for long: stop up; for short: stop down)
                                    if side_long and (cur is None or cur < be):
                                        tr["stop"] = be
                                    elif not side_long and (cur is None or cur > be):
                                        tr["stop"] = be
                                    self.db.put(c, trail_key, tr)
                                    self.db.put(c, "trade:"+tr["id"], tr)
                        elif leg == "t2":
                            # Move runner stop to 1R profit (ratchet up only)
                            trail_key = key.replace(":t2", ":trail") if key.endswith(":t2") else None
                            if trail_key:
                                tr = positions.get(trail_key) or self.db.get(c, trail_key)
                                if tr and tr.get("status") == "open":
                                    # 1R profit level, derived from the t2 leg's own
                                    # target (the 2R level): t2["stop"] is already at
                                    # breakeven by now (moved on the t1 hit), so it
                                    # cannot be used to recover the original risk.
                                    # Using it made this step a silent no-op.
                                    t2_target = p.get("target")
                                    if t2_target is not None and entry is not None:
                                        one_r = entry + (t2_target - entry) / 2.0
                                        cur = tr.get("stop")
                                        if side_long and (cur is None or cur < one_r):
                                            tr["stop"] = one_r
                                            tr["locked_1r"] = True
                                        elif not side_long and (cur is None or cur > one_r):
                                            tr["stop"] = one_r
                                            tr["locked_1r"] = True
                                        self.db.put(c, trail_key, tr)
                                        self.db.put(c, "trade:"+tr["id"], tr)
                    except Exception:
                        pass
            self.db.put(c,key,p)
            self.db.put(c,"trade:"+p["id"],p)
            # ICT exit alert (target/stop)
            if p.get("status") == "closed" and p["id"].startswith("ict-"):
                try:
                    from . import ict_push
                    ict_push.maybe_queue_exit(self.db, c, self.cfg, p)
                except Exception:
                    pass
            # Fail-closed TradersPost stop protection (Josh 2026-10-20):
            # when a live-sent ICT trade stops out in paper, fire the
            # TradersPost exit for the ticker even though the broker
            # bracket stop should already have closed it. A bracket stop
            # can be REJECTED at the broker when the live fill slips to
            # or past the stop price (2026-10-20 07:06 CT: MNQ fill
            # 29511.25 vs stop 29512.75 — stop leg rejected, live
            # position left naked while paper stopped out). TradersPost
            # 'exit' on an already-flat ticker is a no-op, so this costs
            # nothing when the bracket worked and closes a naked
            # position seconds after the cross when it did not.
            # Audit #4: the exit is QUEUED here (inside the tick
            # transaction) and POSTed by tick-end dispatch after commit;
            # ref (the position id) makes it send-once.
            #
            # 2026-10-23: extended from stop-only to EVERY paper close of a
            # live-sent position (target, target_detected_in_bar,
            # underlying_invalidation, ...). The live bracket's take-profit
            # is priced off the signal reference, not the actual fill
            # (2026-10-20 17:20 CT MCL: TP above fill), so a paper target
            # hit does not imply the live TP filled. Without this, paper
            # closes and frees the symbol while the live position persists,
            # and the next signal stacks on top of it. 'exit' on a flat
            # ticker is a no-op at TradersPost, so the extra send is free.
            if p.get("status") == "closed" and p["id"].startswith("ict-") \
                    and p["id"].endswith("-t1") \
                    and p.get("traderspost_sent"):
                try:
                    from . import traderspost
                    traderspost.queue_close_signal(self.db, c, p["symbol"], ref=p["id"])
                except Exception:
                    pass

    def request_chain_refresh(self,c,symbol,now,expires_at,reason,chain_age_seconds=None):
        """Write the chain-refresh rendezvous row for a symbol.

        One row per symbol by key; the pending chain lane serves
        outstanding requests first (providers.Collectors.chains) and
        _chain_one deletes the row when its fetch lands. The row never
        outlives the pending it serves and is capped by
        CHAIN_REFRESH_REQUEST_TTL_S. Writers: Engine.options
        (audit-imminent block) and Engine.observe_setup (pending
        creation, funnel fix 1C)."""
        self.db.put(c,'chain_refresh_request:'+symbol,{
            'symbol':symbol,'priority':100,'at':now,'reason':reason,
            'chain_age_seconds':chain_age_seconds,
            'expires_at':min(expires_at,now+CHAIN_REFRESH_REQUEST_TTL_S)})

    def options(self,c,signal,now,quiet=False,diagnostics=None,research_only=False,pending_expires_at=None):
        research_only = research_only or not self.cfg.paper_trading
        chain=self.db.get(c,"chain:"+signal["symbol"],{})
        now=self.clock() if self.clock else now
        audit=diagnostics if diagnostics is not None else {}
        audit.update(version='0dte-selection-v3',at=now,status='blocked',reason=None,
            chain_age_seconds=now-chain['asof'] if chain.get('asof') is not None else None,
            chain_source=chain.get('source'),chain_complete=chain.get('complete'),
            eligible_contracts=0,checked_contracts=0,rejections=[],
            max_dte=self.cfg.option_0dte_max_dte)
        if now-chain.get("asof",0)>CHAIN_MAX_AGE_SECONDS:
            audit['reason']='No recent options chain'
            # Rendezvous (2026-11-05; audit-imminence restored
            # 2026-11-12): leave a refresh request the pending chain
            # lane serves ahead of its stalest-first order -- but only
            # when this pending's audit is imminent, i.e. its
            # selection window closes within CHAIN_REFRESH_IMMINENT_S
            # (see the constants block). The Nov 5 version wrote on
            # every block; with ~140 names blocking near-continuously
            # the outstanding set was the whole waiting universe and
            # service was indistinguishable from chance (2026-11-12
            # diagnosis). A state row only; the Engine tick never
            # blocks on HTTP. Consumed by the lane on service; expires
            # with the pending, capped by CHAIN_REFRESH_REQUEST_TTL_S.
            window_expires_at=pending_expires_at if pending_expires_at is not None else signal.get('expires_at')
            remaining=(window_expires_at-now) if window_expires_at else None
            audit['refresh_requested']=False
            if remaining is not None and 0<remaining<=CHAIN_REFRESH_IMMINENT_S:
                self.request_chain_refresh(c,signal["symbol"],now,window_expires_at,
                    'selection_chain_stale',audit.get('chain_age_seconds'))
                audit['refresh_requested']=True
            if not quiet:
                self.alert(c,signal["symbol"],{**alert_context(signal),"status":"options_skipped","reason":"No recent options chain",
                    "parent_signal":signal["id"]},"option-skip:"+signal["id"])
            return False
        kind="call" if signal["side"]=="long" else "put"
        today=day(now)
        # Swings use 7-21 DTE (not 0DTE). 0DTE uses cfg.option_0dte_max_dte.
        if signal.get('strategy','').startswith('swing-'):
            max_dte = 21  # Swing options: up to 21 DTE
            min_dte = 7   # At least 7 DTE to allow time for move
        else:
            max_dte = self.cfg.option_0dte_max_dte
            min_dte = 0
        def eligible(o):
            # Same-day plus weekly expiries: names without daily expirations (e.g. MU)
            # still get 0DTE-style coverage on their nearest weekly.
            if o.get("type")!=kind or o.get("multiplier")!=100: return False
            try: dte=(date.fromisoformat(str(o.get("expiry")))-date.fromisoformat(today)).days
            except (ValueError,TypeError): return False
            return min_dte<=dte<=max_dte
        opts=[o for o in chain.get("contracts",[]) if eligible(o)]
        # Nearest expiry first (most gamma for 0DTE-style moves), then closest strike.
        opts.sort(key=lambda o:(str(o.get("expiry")),abs(o["strike"]-signal["signal_price"])))
        audit['eligible_contracts']=len(opts)
        audit['contracts_truncated']=len(opts)>AUDIT_CONTRACT_WALK
        rejected=audit['rejections']
        for o in opts[:AUDIT_CONTRACT_WALK]:
            q=audit_quote(chain,o,self.db.get(c,"quote:"+o["symbol"]))
            checked_at=self.clock() if self.clock else now
            audit['checked_contracts']+=1
            pinned=bool(q) and q.get('quote_origin')=='chain_snapshot'
            quote_source=q.get('source') if q else None
            if pinned:
                quote_source=(quote_source or 'chain')+':snapshot'
            # Rejection instrumentation (2026-11-12): every rejection
            # carries the premium and, for a pinned quote, its age at
            # snapshot capture alongside the wall-clock age and source
            # -- the 2026-11-12 diagnosis could not measure how far
            # the G1 rejections sat above the cap because the events
            # trimmed exactly these values.
            premium=q.get('ask') if q else (o.get('quote') or {}).get('ask')
            if not isinstance(premium,(int,float)): premium=None
            spread=(round(q['ask']-q['bid'],4) if q and isinstance(q.get('ask'),(int,float))
                and isinstance(q.get('bid'),(int,float)) else None)
            evidence=dict(symbol=o['symbol'],checked_at=checked_at,quote_source=quote_source,
                quote_age_seconds=checked_at-q['ts'] if q and q.get('ts') is not None else None,
                quote_capture_age_seconds=(q['snapshot_asof']-q['ts']) if pinned and q.get('ts') is not None else None,
                premium=premium,spread=spread)
            if audit_fresh(q,checked_at,self.cfg.option_quote_max_age):
                option_signal={**signal,"id":identity(signal["id"],o["symbol"]),"symbol":o["symbol"],
                    "underlying":signal["symbol"],"underlying_side":signal['side'],
                    "underlying_invalidation":signal.get('invalidation'),
                    "strategy":"0dte-"+signal['strategy'] if signal.get('strategy','').startswith('compass-scanner') else "0dte-underlying-orb-v2","side":"long",
                    "stop_distance":max(.05,q["ask"]*.3)}
                if research_only:
                    # A paper balance, position, contract size or entry cap is never
                    # consulted when selecting an independent observation.
                    # The signal-recency guard judges the OBSERVATION
                    # time: for a pinned quote that is the snapshot's
                    # asof (exactly what the pre-2026-11-12 ts stamp
                    # carried), not the vendor print inside it.
                    observed_ts=q.get('snapshot_asof') if pinned else q['ts']
                    if observed_ts<signal['signal_time'] or observed_ts>checked_at:
                        rejected.append({**evidence,'reason':'Fresh quote after signal required'})
                        continue
                    try:
                        bracket(option_signal,q,spec(o['symbol']))
                    except ValueError as error:
                        rejected.append({**evidence,'reason':str(error)})
                        continue
                    # Whole-list book gates (respec 2026-11-01, section
                    # 7): scanner-family candidates must clear G2-G3
                    # (spread, movement eligibility) before publication
                    # — the same gate set zero_dte_paper re-evaluates
                    # at booking on the fresh quote. (G1, the $0.90
                    # premium cap, was removed 2026-11-12 at Josh's
                    # decision: premium is his manual call on a
                    # published setup, recorded in the rejection /
                    # selection evidence but never an eligibility
                    # rejection.) A failure rejects this contract with
                    # the respec's reason token; no alert is published
                    # for it, so a gated-out candidate leaves rejection
                    # evidence in this audit (and the diagnostic
                    # events), never a booking or a shadow record.
                    # Non-scanner research signals are untouched.
                    selection_quote=None
                    try:
                        from . import scanner_shadow as _shadow
                        book_family=_shadow.alert_family(signal)
                    except Exception:
                        book_family=None
                    if book_family is not None:
                        from . import odte_book as _book
                        gate_ok,gate_why,_gate_det=_book.evaluate_candidate(
                            self.db,c,signal['symbol'],q,
                            signal.get('signal_price'),checked_at)
                        if not gate_ok:
                            rejected.append({**evidence,'reason':gate_why,
                                'spread':_gate_det.get('spread'),
                                'range20':_gate_det.get('range20'),
                                'ask_spot_ratio':_gate_det.get('ask_spot_ratio')})
                            continue
                        selection_quote=_book.quote_evidence(q,checked_at)
                    eligible=signal.get('notify_eligible',False)
                    trial=self.study.start(c,option_signal,checked_at,spec(o['symbol']),alerted=eligible,primary=eligible)
                    if trial:
                        saved=c.execute(select(trials.c.payload).where(trials.c.id==trial)).scalar_one()
                        if saved['status']=='excluded':
                            rejected.append({**evidence,'reason':saved.get('reason') or 'Unmeasurable research observation'})
                            continue
                        if eligible:
                            # Compass evidence snapshot (audit #8): rendered
                            # into the Discord alert by alert_ownership and
                            # mirrored onto the paper trade at booking time
                            # (zero_dte_paper rebuilds it fresh at entry).
                            try:
                                from .entry_evidence import build as _entry_evidence
                                evidence_snapshot=_entry_evidence(self.db,c,signal['symbol'],checked_at,
                                    price=signal.get('signal_price'))
                            except Exception:
                                evidence_snapshot=None
                            # Publication metadata required for zero_dte_paper._open_scanner
                            # to find this alert (filters on publication.category == "options_0dte").
                            # Without it, scanner observations never become paper trades.
                            self.db.append(c,'alert','setup_study',o['symbol'],checked_at,
                                {**saved,'status':'option_setup_new','last_quote':q,
                                 'selection_quote':selection_quote,
                                 'expires_at':checked_at+120,'underlying_invalidation':signal.get('invalidation'),
                                 'evidence_snapshot':evidence_snapshot,
                                 'publication': {
                                     'category': 'options_0dte',
                                     'contract': {
                                         'symbol': o['symbol'],
                                         'underlying': signal['symbol'],
                                         'strike': o.get('strike'),
                                         'type': o.get('type'),
                                         'expiry': o.get('expiry'),
                                     },
                                     'status': 'option_setup_new',
                                 }},
                                'option-setup-entry:'+trial)
                        # published records whether the option_setup_new
                        # append above actually happened (it runs iff
                        # eligible, and reaching this line means it did):
                        # diagnostics only (2026-12-22 funnel success-path
                        # recording), read by the mirrored selection events.
                        audit.update(status='observed',reason='Independent 0DTE observation recorded',
                            selected_contract=o['symbol'],selected_quote_evidence=evidence,setup_trial_id=trial,
                            published=bool(eligible))
                        return True
                    rejected.append({**evidence,'reason':'Independent study disabled'})
                    continue
                reason,_=self.entry_check(c,option_signal,checked_at)
                if reason:
                    rejected.append({**evidence,"reason":reason})
                    continue
                if self.enter(c,{**option_signal,"selection_rejections":rejected},checked_at):
                    audit.update(status='entered',reason='Eligible contract entered',selected_contract=o['symbol'],
                        selected_quote_evidence=evidence)
                    return True
                rejected.append({**evidence,'reason':'Entry recheck declined; see saved skip event'})
            else: rejected.append({**evidence,"reason":"Missing or invalid fresh quote"})
        reasons=list(dict.fromkeys(r['reason'] for r in rejected))
        audit['reason']='No eligible listed '+kind+' contract within '+str(max_dte)+' DTE' if not opts else '; '.join(reasons)
        if not quiet:
            self.alert(c,signal["symbol"],{**alert_context(signal),"status":"options_skipped","reason":"No eligible 0DTE contract passes quote, spread and risk checks","rejections":rejected,
                "parent_signal":signal["id"]},"option-skip:"+signal["id"])
        return False

    def swings(self,c,now):
        """Options swings: pullback after 20-day breakout.

        Changed 2026-10-17: Was stock breakout (blocked by options-only rule).
        Now generates options signals: detect breakout, wait for pullback to
        breakout level or 20 SMA, then buy CALL (bullish) or PUT (bearish)
        with 14 DTE. Uses options() to find contract and create alert.

        Changed 2026-10-29 (code-health rider): only the LATEST completed
        daily bar may act as the pullback bar, and at most one signal fires
        per symbol per tick. Before this, a pullback bar up to 5 days old
        fired with its stale close as signal_price (and as the stop-distance
        basis) even after price had moved away, and multiple breakout bars
        could each fire in one tick.
        """
        hours=session(day(now))
        if not hours or not hours[0]<=now<hours[1]-1800: return
        for symbol in self.cfg.stocks:
            raw=self.db.recent(c,"daily",symbol,limit=150)
            unique={day(r["ts"]):r for r in reversed(raw) if day(r["ts"])<day(now)}
            rows=sorted(unique.values(),key=lambda r:r["ts"])
            if len(rows)<22: continue
            # Look for breakout in last 5 days
            for i in range(len(rows)-5, len(rows)):
                if i < 20: continue  # Need 20 prior bars for breakout check
                breakout_bar = rows[i]
                prior = rows[i-20:i]
                breakout_high = max(b["payload"]["h"] for b in prior)
                breakout_low = min(b["payload"]["l"] for b in prior)
                # Bullish breakout: close above 20-day high
                is_bullish = breakout_bar["payload"]["c"] > breakout_high
                # Bearish breakdown: close below 20-day low
                is_bearish = breakout_bar["payload"]["c"] < breakout_low
                if not (is_bullish or is_bearish):
                    continue
                # Check for a pullback on the latest completed bar only:
                # an older pullback bar's close is a stale signal price.
                fired = False
                for j in range(i+1, len(rows)):
                    if j < len(rows)-1:
                        continue
                    pullback_bar = rows[j]
                    current_price = pullback_bar["payload"]["c"]
                    # 20 SMA of the closes before bar j (this was mislabeled
                    # "EMA" in code; it has always been a simple mean — docs
                    # corrected 2026-10-27).
                    sma20 = sum(r["payload"]["c"] for r in rows[max(0,j-20):j]) / min(20, j)
                    # Pullback to breakout level (within 1%) or to 20 SMA (within 1%)
                    if is_bullish:
                        breakout_level = breakout_high
                        pulled_back = abs(current_price - breakout_level) / breakout_level < 0.01 or \
                                     abs(current_price - sma20) / sma20 < 0.01
                        side = "long"
                        kind = "call"
                    else:
                        breakout_level = breakout_low
                        pulled_back = abs(current_price - breakout_level) / breakout_level < 0.01 or \
                                     abs(current_price - sma20) / sma20 < 0.01
                        side = "short"
                        kind = "put"
                    if not pulled_back:
                        continue
                    sid = identity("swing-options-v1", symbol, pullback_bar["ts"], side)
                    if self.db.get(c, "seen:"+sid):
                        continue
                    if now - pullback_bar["ts"] > 5*86400:
                        continue
                    if self.cfg.paper_trading and not fresh(self.db.get(c, "quote:"+symbol), now):
                        continue
                    signal = {
                        "id": sid, "strategy": "swing-options-v1", "symbol": symbol,
                        "side": side, "signal_time": pullback_bar["ts"],
                        "decided_at": now, "signal_price": current_price,
                        "track": "swing", "status": "candidate",
                        "stop_distance": max(abs(current_price - breakout_level) * 0.5, 0.1),
                        "reason": f"Pullback after 20-day {'breakout' if is_bullish else 'breakdown'}",
                        "bar_event": pullback_bar["id"],
                        "daily": {"through": day(pullback_bar['ts']), "close": current_price},
                        "swing_breakout_level": breakout_level,
                        "swing_breakout_date": day(breakout_bar["ts"]),
                    }
                    # Use options() to find contract and create alert (not enter() which blocks stocks)
                    self.options(c, signal, now)
                    self.db.put(c, "seen:"+sid, {"at": now})
                    fired = True
                    break
                if fired:
                    # One swing signal per symbol per tick, however many
                    # breakout bars in the lookback matched the same bar.
                    break


    def _pre_ict_unit(self,name,now,fn):
        """Run one pre-ICT scan in its OWN transaction with its own
        failure boundary; returns fn's result, or None when the unit
        failed. The unit's writes roll back alone; the failure is
        logged and recorded in health:pre_ict_<name>_error plus the
        aggregate health:pre_ict_error row (both full Store.health
        shape). A lost lease is NOT contained — it aborts the tick,
        exactly as the other per-segment boundaries treat it."""
        try:
            with self.db.tx() as c:
                self._hold(c)
                return fn(c)
        except Engine.LeaseLost:
            raise
        except Exception as e:
            logging.getLogger('uvicorn.error').error(
                f'Pre-ICT scan {name} failed: {e}')
            try:
                self.db.health(f'pre_ict_{name}_error','error',str(e)[:300],
                               error=str(e)[:300],at=now,checked_at=now,
                               unit=name)
                self.db.health('pre_ict_error','error',str(e)[:300],
                               error=str(e)[:300],at=now,checked_at=now,
                               unit=name)
            except Exception:
                pass
            return None

    def _earnings_scan(self,c,now):
        # Earnings plays: post-earnings gap momentum (runs 9:45-10:30 AM CT)
        # Checks OPRA tickers for earnings gaps >3%, generates 0DTE signals
        try:
            from .earnings_play import scan_earnings_plays
            from .tradermatrix_intel import OPRA_TICKERS
            earnings_signals = scan_earnings_plays(self.db, c, self.cfg, now, list(OPRA_TICKERS))
            for sig in earnings_signals:
                # The publication contract must be the resolved listed
                # option (OCC symbol), never the bare underlying ticker:
                # zero_dte_paper books whatever symbol is here, and a stock
                # symbol produced a phantom stock-priced "option" trade.
                contract = sig.get('contract') or {}
                if not contract.get('symbol'):
                    logging.getLogger('uvicorn.error').warning(
                        f"Earnings play {sig['symbol']}: signal has no resolved contract, skipping alert")
                    continue
                # Create alert for 0DTE paper trading (same as scanner signals)
                # Uses publication.category = options_0dte so zero_dte_paper picks it up
                self.db.append(c, 'alert', 'setup_study', sig['symbol'], now, {
                    'strategy': 'earnings-play-v1',
                    'symbol': sig['symbol'],
                    'direction': sig['direction'],
                    'option_type': sig['option_type'],
                    'entry': sig['entry'],
                    'stop': sig['stop'],
                    'target': sig['target'],
                    'gap_pct': sig['gap_pct'],
                    'earnings_date': sig['earnings_date'],
                    'publication': {
                        'category': 'options_0dte',
                        'contract': {
                            'symbol': contract['symbol'],
                            'underlying': sig['symbol'],
                            'strike': contract.get('strike'),
                            'type': contract.get('type'),
                            'expiry': contract.get('expiry'),
                        },
                        'status': 'option_setup_new',
                    },
                }, f"earnings-{sig['symbol']}-{int(now)}")
        except Exception as e:
            # NOTE: Do NOT import logging here - it shadows module-level import
            logging.getLogger('uvicorn.error').warning(f"Earnings play scan failed: {e}")

    def _pre_ict_scans(self,now):
        """Pre-ICT tick scans (swings, earnings, scanner, magnet, tape,
        pulse, 0DTE, darkpool, IV rank, squeeze, gaps, breakouts, day
        board) — each scan in its OWN transaction with its own failure
        boundary (see _pre_ict_unit), in the original order and gating.

        2026-10-22 second-stage freeze: after the levels pass was
        isolated, these scans still shared one transaction with the
        ICT block, and on the strained production database their
        cumulative work crossed the transaction timeout on essentially
        every tick (deaths observed in scanner.retry_options' quote
        prefix scan and tape_confirmed's recents read). The ICT
        detectors — individually light KV readers — never got a turn
        for 35+ hours even though none of them ever crashed. tick()
        then ran this unit in its own transaction under try/except
        and proceeded to the ICT block in a fresh transaction whether
        or not this unit survived.

        2026-11-13 data hole: that single pre-ICT transaction was
        still all-or-nothing — on the strained database it crossed
        the transaction timeout on effectively every tick for ~5
        hours and every timeout rolled back ALL of the unit's writes
        (zero scanner opportunities / selection diagnostics committed
        07:57–12:47 CT) while separately-transacted segments kept
        recording. The timeout TERMINATES the connection, so no
        try/except inside the shared transaction can save the other
        scans: isolation has to be at transaction boundaries. Now a
        scan that times out loses only its own writes for this tick;
        the remaining scans still run and commit, and the failure is
        recorded per unit. Returns the summary dict the post-ICT
        health writes consume (a failed unit's summary is None)."""
        self._pre_ict_unit('swings',now,lambda c: self.swings(c,now))
        self._pre_ict_unit('earnings',now,lambda c: self._earnings_scan(c,now))
        if self.cfg.scanner:
            self._pre_ict_unit('scanner',now,lambda c: self.scanner.scan(c,now,self))
        else:
            self._pre_ict_unit('scanner',now,lambda c: self.scanner.retry_options(c,{k[6:]:q for k,q in self.db.prefix(c,'quote:').items()},now,self))
        magnet_summary = None
        if self.cfg.apex_magnet:
            from .apex_magnet import scan as apex_magnet_scan
            magnet_summary = self._pre_ict_unit('magnet',now,lambda c: apex_magnet_scan(self.db,c,self.cfg,now))
        tape_summary = None
        if self.cfg.tape_confirmed:
            from .tape_confirmed import scan as tape_confirmed_scan
            tape_summary = self._pre_ict_unit('tape',now,lambda c: tape_confirmed_scan(self.db,c,self.cfg,now))
        pulse_summary = None
        if self.cfg.flow_pulse:
            from .flow_pulse import scan as flow_pulse_scan
            pulse_summary = self._pre_ict_unit('pulse',now,lambda c: flow_pulse_scan(self.db,c,self.cfg,now))
        zero_dte_summary = None
        if getattr(self.cfg, 'zero_dte_paper', True):
            from .zero_dte_paper import scan as zero_dte_paper_scan
            zero_dte_summary = self._pre_ict_unit('zero_dte',now,lambda c: zero_dte_paper_scan(self.db,c,self.cfg,now))
        trend_day_summary = None
        if getattr(self.cfg, 'trend_day_watcher', False):
            from .trend_day import scan as trend_day_scan
            trend_day_summary = self._pre_ict_unit('trend_day',now,lambda c: trend_day_scan(self.db,c,self.cfg,now))
        iv_spread_summary = None
        if getattr(self.cfg, 'iv_spread_shadow', False):
            from .iv_spread import scan as iv_spread_scan
            iv_spread_summary = self._pre_ict_unit('iv_spread',now,lambda c: iv_spread_scan(self.db,c,self.cfg,now))
        predictive_zones_summary = None
        if getattr(self.cfg, 'predictive_zones', False):
            from .predictive_zones import scan as predictive_zones_scan
            predictive_zones_summary = self._pre_ict_unit('predictive_zones',now,lambda c: predictive_zones_scan(self.db,c,self.cfg,now))
        session_breakout_summary = None
        if getattr(self.cfg, 'session_breakout', False):
            from .session_breakout import scan as session_breakout_scan
            session_breakout_summary = self._pre_ict_unit('session_breakout',now,lambda c: session_breakout_scan(self.db,c,self.cfg,now))
        daily_spread_summary = None
        if getattr(self.cfg, 'daily_spread', False):
            from .daily_spread import scan as daily_spread_scan
            daily_spread_summary = self._pre_ict_unit('daily_spread',now,lambda c: daily_spread_scan(self.db,c,self.cfg,now))
        daily_spread_second_look_summary = None
        if getattr(self.cfg, 'daily_spread', False):
            from .daily_spread_second_look import scan as daily_spread_second_look_scan
            daily_spread_second_look_summary = self._pre_ict_unit('daily_spread_second_look',now,lambda c: daily_spread_second_look_scan(self.db,c,self.cfg,now))
        daily_spread_qqq_arm_summary = None
        if getattr(self.cfg, 'daily_spread', False):
            from .daily_spread_index_arms import scan_arm as daily_spread_qqq_arm_scan
            daily_spread_qqq_arm_summary = self._pre_ict_unit('daily_spread_qqq_arm',now,lambda c: daily_spread_qqq_arm_scan(self.db,c,self.cfg,now,'QQQ'))
        daily_spread_iwm_arm_summary = None
        if getattr(self.cfg, 'daily_spread', False):
            from .daily_spread_index_arms import scan_arm as daily_spread_iwm_arm_scan
            daily_spread_iwm_arm_summary = self._pre_ict_unit('daily_spread_iwm_arm',now,lambda c: daily_spread_iwm_arm_scan(self.db,c,self.cfg,now,'IWM'))
        daily_spread_lor3zz_arm_summary = None
        if getattr(self.cfg, 'daily_spread', False):
            from .daily_spread_lor3zz_arm import scan as daily_spread_lor3zz_arm_scan
            daily_spread_lor3zz_arm_summary = self._pre_ict_unit('daily_spread_lor3zz_arm',now,lambda c: daily_spread_lor3zz_arm_scan(self.db,c,self.cfg,now))
        darkpool_summary = None
        if self.cfg.darkpool:
            from .darkpool import scan as darkpool_scan
            darkpool_summary = self._pre_ict_unit('darkpool',now,lambda c: darkpool_scan(self.db,c,self.cfg,now))
        iv_rank_summary = None
        if self.cfg.iv_rank:
            from .iv_rank import scan as iv_rank_scan
            iv_rank_summary = self._pre_ict_unit('iv_rank',now,lambda c: iv_rank_scan(self.db,c,self.cfg,now))
        squeeze_summary = None
        if self.cfg.squeeze:
            from .squeeze import scan as squeeze_scan
            squeeze_summary = self._pre_ict_unit('squeeze',now,lambda c: squeeze_scan(self.db,c,self.cfg,now))
        gap_summary = None
        if self.cfg.gap_continuation:
            from .gap_continuation import scan as gap_continuation_scan
            gap_summary = self._pre_ict_unit('gaps',now,lambda c: gap_continuation_scan(self.db,c,self.cfg,now))
        breakout_summary = None
        if self.cfg.breakouts:
            from .breakouts import scan as breakouts_scan
            breakout_summary = self._pre_ict_unit('breakouts',now,lambda c: breakouts_scan(self.db,c,self.cfg,now))
        board_summary = None
        if self.cfg.day_trading_board:
            from .day_trading_board import scan as day_board_scan
            board_summary = self._pre_ict_unit('day_board',now,lambda c: day_board_scan(self.db,c,self.cfg,now))
        sweeps_summary = None
        if getattr(self.cfg, 'stock_sweeps', True):
            from .stock_sweeps import scan as stock_sweeps_scan
            sweeps_summary = self._pre_ict_unit('stock_sweeps',now,lambda c: stock_sweeps_scan(self.db,c,self.cfg,now))
        fsweep_summary = None
        if getattr(self.cfg, 'futures_sweep', True):
            from .futures_sweep import scan as futures_sweep_scan
            fsweep_summary = self._pre_ict_unit('futures_sweep',now,lambda c: futures_sweep_scan(self.db,c,self.cfg,now))
        fsweep_on_summary = None
        if getattr(self.cfg, 'futures_sweep_overnight_enabled', False):
            from .futures_sweep_overnight import scan as futures_sweep_overnight_scan
            fsweep_on_summary = self._pre_ict_unit('futures_sweep_overnight',now,lambda c: futures_sweep_overnight_scan(self.db,c,self.cfg,now))
        sodte_summary = None
        if getattr(self.cfg, 'structural_0dte_enabled', False):
            from .structural_0dte import scan as structural_0dte_scan
            sodte_summary = self._pre_ict_unit('structural_0dte',now,lambda c: structural_0dte_scan(self.db,c,self.cfg,now))
        fmag_summary = None
        if getattr(self.cfg, 'flip_magnet_enabled', False):
            from .flip_magnet import scan as flip_magnet_scan
            fmag_summary = self._pre_ict_unit('flip_magnet',now,lambda c: flip_magnet_scan(self.db,c,self.cfg,now))
        tom_summary = None
        if getattr(self.cfg, 'mym_tom', True):
            from .mym_tom import scan as mym_tom_scan
            tom_summary = self._pre_ict_unit('mym_tom',now,lambda c: mym_tom_scan(self.db,c,self.cfg,now))
        hhll_arm_c_summary = None
        if getattr(self.cfg, 'hhll_arm_c_enabled', True):
            from .hhll_arm_c_live import scan as hhll_arm_c_scan
            hhll_arm_c_summary = self._pre_ict_unit('hhll_arm_c',now,lambda c: hhll_arm_c_scan(self.db,c,self.cfg,now))
        return {'magnet_summary': magnet_summary,
                'tape_summary': tape_summary,
                'pulse_summary': pulse_summary,
                'zero_dte_summary': zero_dte_summary,
                'darkpool_summary': darkpool_summary,
                'iv_rank_summary': iv_rank_summary,
                'squeeze_summary': squeeze_summary,
                'gap_summary': gap_summary,
                'breakout_summary': breakout_summary,
                'board_summary': board_summary,
                'sweeps_summary': sweeps_summary,
                'fsweep_summary': fsweep_summary,
                'fsweep_on_summary': fsweep_on_summary,
                'sodte_summary': sodte_summary,
                'tom_summary': tom_summary,
                'hhll_arm_c_summary': hhll_arm_c_summary}

    def _levels_pass(self,now):
        """Per-symbol levels/entry pass, isolated per symbol.

        2026-10-22 root-cause fix: this loop used to run inside tick's
        single transaction, re-fetching up to 8000 bars per active
        symbol. When Postgres slowed (post volume-full bloat plus
        archive contention), the transaction hit the transaction
        timeout mid-loop, the connection was terminated, and every
        later tick section (swings, scanner, 0DTE, ICT detectors,
        end-of-day flatten) starved. Cursors never advanced, so each
        tick retried the full backlog and died again \u2014 the
        evaluation layer froze at 2026-10-21 08:13 CT and never
        recovered across restarts. Now the pass runs between tick's
        two transaction segments, each symbol in its own transaction
        with its own failure boundary: one slow symbol loses only its
        own levels update for this tick."""
        with self.db.tx() as c:
            active={p["raw_symbol"] for p in active_selection(self.db,c,self.cfg,now)}
            future_symbols={k[6:] for k in self.db.prefix(c,"quote:") if "@" in k and k[6:].split("@")[0] in active}
            future_symbols|={k[10:] for k in self.db.prefix(c,"latestbar:") if "@" in k and k[10:].split("@")[0] in active}
            symbols=list(self.cfg.stocks)+sorted(future_symbols)
        for symbol in symbols:
            try:
                self._levels_symbol(symbol,now)
            except Engine.LeaseLost:
                raise
            except Exception as e:
                logging.getLogger('uvicorn.error').error(
                    f'Levels pass failed for {symbol}: {e}')
                try:
                    with self.db.tx() as c:
                        self.db.put(c,'health:levels_error',
                                    {'name':'levels_error','status':'error',
                                     'detail':str(e)[:300],'checked_at':now,
                                     'symbol':symbol,'error':str(e)[:300],'at':now})
                except Exception:
                    pass

    def _bar_rows(self,c,symbol,now):
        """Levels-pass bar window: rolling in-memory cache over db.recent.

        Equivalence contract: returns exactly
        dedup(db.recent(c,"bar",symbol,limit=8000,since=now-8*86400),now).
        Events are append-only with monotonic ids, so a cached window
        misses only in-window rows with id > the cached max id; merging
        those, re-evicting to [now-8d, ...) and re-capping at the 8000
        newest by (ts,id) reproduces the fresh-fetch set exactly. Any
        doubt — increment hits its limit, cache older than an hour, any
        exception — falls back to the full fetch. Faults raise into
        _levels_symbol's transaction, so the per-symbol failure boundary
        in _levels_pass contains them exactly like a database fault.
        """
        since=now-8*86400
        ent=self._bar_cache.get(symbol)
        if ent is not None and now-ent["built"]<=3600:
            try:
                inc=self.db.recent_bars_after(c,symbol,since,ent["max_id"],2000)
                if len(inc)<2000:
                    merged=[r for r in ent["rows"] if r["ts"]>=since]+inc
                    merged.sort(key=lambda r:(r["ts"],r.get("id",0)),reverse=True)
                    ent["rows"]=merged[:8000]
                    if inc:
                        ent["max_id"]=max(ent["max_id"],max(r["id"] for r in inc))
                    return dedup(ent["rows"],now)
            except Exception:
                logging.getLogger('uvicorn.error').warning(
                    f'Bar-window cache fault for {symbol}; full fetch')
                self._bar_cache.pop(symbol,None)
        rows=self.db.recent(c,"bar",symbol,limit=8000,since=since)
        self._bar_cache[symbol]={"rows":list(rows),
            "max_id":max((r.get("id",0) for r in rows),default=0),"built":now}
        return dedup(rows,now)

    def _levels_symbol(self,symbol,now):
        with self.db.tx() as c:
            self._hold(c)
            latest=self.db.get(c,"latestbar:"+symbol)
            if latest is not None and latest<=self.db.get(c,"cursor:"+symbol,0): return
            rows=self._bar_rows(c,symbol,now)
            if len(rows)<2: return
            bar=rows[-1]
            if bar["ts"]<=self.db.get(c,"cursor:"+symbol,0): return
            future=spec(symbol)["asset"]=="future"
            coverage=self.db.get(c,"historycoverage:"+symbol+":"+prior_rth(risk_day(now))[0]) if future else None
            context=future_levels(rows,now,coverage,symbol) if future else levels(rows,bar["ts"]+60)
            self.db.put(c,"levels:"+symbol,context)
            if future and self.cfg.setup_study:
                from .scanner import features
                from .futures_variants import observe_bar
                f=features(symbol,rows,now,coverage=coverage)
                observe_bar(self.db,c,symbol,f,now)
                from .futures_research import observe
                observe(self.db,c,symbol,f,now,self.study,spec(symbol),orb_enabled=self.cfg.orb_setups)
            s=candidate(symbol,rows[-2],bar,context,now) if self.cfg.orb_setups else None
            if s:
                self.db.append(c,"signal","engine",symbol,s["signal_time"],s,s["id"])
                self.enter(c,s,now)
                if symbol in self.cfg.stocks and self.cfg.paper_trading: self.options(c,s,now)
            self.db.put(c,"cursor:"+symbol,bar["ts"])

    class LeaseLost(RuntimeError):
        """Raised when a tick segment finds another engine owns the lease."""

    def _hold(self,c,seconds=30):
        """Renew the engine lease at the start of every transaction segment.

        2026-10-23: tick() runs as several transactions (levels per
        symbol, pre-ICT scans, ICT block, MU scalp). The 30-second lease
        was taken once in the first segment and never renewed, so during
        a deployment overlap a second engine could take the lease and
        both would run exits()/submit() concurrently -> duplicate live
        orders. Every segment now re-asserts ownership and aborts the
        remainder of the tick if it is lost."""
        if not self.db.lease(c,"engine",self.owner,seconds):
            raise Engine.LeaseLost("engine lease lost mid-tick")

    def _refresh_intel_if_due(self,now):
        """Hourly TraderMatrix intel refresh, OUTSIDE any tick transaction.

        2026-10-23: this used to run inside tick's first transaction
        (the one that also runs paper_risk.ledgers and exits()). Three
        30-second vendor HTTP calls inside a transaction with a 30s
        idle-in-transaction timeout aborted the connection, which
        silently skipped that tick's exits/flatten; and because
        intel:last_refresh is only written on success it retried every
        tick. Now: decide in a short tx, do HTTP with no connection
        held, write results in a second short tx, and record the
        attempt time so a failing vendor is retried hourly, not every
        two seconds."""
        try:
            with self.db.tx() as c:
                last_refresh=self.db.get(c,"intel:last_refresh",{})
                last_at=last_refresh.get("at",0)
                if isinstance(last_at,str):
                    try:
                        from datetime import datetime
                        last_at=datetime.fromisoformat(last_at).timestamp()
                    except Exception:
                        last_at=0
                last_attempt=self.db.get(c,"intel:last_attempt",0)
                due=now-last_at>3600 and now-last_attempt>3600
                if due: self.db.put(c,"intel:last_attempt",now)
            if not due: return
            from .tradermatrix_intel import refresh_intel
            refresh_intel(self.db,None)
        except Exception as e:
            # NOTE: Do NOT import logging here - it shadows the module-level
            # logging import and causes UnboundLocalError later in tick().
            logging.getLogger('uvicorn.error').warning(f"Intel refresh failed: {e}")

    def _refresh_tmgex_if_due(self,now):
        """TraderMatrix GEX shadow-logging refresh (Build #2, 2026-11-02),
        OUTSIDE any tick transaction, mirroring _refresh_intel_if_due:
        attempt time is recorded first so a failing vendor retries on
        the poll cadence, not every tick. Logging/context only — the
        snapshots feed gex_ctx stamps and the digest line; nothing may
        gate, rank, block, or alert on them."""
        try:
            with self.db.tx() as c:
                last_attempt=self.db.get(c,"tmgex:last_attempt",0)
                due=now-last_attempt>=240
                if due: self.db.put(c,"tmgex:last_attempt",now)
            if not due: return
            from .tradermatrix_intel import _get_api_key
            if not _get_api_key(): return
            from . import tm_gex
            tm_gex.refresh(self.db,now)
        except Exception as e:
            logging.getLogger('uvicorn.error').warning(f"TM GEX refresh failed: {e}")

    def _refresh_best_setups_if_due(self,now):
        """TraderMatrix Best Setups board refresh + archive capture
        (2026-12-07), OUTSIDE any tick transaction, mirroring
        _refresh_tmgex_if_due: attempt time is recorded first so a
        failing vendor retries on the board cadence, not every tick.
        boards() otherwise fetches only when a pick check runs, which
        would leave the tm_best_setups archive — and the trend-day
        watcher's cache — empty on quiet days; this driver keeps the
        board's own 15-minute cadence inside its capture window.
        Evidence only: nothing may gate, rank, block, or alert on the
        board."""
        try:
            with self.db.tx() as c:
                last_attempt=self.db.get(c,"best_setups:last_attempt",0)
                due=now-last_attempt>=900
                if due: self.db.put(c,"best_setups:last_attempt",now)
            if not due: return
            from . import best_setups
            best_setups.refresh(self.db,self.cfg,now)
        except Exception as e:
            logging.getLogger('uvicorn.error').warning(f"Best Setups refresh failed: {e}")

    def tick(self,now=None):
        now=now or time.time()
        try:
            self._tick(now)
        except Engine.LeaseLost as e:
            logging.getLogger('uvicorn.error').warning('%s; another engine owns the lease, skipping remainder of tick',e)

    def _tick(self,now):
        with self.db.tx() as c:
            if not self.db.lease(c,"engine",self.owner,30): return
        self._refresh_intel_if_due(now)
        self._refresh_tmgex_if_due(now)
        self._refresh_best_setups_if_due(now)
        with self.db.tx() as c:
            self._hold(c)
            if self.cfg.paper_trading:
                paper_risk.ledgers(self.db,c,now,persist=True)
            active_policy=policy(self.cfg)
            previous=self.db.get(c,'operating_policy',{})
            activated=previous.get('activated_at',now) if previous.get('mode')==active_policy['mode'] and previous.get('version')==active_policy['version'] else now
            self.db.put(c,'operating_policy',dict(active_policy,at=now,activated_at=activated))
            if not self.policy_logged:
                logging.getLogger('uvicorn.error').info('Compass operating policy: %s',active_policy)
                self.policy_logged=True
            self.study.tick(c,now)
            self.exits(c,now)
        # ICE shadow scorecard (2026-10-29): its own fault domain — a
        # failure here must never roll back the study/exits segment or
        # starve the ICT pass. On any failure the in-memory detector
        # state is dropped so it reloads from the persisted state (the
        # rolled-back transaction never advanced it on disk).
        try:
            with self.db.tx() as c:
                self._hold(c)
                self.ice_shadow.tick(c,now)
        except Engine.LeaseLost:
            raise
        except Exception as e:
            logging.getLogger('uvicorn.error').error(f'ICE shadow tick failed: {e}')
            self.ice_shadow.reset()
            try:
                with self.db.tx() as c:
                    self.db.put(c, 'health:ice_shadow_error',
                                {'name': 'ice_shadow_error', 'status': 'error',
                                 'detail': str(e)[:300], 'checked_at': now,
                                 'error': str(e)[:300], 'at': now})
            except Exception:
                pass
        self._levels_pass(now)
        # Pre-ICT scans: each scan runs in its own transaction with its
        # own failure boundary inside _pre_ict_scans (2026-11-15
        # per-unit isolation — see _pre_ict_unit); a LeaseLost raised by
        # a unit propagates to tick()'s handler and aborts the tick.
        _summaries = self._pre_ict_scans(now)
        magnet_summary = _summaries.get('magnet_summary')
        tape_summary = _summaries.get('tape_summary')
        pulse_summary = _summaries.get('pulse_summary')
        zero_dte_summary = _summaries.get('zero_dte_summary')
        darkpool_summary = _summaries.get('darkpool_summary')
        iv_rank_summary = _summaries.get('iv_rank_summary')
        squeeze_summary = _summaries.get('squeeze_summary')
        gap_summary = _summaries.get('gap_summary')
        breakout_summary = _summaries.get('breakout_summary')
        board_summary = _summaries.get('board_summary')
        sweeps_summary = _summaries.get('sweeps_summary')
        fsweep_summary = _summaries.get('fsweep_summary')
        fsweep_on_summary = _summaries.get('fsweep_on_summary')
        sodte_summary = _summaries.get('sodte_summary')
        tom_summary = _summaries.get('tom_summary')
        hhll_arm_c_summary = _summaries.get('hhll_arm_c_summary')
        # VIX data feed: keep the regime keys fresh before the gating block
        # below reads them. 2026-10-23: moved out of the ICT transaction
        # into its own short one — fetch_vix is a 20s vendor HTTP call and
        # must not be able to abort the transaction that runs the detectors
        # and ict_paper submits. Throttled inside scan() to every 5 min.
        vix_regime_summary = None
        if getattr(self.cfg, "massive", "") or getattr(self.cfg, "vix_yahoo_fallback", False):
            try:
                from .vix_regime import scan as vix_regime_scan
                with self.db.tx() as c:
                    vix_regime_summary = vix_regime_scan(self.db, c, self.cfg, now)
            except Exception as e:
                logging.getLogger('uvicorn.error').warning('VIX scan failed: %s', type(e).__name__)
        with self.db.tx() as c:
            self._hold(c)
            # ICT futures concept detectors (Phase 1: evidence-only). Ordered
            # by dependency: liquidity map -> HTF levels -> event detectors ->
            # confluence tiering.
            ict_summaries = {}
            # 2026-10-14: Per-detector isolation — one crashing detector must
            # never nuke the whole tick (KeyError: 0 in vwap_fade killed
            # 0DTE, futures, ideas, alerts, health writes for a week).
            def _safe_scan(name, scan_fn):
                """Run a detector scan, catching exceptions so one bad
                detector doesn't roll back the entire tick."""
                try:
                    return scan_fn()
                except Exception as e:
                    import traceback
                    logging.getLogger('uvicorn.error').error(
                        f'Detector {name} crashed: {e}\n{traceback.format_exc(limit=3)}')
                    try:
                        self.db.put(c, f'health:detector_{name}_error',
                                    {'name': f'detector_{name}_error', 'status': 'error',
                                     'detail': str(e)[:300], 'checked_at': now,
                                     'error': str(e)[:500], 'at': now})
                    except Exception:
                        pass
                    return None
            # VIX regime filter: skip detectors that underperform in current regime
            _vix_regime = 'normal'
            if getattr(self.cfg, 'vix_regime_enabled', False):
                try:
                    from .vix_regime import get_regime_info, should_run_detector
                    _regime_info = get_regime_info(self.db, c, self.cfg)
                    _vix_regime = _regime_info.get('regime', 'normal')
                except Exception:
                    pass
            def _should_run(detector_name):
                if not getattr(self.cfg, 'vix_regime_enabled', False):
                    return True
                try:
                    from .vix_regime import should_run_detector
                    return should_run_detector(detector_name, _vix_regime)
                except Exception:
                    return True
            if self.cfg.ict_session_liquidity:
                from .session_liquidity import scan as ict_session_liquidity_scan
                ict_summaries['session_liquidity'] = _safe_scan('session_liquidity', lambda: ict_session_liquidity_scan(self.db,c,self.cfg,now))
            if self.cfg.ict_htf_levels:
                from .htf_levels import scan as ict_htf_levels_scan
                ict_summaries['htf_levels'] = _safe_scan('htf_levels', lambda: ict_htf_levels_scan(self.db,c,self.cfg,now))
            if self.cfg.ict_turtle_soup and _should_run('turtle_soup'):
                from .turtle_soup import scan as ict_turtle_soup_scan
                ict_summaries['turtle_soup'] = _safe_scan('turtle_soup', lambda: ict_turtle_soup_scan(self.db,c,self.cfg,now))
            if self.cfg.ict_smt_divergence:
                from .smt_divergence import scan as ict_smt_divergence_scan
                ict_summaries['smt_divergence'] = _safe_scan('smt_divergence', lambda: ict_smt_divergence_scan(self.db,c,self.cfg,now))
            if self.cfg.ict_aoi_zones and _should_run('aoi_zones'):
                from .aoi_zones import scan as ict_aoi_zones_scan
                ict_summaries['aoi_zones'] = _safe_scan('aoi_zones', lambda: ict_aoi_zones_scan(self.db,c,self.cfg,now))
            if self.cfg.ict_aoi_fade and _should_run('aoi_fade'):
                from .aoi_fade import scan as ict_aoi_fade_scan
                ict_summaries['aoi_fade'] = _safe_scan('aoi_fade', lambda: ict_aoi_fade_scan(self.db,c,self.cfg,now))
            if getattr(self.cfg, 'ict_trend_rider', False):
                from .trend_rider import scan as ict_trend_rider_scan
                ict_summaries['trend_rider'] = _safe_scan('trend_rider', lambda: ict_trend_rider_scan(self.db,c,self.cfg,now))
            if self.cfg.ict_tier_a_b:
                from .tier_a_b import scan as ict_tier_a_b_scan
                ict_summaries['tier_a_b'] = _safe_scan('tier_a_b', lambda: ict_tier_a_b_scan(self.db,c,self.cfg,now))
            # ICT futures Phase 2 detectors: evidence snapshots always; paper
            # fills only when ICT_FUTURES_PAPER_ENABLED is also on (handled
            # inside each scan via ict_paper).
            if self.cfg.ict_golden_zone:
                from .golden_zone import scan as ict_golden_zone_scan
                ict_summaries['golden_zone'] = _safe_scan('golden_zone', lambda: ict_golden_zone_scan(self.db,c,self.cfg,now))
            if self.cfg.ict_bos_fvg and _should_run('bos_fvg'):
                from .bos_fvg import scan as ict_bos_fvg_scan
                ict_summaries['bos_fvg'] = _safe_scan('bos_fvg', lambda: ict_bos_fvg_scan(self.db,c,self.cfg,now))
            if self.cfg.ict_bos_gz_vwap and _should_run('bos_gz_vwap'):
                from .bos_gz_vwap import scan as ict_bos_gz_vwap_scan
                ict_summaries['bos_gz_vwap'] = _safe_scan('bos_gz_vwap', lambda: ict_bos_gz_vwap_scan(self.db,c,self.cfg,now))
            # YouTube-trader method detectors: evidence snapshots always; paper
            # fills only when ICT_FUTURES_PAPER_ENABLED is also on (handled
            # inside each scan via ict_paper).
            if self.cfg.ict_rumers_box and _should_run('rumers_box'):
                from .rumers_box import scan as yt_rumers_box_scan
                ict_summaries['rumers_box'] = _safe_scan('rumers_box', lambda: yt_rumers_box_scan(self.db,c,self.cfg,now))
            # Daily trend-bias regime (Rumers 3R rule): evidence-only context,
            # never a filter or sizer.
            if self.cfg.ict_trend_bias:
                from .trend_bias import scan as ict_trend_bias_scan
                ict_summaries['trend_bias'] = _safe_scan('trend_bias', lambda: ict_trend_bias_scan(self.db,c,self.cfg,now))
            # Claude gauntlet survivors (2026-10-28): S1-S4 live
            # detectors in compass/survivors.py — own submit path,
            # tripwire-gated TradersPost sends.
            if getattr(self.cfg, 'survivor_enabled', False):
                from .survivors import scan as survivor_scan
                ict_summaries['survivors'] = _safe_scan('survivors', lambda: survivor_scan(self.db,c,self.cfg,now))
            self.ideas.tick(c,now)
            from .observation_recovery import tick as recovery_tick
            recovery_tick(self.db,c,self.clock() if self.clock else now)
            self.db.put(c,"worker:engine",{"at":now,"mode":policy(self.cfg)['mode'],"strategy_version":VERSION,"orb_setups_enabled":self.cfg.orb_setups,"morning_enabled":self.cfg.morning_enabled})
        # TradersPost dispatch (audit #4): entries/closes queued during
        # the tick (ict_paper.submit, exits) are POSTed HERE, after the
        # tick transaction has committed — a slow or hanging webhook
        # must never hold the tick's DB transaction open. A dispatch
        # failure must never break the tick loop.
        try:
            from . import traderspost as _traderspost
            _traderspost.dispatch_pending(self.cfg, self.db)
        except Exception:
            logging.getLogger('uvicorn.error').exception('TradersPost dispatch failed')
        # Futures Sweep live sends (2026-12-16 override): the book's
        # own outbox, dispatched under its own gate
        # (FUTURES_SWEEP_SENDS_ENABLED) — inert and read-free while
        # the flag is off. Same post-commit rule as above.
        try:
            from . import futures_sweep as _futures_sweep
            _futures_sweep.dispatch_live_sends(self.cfg, self.db)
        except Exception:
            logging.getLogger('uvicorn.error').exception(
                'Futures Sweep live-send dispatch failed')
        # Predictive Zones C2 live sends (2026-12-22 override): the
        # arm's own outbox, dispatched under its own gate
        # (PREDICTIVE_ZONES_C2_SENDS_ENABLED) — inert and read-free
        # while the flag is off. Same post-commit rule as above.
        try:
            from . import predictive_zones as _predictive_zones
            _predictive_zones.dispatch_live_sends(self.cfg, self.db)
        except Exception:
            logging.getLogger('uvicorn.error').exception(
                'Predictive Zones C2 live-send dispatch failed')
        # HH/LL Arm C live sends (2026-12-29 Override 3): the book's
        # own outbox, dispatched under its own gate
        # (HHLL_ARM_C_SENDS_ENABLED) to its dedicated TradersPost
        # strategy only — inert and read-free while the flag is off.
        # Same post-commit rule as above.
        try:
            from . import hhll_arm_c_live as _hhll_arm_c_live
            _hhll_arm_c_live.dispatch_live_sends(self.cfg, self.db)
        except Exception:
            logging.getLogger('uvicorn.error').exception(
                'HH/LL Arm C live-send dispatch failed')
        if magnet_summary and magnet_summary.get('ran'):
            self.db.health('apex_magnet','running','%d symbols in radius, %d excluded' % (
                magnet_summary['symbols'], sum(magnet_summary['excluded'].values())))
        if tape_summary and tape_summary.get('ran'):
            self.db.health('tape_confirmed','running','%d evaluated, %d confirmed' % (
                tape_summary['evaluated'], tape_summary['confirmed']))
        if gap_summary and gap_summary.get('ran'):
            self.db.health('gap_continuation','running','%d symbols, %d qualified' % (
                gap_summary['symbols'], gap_summary['qualified']))
        if breakout_summary and breakout_summary.get('ran'):
            self.db.health('breakouts','running','%d new events, %d forming' % (
                breakout_summary['new_events'], breakout_summary['forming']))
        if board_summary and board_summary.get('ran'):
            self.db.health('day_trading_board','running','board %s, %d symbols' % (
                board_summary.get('action') or 'steady', board_summary['symbols']))
        if sweeps_summary and sweeps_summary.get('ran'):
            self.db.health('stock_sweeps','running','%d symbols, %d bars fed, %d open episodes' % (
                sweeps_summary['symbols'], sweeps_summary['fed'], sweeps_summary['open_episodes']),
                first_session=sweeps_summary.get('first_session'))
        if fsweep_summary and fsweep_summary.get('ran'):
            self.db.health('futures_sweep','running','%d roots, %d bars fed, %d open episodes' % (
                fsweep_summary['roots'], fsweep_summary['fed'], fsweep_summary['open_episodes']),
                first_session=fsweep_summary.get('first_session'))
        if fsweep_on_summary and fsweep_on_summary.get('ran'):
            self.db.health('futures_sweep_overnight','running','%d roots, %d bars fed, %d open episodes' % (
                fsweep_on_summary['roots'], fsweep_on_summary['fed'], fsweep_on_summary['open_episodes']),
                first_session=fsweep_on_summary.get('first_session'))
        if sodte_summary and sodte_summary.get('ran'):
            self.db.health('structural_0dte','running','%d signaled, %d day gaps' % (
                sodte_summary['signaled'], sodte_summary['day_gaps']),
                first_session=min((v for v in
                    sodte_summary['first_sessions'].values() if v),
                    default=None))
        if tom_summary and tom_summary.get('ran'):
            self.db.health('mym_tom','running','%d bars fed, %d open episodes' % (
                tom_summary['fed'], tom_summary['open_episodes']),
                first_session=tom_summary.get('first_session'))
        if hhll_arm_c_summary and hhll_arm_c_summary.get('ran'):
            self.db.health('hhll_arm_c','running','%d bars fed, %d events, %d sends queued' % (
                hhll_arm_c_summary['fed'], hhll_arm_c_summary['events'], hhll_arm_c_summary['queued']))
        for _ict_name in ('session_liquidity','htf_levels','turtle_soup','smt_divergence',
                          'aoi_zones','aoi_fade','tier_a_b',
                          'golden_zone','bos_fvg','bos_gz_vwap',
                          'rumers_box'):
            _s = ict_summaries.get(_ict_name)
            if _s and _s.get('ran'):
                self.db.health('ict_' + _ict_name, 'running',
                               'ran, %d symbols' % (_s.get('symbols', 0)))
        _tb = ict_summaries.get('trend_bias')
        if _tb and _tb.get('ran'):
            self.db.health('trend_bias', 'running',
                           'ran, %d symbols' % (_tb.get('symbols', 0)))
        _sv = ict_summaries.get('survivors')
        if _sv and _sv.get('ran'):
            self.db.health('survivors', 'running',
                           'live=%s, %d signals, %d submitted, %d sent, %d stale skips' % (
                               _sv.get('live'), _sv.get('signals', 0),
                               _sv.get('submitted', 0), _sv.get('sent', 0),
                               _sv.get('stale_skips', 0)))
        # MU / volatile single-stock scalp detectors (Josh 2026-10-08):
        # gap fade premarket, spike fade 9:45-11am ET. Generalized
        # 2026-10-11 to a fixed list of volatile names. Alerts feed the
        # 0DTE paper book via options_0dte category. Gated by
        # MU_SCALP_ENABLED (default false — book CLOSED 2026-11-22,
        # see config.py; the segment below no longer runs in
        # production, historical trade:mu- records remain readable).
        #
        # 2026-10-23 FIX: this block (and the ict_trail runner that sat
        # above it until its 2026-10-30 deletion) ran AFTER the ICT
        # `with self.db.tx() as c:` block had
        # exited, so every db call hit a closed SQLAlchemy connection
        # (ResourceClosedError), swallowed by `except Exception: pass`.
        # Net effect: no MU/stock scalp trade was ever recorded in
        # production ("Stock scalp (all): 0 tracked" since 10-12). It now
        # runs in its own transaction segment with the lease re-asserted.
        # The ict_trail runner got the same treatment on 2026-10-24;
        # it was deleted on 2026-10-30 (docs/RETIRED_DETECTORS.md).
        if getattr(self.cfg, 'mu_scalp', True):
            try:
                with self.db.tx() as c:
                    self._hold(c)
                    self._mu_scalp_segment(c, now)
            except Engine.LeaseLost:
                raise
            except Exception as e:
                logging.getLogger('uvicorn.error').error('MU scalp segment failed: %s', e)
                try:
                    with self.db.tx() as c:
                        self.db.put(c, 'health:mu_scalp', {'name': 'mu_scalp', 'status': 'error',
                                                           'detail': str(e)[:300], 'checked_at': now})
                except Exception:
                    pass

    SCALP_SYMBOLS = ('MU', 'TSLA', 'NVDA', 'AAPL', 'AMD', 'META',
                     'AMZN', 'MSFT', 'GOOGL', 'NFLX', 'AVGO', 'PLTR')

    def _mu_scalp_segment(self, c, now):
        from . import mu_scalp, mu_paper
        from datetime import datetime, timezone
        from zoneinfo import ZoneInfo
        et = ZoneInfo('America/New_York')
        now_et = datetime.fromtimestamp(now, tz=timezone.utc).astimezone(et)
        hm = now_et.strftime('%H:%M')
        ran = {'gap': 0, 'spike': 0}
        # Gap fade: premarket 08:30-09:25 ET, once per day per symbol
        if '08:30' <= hm <= '09:25':
            day_key = now_et.strftime('%Y-%m-%d')
            for symbol in self.SCALP_SYMBOLS:
                done_key = 'mu_scalp:gap_done:%s:%s' % (symbol, day_key)
                if self.db.get(c, done_key):
                    continue
                sig = mu_scalp.check_gap_fade(self.db, c, now, symbol=symbol)
                if sig:
                    # Dedupe by signal key (not timestamp)
                    if not self.db.get(c, 'alert:' + sig.get('dedupe_key', '')):
                        mu_scalp.publish_alert(self.db, c, sig, now)
                        mu_paper.open_trade(self.db, c, sig, now)
                        ran['gap'] += 1
                self.db.put(c, done_key, True)
        # Spike fade: 09:45-11:00 ET, every minute, per symbol
        if '09:45' <= hm <= '11:00':
            for symbol in self.SCALP_SYMBOLS:
                sig = mu_scalp.check_spike_fade(self.db, c, now, symbol=symbol)
                if sig:
                    # Dedupe by spike event key (stable across ticks)
                    if not self.db.get(c, 'alert:' + sig.get('dedupe_key', '')):
                        mu_scalp.publish_alert(self.db, c, sig, now)
                        mu_paper.open_trade(self.db, c, sig, now)
                        ran['spike'] += 1
        # Manage open MU paper trades (target/stop/15min exits)
        mu_paper.manage_trades(self.db, c, now)
        self.db.put(c, 'health:mu_scalp', {'name': 'mu_scalp', 'status': 'running',
                                           'detail': 'et %s gap=%d spike=%d' % (hm, ran['gap'], ran['spike']),
                                           'checked_at': now, 'ran': ran})
        return ran

    async def run(self):
        while True:
            try:
                await asyncio.to_thread(self.tick)
                self.db.health("engine","running","Independent setup research; paper entries " + ('enabled' if self.cfg.paper_trading else 'paused'),time.time())
            except asyncio.CancelledError: raise
            except Exception as e:
                logging.getLogger('uvicorn.error').exception('Engine scan failed')
                try:
                    self.db.health("engine","error",type(e).__name__)
                except Exception:
                    logging.getLogger('uvicorn.error').exception('Cannot record engine health')
            await asyncio.sleep(2)
