import asyncio
import logging
import threading
import os
import hmac
import json
import time
import uuid
import secrets
import re
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse
import httpx
from fastapi import FastAPI,HTTPException,Request,Query
from fastapi.responses import HTMLResponse,JSONResponse,RedirectResponse,StreamingResponse
from fastapi.staticfiles import StaticFiles
from itsdangerous import URLSafeTimedSerializer,BadSignature,SignatureExpired
from pydantic import BaseModel,Field
from sqlalchemy import select,func,text
from .config import Config
from .store import Store,events
from .spy_timeframes import Study as SPYTimeframes
from .providers import Collectors
from .obsidian import run as run_obsidian, snapshot as obsidian_snapshot
from .engine import Engine
from .alerts import deliver,outbox_status
from .alert_format import alert_identity
from .market import is_open
from .readiness import decorate_health,quote_checks,clock
from .futures import futures_session,active_selection
from .instruments import configured
from .setup_study import snapshot as study_snapshot, trials as setup_trials
from .option_ideas import snapshot as ideas_snapshot
from .swing_ideas import SwingIdeas, snapshot as swing_snapshot
from .scanner import snapshot as scanner_snapshot
from .research import FEEDS
from .universe import data_symbols
from .projects import install as install_projects, run_sources, snapshot as projects_snapshot, records as project_records, PROJECTS
from .storage_health import run as run_storage_health, snapshot as storage_snapshot
from .strategy_tracking import run as run_strategy_tracking
from .morning_history import run as run_morning_history
from .morning_report import build_report as morning_report, run as run_morning_report
from .native_morning_worker import run as run_native_morning, install as install_native_morning, initialize as initialize_native_morning
from .native_smoothers import run as run_native_smoothers
from .smoothers_daily import run as run_smoothers_daily
from .native_api import install as install_native_api
from .master_suite_webhook import install as install_master_suite_webhook
from .secondary import Secondary, snapshot as secondary_snapshot, reviews as secondary_reviews

# Audit #3 endpoint lockdown: public-but-state-mutating cron/agent endpoints.
# These PATHS require "Authorization: Bearer <COMPASS_CRON_TOKEN>" in the
# guard middleware for EVERY method. 2026-10-23: matching was (method, path)
# while every handler below is registered for both GET and POST, so the
# other verb bypassed the token; and enforcement was skipped entirely when
# the variable was unset, which is how production ran (never activated).
# Now: path-only, and Config.validate() refuses to start a non-local
# deployment without the token. /api/pick-check/auto stays public by
# Josh's 2026-10-09 direction (tape logger / scanner watch call it).
CRON_TOKEN_PATHS = {
    "/api/tradermatrix-intel/web-scrape",
    "/api/tradermatrix-intel/refresh",
    "/api/admin/archive-trigger",
    "/api/admin/copy-archive-chunk",
    "/api/admin/simple-archive-chunk",
    "/api/admin/archive-verify-samples",
    "/api/admin/archive-prune-chunk",
    "/api/admin/archive-prune-rearm",
    "/api/admin/backtest-futures",
    "/api/admin/backtest-scalp",
    "/api/admin/chain-eod-snapshot",
    "/api/admin/chain-open-snapshot",
    "/api/admin/structural-0dte-ndx-capture",
    "/api/admin/db-maintenance",
    "/api/admin/db-maintenance-log",
    "/api/admin/db-vacuum-full",
    "/api/admin/db-vacuum-full-log",
    "/api/admin/events-export",
    "/api/admin/ice-shadow-export",
    "/api/admin/predictive-zones-export",
    "/api/admin/scanner-tm-ab-export",
    "/api/admin/survivor-fill-verdict",
    "/api/admin/daily-backfill",
    "/api/admin/daily-spread-export",
    "/api/admin/ema-a3-state",
    "/api/admin/smoothers-rescore",
    "/api/admin/smoothers-history-backfill",
    "/api/admin/smoothers-board",
}
# Kept for callers/tests that import the old name.
CRON_TOKEN_ENDPOINTS = {(m, p) for p in CRON_TOKEN_PATHS for m in ("GET", "POST")}

def _ema_a3_state_error(payload):
    """Schema check for the EMA Pullback A3 nightly ledger push
    (POST /api/admin/ema-a3-state). Returns an error string, or None
    when the payload is storable. The bounds keep a malformed or
    hostile payload from bloating the state row; the row is
    display-only (the Simple page's Swings block), never an input to
    order generation."""
    import re as _re
    if not isinstance(payload, dict):
        return "Body must be a JSON object"
    if payload.get("version") != 1:
        return "version must be 1"
    if not _re.fullmatch(r"\d{4}-\d{2}-\d{2}",
                         str(payload.get("scan_date") or "")):
        return "scan_date must be YYYY-MM-DD"
    regime = payload.get("regime")
    if not isinstance(regime, dict) or not isinstance(regime.get("on"), bool):
        return "regime.on must be a boolean"
    for k in ("spy_close", "spy_sma50"):
        if not isinstance(regime.get(k), (int, float)):
            return "regime.%s must be a number" % k
    latest = payload.get("latest")
    if not isinstance(latest, dict):
        return "latest must be an object"
    for key in ("signals", "skips"):
        rows = latest.get(key)
        if not isinstance(rows, list) or len(rows) > 200:
            return "latest.%s must be a list of at most 200 rows" % key
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("symbol"), str):
                return "latest.%s rows must be objects with a symbol" % key
    positions = payload.get("positions")
    if not isinstance(positions, list) or len(positions) > 1000:
        return "positions must be a list of at most 1000 rows"
    for p in positions:
        if not isinstance(p, dict) or not isinstance(p.get("symbol"), str):
            return "positions rows must be objects with a symbol"
        if p.get("status") not in ("awaiting_entry", "open", "closed"):
            return "positions rows need status awaiting_entry|open|closed"
    history = payload.get("history")
    if not isinstance(history, list) or len(history) > 2000:
        return "history must be a list of at most 2000 rows"
    summary = payload.get("summary")
    if not isinstance(summary, dict):
        return "summary must be an object"
    for k in ("posted", "open", "closed", "wins"):
        if not isinstance(summary.get(k), int):
            return "summary.%s must be an integer" % k
    if not isinstance(summary.get("net"), (int, float)):
        return "summary.net must be a number"
    return None

def _maintenance_connect_kwargs(url):
    """psycopg connect kwargs for the db-maintenance job's raw connection.

    Derived from the app's own SQLAlchemy engine URL — the credential
    source the whole process provably connects with — instead of
    re-reading DATABASE_URL and hand-editing its scheme string. The
    endpoint's first version passed str(db.engine.url), whose rendering
    MASKS the password ('***'), and got 'password authentication failed'
    for its trouble (Oct 12, cce5a06); the Oct 13 fix re-parsed the env
    string a second way instead. Accessing the parsed URL's attributes
    returns the real, percent-decoded components, so the raw connection
    authenticates with exactly what the engine uses.
    """
    if not (url.drivername or "").startswith("postgres"):
        raise ValueError("db maintenance requires a PostgreSQL DATABASE_URL")
    kwargs = {"host": url.host, "port": url.port, "user": url.username,
              "password": url.password, "dbname": url.database}
    return {k: v for k, v in kwargs.items() if v is not None}

def _maintenance_run_fresh(running, started_at, heartbeat, now, stale_after=900):
    """True only while a maintenance thread is provably alive.

    The job's running flag lives in the state table and is cleared only
    by the worker thread's finally block; a redeploy that kills the
    thread mid-VACUUM/mid-index orphans it (2026-10-30: the 13:24Z run
    died with that morning's deploys and reported running:true for the
    rest of the day, blocking every re-trigger). The thread heartbeats
    while it works, so a flag whose heartbeat (or, before the first
    heartbeat lands, whose start) is older than stale_after is dead.
    Mirrors the archive trigger's 2026-10-22 stale-flag guard.
    """
    if not running:
        return False
    for ts in (heartbeat, started_at):
        if isinstance(ts, (int, float)) and now - ts < stale_after:
            return True
    return False

def _bars_fallback_stmt(dialect_name):
    """Events range-scan statement for /api/bars' alias fallback.

    Codepoint bounds on Postgres: under a glibc/ICU database
    collation '\\uffff' sorts below ordinary letters, so
    database-order bounds find no "<alias>@<iid>" keys at all (the
    Store._key() lesson, dd22055; reproduced on a glibc-collated
    PG 18 cluster, 2026-10-30). SQLite's BINARY collation already
    is codepoint order, so it keeps the plain form.
    """
    if dialect_name == "postgresql":
        return ("SELECT symbol FROM events WHERE kind='bar' "
                "AND symbol COLLATE \"C\" >= :lo "
                "AND symbol COLLATE \"C\" < :hi "
                "AND ts >= :since ORDER BY ts DESC LIMIT 1")
    return ("SELECT symbol FROM events WHERE kind='bar' "
            "AND symbol >= :lo AND symbol < :hi "
            "AND ts >= :since ORDER BY ts DESC LIMIT 1")

def create_app(cfg=None):
    cfg=cfg or Config()
    db=Store(cfg.db)
    root=Path(__file__).parent
    serializer=URLSafeTimedSerializer(cfg.secret or "local-testing-only")
    failures={}
    tasks=[]
    collectors=None
    worker_id=uuid.uuid4().hex

    # 2026-12-20: /health probe visibility. On 2026-12-20 Railway emailed
    # "Deployment unresponsive" (09:30 CT) for a collector deployment whose
    # logs show continuous activity, no resource pressure and no restart —
    # yet the app logged nothing about /health itself, so from our side the
    # probes were invisible: we could not tell whether they ever reached
    # the process. Count every hit in-process and emit ONE summary line
    # per minute (health_probe_summary, spawned in the lifespan). If the
    # per-minute count flatlines while the summary lines keep coming, the
    # probes stopped ARRIVING (Railway/network layer); if hits keep
    # landing, they reached the app and max_ms says how slow the slowest
    # was. Recording is a lock plus two counters — it must never grow a
    # dependency (no DB, no I/O) in the liveness path it observes.
    health_probe={"boot":time.time(),"total":0,"window_hits":0,"window_max_ms":0.0}
    health_probe_lock=threading.Lock()

    def _record_health_hit(duration_ms):
        with health_probe_lock:
            health_probe["total"]+=1
            health_probe["window_hits"]+=1
            if duration_ms>health_probe["window_max_ms"]:
                health_probe["window_max_ms"]=duration_ms

    def _health_probe_line():
        with health_probe_lock:
            hits=health_probe["window_hits"]
            total=health_probe["total"]
            max_ms=health_probe["window_max_ms"]
            health_probe["window_hits"]=0
            health_probe["window_max_ms"]=0.0
        return ("health probes: last_minute=%d total=%d max_ms=%.2f boot_age_s=%d role=%s"
                %(hits,total,max_ms,time.time()-health_probe["boot"],cfg.role))

    async def health_probe_summary():
        log=logging.getLogger("uvicorn.error")
        while True:
            await asyncio.sleep(60)
            log.info("%s",_health_probe_line())

    async def heartbeat():
        # 2026-10-23: one DB blip used to kill this task permanently and the
        # readiness page then reported a dead worker while it was running.
        def _beat():
            with db.tx() as c:
                db.put(c,"worker:"+cfg.role,{"at":time.time(),"id":worker_id})
        while True:
            try:
                await asyncio.to_thread(_beat)
            except Exception as e:
                logging.getLogger("uvicorn.error").warning("heartbeat write failed: %s",type(e).__name__)
            await asyncio.sleep(5)

    def spawn(coro,name=None):
        """create_task with supervision: a loop that exits with an exception is
        logged and restarted after a backoff instead of dying silently.

        2026-10-23: every background loop was created with a bare
        create_task and no done-callback, so an exception (typically a DB
        error raised from inside the loop's own except-handler) killed the
        task for the life of the process with nothing in the logs until
        shutdown. Restart is bounded (60s backoff, 5 min cap)."""
        name=name or getattr(coro,"__qualname__",None) or repr(coro)
        factory=coro if callable(coro) else None
        state={"delay":60}
        def _start(aw):
            t=asyncio.create_task(aw,name=name)
            t.add_done_callback(_done)
            tasks.append(t)
            return t
        def _done(t):
            if t.cancelled(): return
            exc=t.exception()
            if exc is None: return
            logging.getLogger("uvicorn.error").error("background task %s died: %r",name,exc)
            if factory is None: return
            async def _restart():
                await asyncio.sleep(state["delay"])
                state["delay"]=min(state["delay"]*2,300)
                _start(factory())
            _start(_restart())
        return _start(factory() if factory else coro)

    @asynccontextmanager
    async def lifespan(app):
        cfg.validate()
        logging.getLogger("uvicorn.error").info("Strategy switches: morning_orb=%s orb_setups=%s role=%s",cfg.morning_enabled,cfg.orb_setups,cfg.role)
        logging.getLogger("uvicorn.error").info("Alpaca config: key_set=%s secret_set=%s option_stream=%s",
            bool(cfg.alpaca_key), bool(cfg.alpaca_secret), cfg.alpaca_option_stream)
        db.initialize()
        initialize_native_morning(db)
        nonlocal collectors,serializer
        if not cfg.secret:
            from .store import state
            with db.tx() as c:
                c.execute(db.insert(state).values(key="internal:session_secret",value=secrets.token_urlsafe(48),updated=time.time()).on_conflict_do_nothing(index_elements=["key"]))
                cfg.secret=db.get(c,"internal:session_secret")
            serializer=URLSafeTimedSerializer(cfg.secret)
        if cfg.role in {"all","collector"}:
            collectors=Collectors(db,cfg)
            for t in collectors.tasks(): spawn(t)
            spawn(lambda: run_sources(db,cfg),'run_sources')
            if cfg.morning_enabled:
                spawn(lambda: run_morning_history(db,cfg),'run_morning_history')
        if cfg.role in {"all","engine"}:
            engine = Engine(db,cfg,clock=time.time)
            spawn(lambda: engine.run(),"engine.run")
            spawn(lambda: deliver(db,cfg),"alerts.deliver")
            spawn(lambda: engine.study.run_reports(),'engine.study.run_reports')
            spawn(lambda: Secondary(db,cfg,clock=time.time).run(),'Secondary')
            spawn(lambda: SwingIdeas(db,cfg).run(),'SwingIdeas')
            if cfg.swings_c2:
                from .swings_c2 import SwingsC2, run_push as run_swings_c2_push
                spawn(lambda: SwingsC2(db,cfg).run(),'SwingsC2')
                spawn(lambda: run_swings_c2_push(db,cfg),'run_swings_c2_push')
            if cfg.connors_ssc:
                from .connors_ssc import ConnorsSSC, run_push as run_connors_push
                spawn(lambda: ConnorsSSC(db,cfg).run(),'ConnorsSSC')
                spawn(lambda: run_connors_push(db,cfg),'run_connors_push')
            if cfg.stock_sweeps:
                # Stock Sweeps forward shadow (2026-11-16): the scorer
                # itself is an engine pre-ICT unit (compass/engine.py);
                # only its display-only alert drainer runs here.
                from .stock_sweeps import run_push as run_stock_sweeps_push
                spawn(lambda: run_stock_sweeps_push(db,cfg),'run_stock_sweeps_push')
            if cfg.futures_sweep:
                # Futures Sweep (ORB HUD) forward shadow (2026-11-16):
                # the scorer itself is an engine pre-ICT unit
                # (compass/engine.py); only its display-only alert
                # drainer runs here.
                from .futures_sweep import run_push as run_futures_sweep_push
                spawn(lambda: run_futures_sweep_push(db,cfg),'run_futures_sweep_push')
            if cfg.predictive_zones:
                # Predictive Zones C2 live sends (2026-12-22
                # override): the scorer/send machinery is an engine
                # pre-ICT unit + post-commit dispatch
                # (compass/engine.py); only the kill-switch alert
                # drainer (futures route) runs here. The book's
                # TRACKING cards keep their ICT-channel path.
                from .predictive_zones import run_push as run_predictive_zones_push
                spawn(lambda: run_predictive_zones_push(db,cfg),'run_predictive_zones_push')
            if getattr(cfg, 'hhll_arm_c_enabled', True):
                # HH/LL Arm C LIVE sends (2026-12-29 Override 3):
                # the book itself is an engine pre-ICT unit with
                # post-commit dispatch (compass/engine.py); only
                # its loud LIVE-card drainer (futures route) runs
                # here.
                from .hhll_arm_c_live import run_push as run_hhll_arm_c_push
                spawn(lambda: run_hhll_arm_c_push(db,cfg),'run_hhll_arm_c_push')
            if cfg.daily_spread:
                # Daily Spread paper book (2026-12-13): the book itself
                # is an engine pre-ICT unit (compass/engine.py); only
                # its Spy-plays Discord drainer runs here.
                from .daily_spread import run_push as run_daily_spread_push
                spawn(lambda: run_daily_spread_push(db,cfg),'run_daily_spread_push')
            if cfg.mym_tom:
                # MYM Turn-of-Month forward shadow (2026-11-18): the
                # scorer itself is an engine pre-ICT unit
                # (compass/engine.py); only its display-only alert
                # drainer runs here.
                from .mym_tom import run_push as run_mym_tom_push
                spawn(lambda: run_mym_tom_push(db,cfg),'run_mym_tom_push')
            if cfg.overnight_omc:
                from .overnight_omc import OvernightOMC
                spawn(lambda: OvernightOMC(db,cfg).run(),'OvernightOMC')
            if cfg.sh_spy_options:
                from .sh_spy_options import SHSpyOptions, run_push as run_sh_spy_push
                spawn(lambda: SHSpyOptions(db,cfg).run(),'SHSpyOptions')
                spawn(lambda: run_sh_spy_push(db,cfg),'run_sh_spy_push')
            # New-strategy program forward shadow scorers (Josh,
            # 2026-11-07): the three 2026-11-06 gauntlet passes,
            # frozen at their registrations, measurement only — no
            # alerts, no sends. Standalone lease-guarded workers (the
            # connors_ssc pattern); none can throw into the engine.
            if cfg.vwap_cont_mes:
                from .vwap_cont_mes import VwapContMes
                spawn(lambda: VwapContMes(db,cfg).run(),'VwapContMes')
            if cfg.postnews_fade:
                from .postnews_fade import PostnewsFade
                spawn(lambda: PostnewsFade(db,cfg).run(),'PostnewsFade')
            if cfg.shock_fade:
                from .shock_fade import ShockFade
                spawn(lambda: ShockFade(db,cfg).run(),'ShockFade')
            from .discovery import Discovery
            spawn(lambda: Discovery(db,cfg).run(),'Discovery')
            spawn(lambda: run_obsidian(db,cfg),'run_obsidian')
            if cfg.morning_enabled:
                spawn(lambda: run_strategy_tracking(db),'run_strategy_tracking')
            from .native_reports import run as run_native_reports
            spawn(lambda: run_native_reports(db,cfg),'run_native_reports')
            from .native_outbox import run as run_native_outbox
            spawn(lambda: run_native_outbox(db,cfg),'run_native_outbox')
            if cfg.push_outbox_unified:
                # Bundle 3 (2026-10-30): one drainer for all five push
                # channels (producers write push_outbox_v1 when the
                # flag is on). Default off — the legacy loops below are
                # the production path until a supervised flip.
                from .push_outbox import run as run_push_outbox
                spawn(lambda: run_push_outbox(db,cfg),'run_push_outbox')
            else:
                if cfg.magnet_push_enabled:
                    from .magnet_push import run as run_magnet_push
                    spawn(lambda: run_magnet_push(db,cfg),'run_magnet_push')
                if cfg.flow_pulse_push_enabled:
                    from .flow_pulse import run as run_flow_pulse_push
                    spawn(lambda: run_flow_pulse_push(db,cfg),'run_flow_pulse_push')
                if cfg.ict_push_enabled:
                    from .ict_push import run as run_ict_push
                    spawn(lambda: run_ict_push(db,cfg),'run_ict_push')
                if cfg.gap_push_enabled:
                    from .gap_continuation import run as run_gap_push
                    spawn(lambda: run_gap_push(db,cfg),'run_gap_push')
                if cfg.day_board_push_enabled:
                    from .day_trading_board import run as run_day_board_push
                    spawn(lambda: run_day_board_push(db,cfg),'run_day_board_push')
            if cfg.morning_enabled and cfg.morning_token:
                spawn(lambda: run_native_morning(db,cfg,"intake"),'run_native_morning')
                spawn(lambda: run_native_morning(db,cfg,"samples"),'run_native_morning')
            if cfg.alpaca_key and cfg.alpaca_secret:
                spawn(lambda: run_smoothers_daily(db,cfg),'run_smoothers_daily')
                for role in ("schedule","target","premium"):
                    spawn(lambda role=role: run_native_smoothers(db,cfg,role),"native_smoothers:"+role)
            from .program_parity import run as run_program_parity
            spawn(lambda: run_program_parity(db,cfg),'run_program_parity')
            spawn(lambda: run_storage_health(db,cfg),'run_storage_health')
            if cfg.morning_enabled:
                spawn(lambda: run_morning_report(db),'run_morning_report')
            from .spy_brief import BriefWorker
            spawn(lambda: BriefWorker(db,cfg).run(),'BriefWorker')
            from .forward_audit import run as run_forward_audit
            spawn(lambda: run_forward_audit(db,cfg),'run_forward_audit')
            from .observation_audit import run as run_observation_audit
            spawn(lambda: run_observation_audit(db,cfg),'run_observation_audit')
            from .tm_study import Study as TMStudy
            spawn(lambda: TMStudy(db,cfg).run(),'TMStudy')
            from .swing_study import Study as SwingStudy
            spawn(lambda: SwingStudy(db,cfg).run(),'SwingStudy')
            from .spy_study import Study as SPYStudy
            spawn(lambda: SPYStudy(db,cfg).run(),'SPYStudy')
            if cfg.spy_timeframes_enabled:
                spawn(lambda: SPYTimeframes(db,cfg).run(),'SPYTimeframes')
        spawn(lambda: heartbeat(),'heartbeat')
        spawn(lambda: health_probe_summary(),'health_probe_summary')
        try:
            yield
        finally:
            for t in tasks: t.cancel()
            try:
                if collectors: await collectors.close()
            finally:
                await asyncio.gather(*tasks,return_exceptions=True)
                await asyncio.to_thread(db.shutdown)

    app=FastAPI(title="Market Compass",lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
    app.state.health_probe=health_probe
    app.state.health_probe_line=_health_probe_line
    # Gzip compression for API responses (cuts egress 70-80%)
    from fastapi.middleware.gzip import GZipMiddleware
    app.add_middleware(GZipMiddleware, minimum_size=1000)

    @app.get('/api/spy-morning-brief')
    def spy_morning_brief():
        from .spy_brief import build, delivery_payload
        from .spy_chart import prompt, delivery_payload as chart_payload
        from .spy_confirmation import SCHEDULE_CT, reports_for_day
        from .market import day
        now=time.time()
        with db.tx() as c:
            report=build(db,c,now)
            latest=db.get(c,'spy-brief:latest')
            provider_coverage=db.get(c,'provider_coverage:SPY:'+day(now))
            history=[p for p in reports_for_day(db,c,day(now)).values() if p]
        row={'id':'preview','symbol':'SPY','source':'spy_brief','ts':now,'payload':report}
        return {'preview':report,'discord_preview':delivery_payload(row,now),'latest_scheduled':latest,
                'tradingview_prompt':prompt(report,now),'chart_discord_preview':chart_payload(row,now),
                'enabled':cfg.spy_morning_brief,'schedule_ct':list(SCHEDULE_CT),
                'confirmation_history':history,
                'provider_coverage_comparison':provider_coverage,
                'delivery':'Two messages per check through spy_morning; later checks only after opening WAIT; stop after confirmation or 09:30 CT'}

    @app.get('/api/alerts/routes')
    def alert_routes():
        with db.tx() as c:
            return outbox_status(db,c,time.time())
    app.state.db=db
    install_projects(app,db,cfg)
    install_native_morning(app,db,cfg)
    install_master_suite_webhook(app,db,cfg)
    install_native_api(app,db)
    app.mount("/static",StaticFiles(directory=root/"static"),name="static")

    @app.middleware("http")
    async def guard(request,call_next):
        path=request.url.path
        # Endpoint lockdown (audit #3): scoped bearer token on the mutating
        # cron/agent endpoints, enforced only when COMPASS_CRON_TOKEN is set.
        # Mirrors the integration-route pattern (projects.py / native morning
        # intake): constant-time compare of the full "Bearer <token>" value.
        if path in CRON_TOKEN_PATHS:
            if not cfg.cron_token:
                # Local/dev only: validate() refuses to start without it elsewhere.
                return JSONResponse({"detail":"COMPASS_CRON_TOKEN is not configured"},status_code=503)
            supplied=request.headers.get("authorization","")
            if not hmac.compare_digest(supplied.encode(),("Bearer "+cfg.cron_token).encode()):
                return JSONResponse({"detail":"Invalid or missing cron token"},status_code=401)
        # CRON_TOKEN_PATHS were already bearer-checked above; they must
        # also bypass the session-cookie check below, or a cron caller
        # with a valid token still gets "Sign in required" (bit
        # 2026-12-21: structural-0dte-ndx-capture was in
        # CRON_TOKEN_PATHS but missing from this public set, so the
        # first counted NDX capture was rejected). Deriving it from
        # CRON_TOKEN_PATHS keeps the two lists from drifting again.
        public=path in {"/","/health","/login","/simple","/api/simple","/api/simple/calendar","/api/simple/detail","/api/pick-check/auto","/api/admin/simple-archive-chunk","/api/admin/copy-archive-chunk","/api/admin/archive-trigger","/api/admin/archive-log","/api/admin/archive-coverage","/api/admin/archive-verify-samples","/api/admin/archive-prune-chunk","/api/admin/archive-prune-rearm","/api/admin/archive-prune-status","/api/admin/backtest-scalp","/api/admin/backtest-futures","/api/admin/chain-eod-snapshot","/api/admin/chain-open-snapshot","/api/admin/db-maintenance","/api/admin/db-maintenance-log","/api/admin/db-vacuum-full","/api/admin/db-vacuum-full-log","/api/admin/ema-a3-state","/api/admin/events-export","/api/admin/ice-shadow-export","/api/admin/predictive-zones-export","/api/admin/scanner-tm-ab-export","/api/admin/survivor-fill-verdict","/api/admin/daily-backfill","/api/admin/smoothers-rescore","/api/admin/smoothers-history-backfill","/api/admin/smoothers-board","/api/alpaca-stream-status","/api/option-stream-parity","/api/tradermatrix-intel","/api/tradermatrix-intel/refresh","/api/tradermatrix-intel/web-scrape","/api/traderspost-skips","/api/brake-shadow","/api/live-combo-scorecard","/api/iceberg-scorecard","/api/iceberg-status","/api/ice-shadow-status","/api/scanner-shadow-scorecard"} or path in CRON_TOKEN_PATHS or path.startswith("/static/")
        # These exact routes enforce independent scoped credentials in their handlers.
        integration=(path=="/hooks/native/morning" or bool(re.fullmatch(r"/hooks/native/morning/[^/]+",path)) or path=="/api/integrations/context" or bool(re.fullmatch(r"/hooks/projects/futures/[^/]+/(mnq|mgc)",path)) or path=="/api/webhooks/tradingview/master-suite")
        # 2026-10-23: worker roles (collector/engine) serve ONLY /health.
        # Previously only private routes 404'd on workers, so the public
        # archive/backtest/scrape endpoints could run inside the trading
        # engine process if its service ever got a domain.
        if cfg.role not in {"all","web"} and path!="/health":
            return JSONResponse({"detail":"Worker service"},status_code=404)
        public=public or integration
        if not public:
            if not cfg.password:
                return JSONResponse({"detail":"Set COMPASS_PASSWORD in Railway to unlock the private workspace"},status_code=503)
            try:
                token=serializer.loads(request.cookies.get("compass_session",""),max_age=86400)
                if token!="owner": raise BadSignature("invalid")
            except (BadSignature,SignatureExpired):
                if path.startswith("/api/"): return JSONResponse({"detail":"Sign in required"},status_code=401)
                return RedirectResponse("/login",status_code=303)
        if request.method=="POST":
            origin=request.headers.get("origin")
            # Admin endpoints are session-authenticated; the origin check
            # breaks same-origin form POSTs through Railway's proxy.
            if origin and not path.startswith("/api/admin/") and urlparse(origin).netloc!=request.headers.get("host"):
                return JSONResponse({"detail":"Invalid origin"},status_code=403)
            # The NDX capture POST carries per-strike OI for the whole
            # NDXP chain (hundreds of strikes) and can exceed the
            # generic 16 KB cap; it is cron-token gated above.
            try: size=int(request.headers.get("content-length","0"))
            except ValueError: return JSONResponse({"detail":"Invalid content length"},status_code=400)
            if size>(131072 if path=="/api/native/smoothers/config" else 262144 if path=="/api/admin/structural-0dte-ndx-capture" else 65536 if path=="/api/tradermatrix-intel/web-scrape" else 32768 if path.startswith("/hooks/native/morning") else 16384):
                return JSONResponse({"detail":"Request too large"},status_code=413)
        response=await call_next(request)
        response.headers["X-Content-Type-Options"]="nosniff"
        response.headers["X-Frame-Options"]="DENY"
        response.headers["Referrer-Policy"]="no-referrer"
        # Static assets are versionless but immutable per deploy; no-store on
        # them re-downloaded ~550 KB on every dashboard load.
        response.headers["Cache-Control"]="public, max-age=3600" if path.startswith("/static/") else "no-store"
        response.headers["Content-Security-Policy"]="default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; frame-ancestors 'none'"
        return response

    @app.get("/health")
    def health():
        # In-process liveness ONLY — never touch the database here.
        # 2026-12-19: this handler used to run SELECT 1 through the shared
        # pool (store.py: pool 10+10, pool_timeout 10s). The collector's
        # writer lanes hold every pooled connection for tens of seconds
        # whenever Postgres stalls (checkpoint write phases of 31-37s;
        # 2026-12-18 futures batch writes to 24.9s, lock-timeout retries),
        # so the health checkout timed out and Railway reported a live
        # process as "Deployment unresponsive" — 33 emails, and two
        # deployments stopped at this gate on 2026-12-18. Worker roles
        # serve ONLY this route, so it must answer from the process
        # itself. Database health stays observable where it belongs: the
        # storage-health rows and /api/state on the web role.
        # 2026-12-20: the hit is counted for the per-minute probe summary
        # (see health_probe above); the response body is unchanged.
        _t0=time.perf_counter()
        body={"status":"ok","service":"market-compass","role":cfg.role,"mode":"SIMULATED",
                "revision":os.environ.get("COMPASS_REVISION","unknown"),
                "cron_token":bool(cfg.cron_token)}
        _record_health_hit((time.perf_counter()-_t0)*1000.0)
        return body

    @app.get("/login",response_class=HTMLResponse)
    def login_page():
        html=(root/"static"/"login.html").read_text()
        if not cfg.password:
            html=html.replace("Your markets. One shared view.","Setup required: set COMPASS_PASSWORD (16+ characters) in the Railway dashboard service variables.")
        return html

    @app.get("/simple",response_class=HTMLResponse)
    def simple_public():
        # Public, view-only results page. No login. Only the Simple
        # aggregations are reachable without auth; everything else stays
        # behind the access password.
        return (root/"static"/"simple-public.html").read_text()

    @app.post("/login")
    async def login(request:Request):
        # 2026-10-23: behind Railway's proxy request.client.host is the proxy
        # itself, so the per-address limiter was global: ten bad passwords
        # from anyone locked the owner out. uvicorn now runs with
        # --proxy-headers so client.host is the real peer; fall back to the
        # first X-Forwarded-For hop if the header is present anyway.
        fwd=request.headers.get("x-forwarded-for","").split(",")[0].strip()
        addr=fwd or (request.client.host if request.client else "unknown")
        now=time.time()
        attempts=[t for t in failures.get(addr,[]) if now-t<300]
        failures[addr]=attempts
        if len(failures)>10000:
            for k in [k for k,v in failures.items() if not any(now-t<300 for t in v)]: failures.pop(k,None)
        if len(attempts)>=10: raise HTTPException(429,"Wait five minutes before trying again")
        try: data=await request.json()
        except Exception: raise HTTPException(400,"Invalid JSON body")
        value=str((data or {}).get("password",""))
        if not cfg.password or not hmac.compare_digest(value,cfg.password):
            failures[addr].append(now)
            raise HTTPException(401,"Incorrect access password")
        failures.pop(addr,None)
        response=JSONResponse({"ok":True})
        response.set_cookie("compass_session",serializer.dumps("owner"),max_age=86400,
            httponly=True,secure=not cfg.local,samesite="strict")
        return response

    @app.post("/logout")
    def logout():
        r=JSONResponse({"ok":True})
        r.delete_cookie("compass_session")
        return r

    @app.get("/",response_class=HTMLResponse)
    def simple_home(): return (root/"static"/"simple-public.html").read_text()

    @app.get("/detailed",response_class=HTMLResponse)
    def dashboard(): return (root/"static"/"index.html").read_text()

    @app.get("/chart",response_class=HTMLResponse)
    def chart_page(): return (root/"static"/"chart.html").read_text()

    # The dashboard snapshot is split into two tiers to keep the 3-second
    # poll small enough to parse and render without blocking the main thread.
    # Fast tier (/api/state): header, quotes, positions, live status.
    # Slow tier (/api/state/studies): study reports, matrices, full lists.
    # Shapes are identical to the old monolith; the frontend merges them.
    def snapshot_fast():
        now=time.time()
        markets={"equities":is_open(now),"futures":is_open(now,True)}
        with db.tx() as c:
            health=list(db.prefix(c,"health:").values())
            workers=db.prefix(c,"worker:")
            quotes=db.prefix(c,"quote:")
            collected_symbols=data_symbols(db,c,cfg,now)
            now=time.time()
            watch={k[6:]:{**q,"age":round(now-q["ts"],2)} for k,q in quotes.items()
                if k[6:] in collected_symbols or "@" in k}
            from .quote_coverage import stock_archive_health
            health.append(stock_archive_health(c,collected_symbols,quotes,now,markets['equities']))
            health=decorate_health(health,workers,markets,now)
            checks=quote_checks(collected_symbols,configured(cfg),{k[6:]:q for k,q in quotes.items()},
                db.recent(c,"mapping",limit=100),markets,now,active_selection(db,c,cfg,now))
            from .paper_risk import snapshot as paper_risk_snapshot
            from .operating_mode import policy, paper_message
            all_positions=list(db.prefix(c,"position:").values())
            # The fast tier polls every 3s: ship open positions plus recent
            # history only. Nothing renders the full lifetime list (the
            # terminal blotter reads `trades`), and unbounded growth here
            # was inflating every poll.
            cutoff=now-7*86400
            positions=[p for p in all_positions
                       if p.get("status")=="open" or p.get("entered_at",0)>=cutoff]
            # Bounded in SQL (Store.recent_trades): this poll used to pull
            # every trade since inception into Python to slice 100.
            trades=db.recent_trades(c,limit=100)
            # The engine writes its live operating policy to the shared DB on
            # every tick; prefer it over this service's own config so the
            # dashboard banner reflects what is actually paper trading.
            eng_policy=db.get(c,"operating_policy",{}) or {}
            if (isinstance(eng_policy,dict) and "paper_entries_enabled" in eng_policy
                    and now-eng_policy.get("at",0)<300):
                live_policy=eng_policy
            else:
                # Engine policy missing or stale: this service cannot know the
                # live paper state, so mark it and let the UI withhold the
                # paused claim rather than asserting it.
                live_policy=policy(cfg); live_policy["stale"]=True
            return {"asof":now,"asof_ct":clock(now),"mode":"SIMULATED","operating_policy":live_policy,"markets":markets,
                "health":health,"workers":workers,"quotes":watch,
                "quote_checks":checks,"delivery":outbox_status(db,c,now),
                "futures":{"session":futures_session(now),"selected":active_selection(db,c,cfg,now),
                    "contracts":list(db.prefix(c,"contract:").values()),
                    "history":sorted(db.prefix(c,"recovery:futures:").values(),key=lambda p:p.get("at",0),reverse=True)[:3]},
                "positions":positions,"trades":trades,
                "alerts":[{**row,"presentation":alert_identity(row,now)} for row in db.recent(c,"alert",limit=10) if cfg.paper_trading or not paper_message(row)],
                "flow":db.recent(c,"flow",limit=10),
                "risk":{"paper_portfolios":paper_risk_snapshot(db,c,cfg,now),
                    "legacy_combined":db.prefix(c,"risk:")},
                "limits":{"scope":"Each paper portfolio separately (paper-portfolios-v2)","risk_per_trade":cfg.risk,"max_positions":3,"max_entries":cfg.max_entries}}

    def snapshot_slow():
        now=time.time()
        with db.tx() as c:
            from .operating_mode import paper_message
            matrix={k:{field:value for field,value in v.items() if field!="data"} for k,v in db.prefix(c,"matrix:").items()}
            now=time.time()
            for item in matrix.values():
                if 'strikes' in item:
                    item['strikes']=[{k:v for k,v in row.items() if not k.endswith('_cells')} for row in item['strikes']]
                stamp=item.get("source_ts")
                item["source_asof"]=clock(stamp)
                item["fetched_at"]=clock(item.get("received"))
                item["source_age"]=round(now-stamp,1) if stamp is not None else None
                from .vendor_freshness import confirmation, context_check
                item['confirmation']=confirmation(item,now)
                item['context']=context_check(item,now)
                item["freshness"]=item['confirmation']['status']
                if 'recovery' in item:
                    from .flow_recovery import freshness as flow_freshness
                    item['flow_freshness']=flow_freshness(item,now)
            data={"storage":storage_snapshot(db,c,now),
                "scanner":scanner_snapshot(db,c,cfg,now),
                "projects":projects_snapshot(db,c,cfg,now),
                "obsidian":obsidian_snapshot(db,c,now),
                "forward_acceptance":db.get(c,"forward-acceptance-v1:report",{}),
                "tm_study":{**db.get(c,'tm-study-v1:report',{}),'worker':db.get(c,'tm-study-v1:worker',{})},
                "swing_study":{**db.get(c,'swing-flow-study-v1:report',{}),'worker':db.get(c,'swing-flow-study-v1:worker',{})},
                "spy_study":{**db.get(c,'spy-plan-0dte-v1:report',{}),'worker':db.get(c,'spy-plan-0dte-v1:worker',{}),
                    'timeframes':{**db.get(c,'spy-timeframes-v1:report',{}),'worker':db.get(c,'spy-timeframes-v1:worker',{})}},
                "secondary":secondary_snapshot(db,c,now,clock=time.time),
                "setup_study":study_snapshot(db,c,cfg,now),
                "option_ideas":ideas_snapshot(db,c,cfg,now),
                "swing_ideas":swing_snapshot(db,c,cfg,now),
                "greek_diagnostics":{k[7:]:v for k,v in db.prefix(c,"greeks:").items()},
                "levels":{k[7:]:v for k,v in db.prefix(c,"levels:").items()},
                "exposure":{k[9:]:v for k,v in db.prefix(c,"exposure:").items()},
                "alerts":[{**row,"presentation":alert_identity(row,now)} for row in db.recent(c,"alert",limit=60) if cfg.paper_trading or not paper_message(row)],
                "flow":db.recent(c,"flow",limit=60),"matrix":matrix,
                "notes":["Quotes are sampled up to 4 Hz; minute-bar decisions, not tick-perfect execution.",
                    "GEX/VEX are OI-based proxies. Open interest is daily; dealer inventory is unobserved.",
                    "TraderMatrix matrix fields are normalized from paid responses; flow rows follow the official schema and await open-session verification.",
                    "Large prints cover selected contracts; not a full-market unusual-flow feed.",
                    "Scanner alerts join completed-bar structure, observed exposure levels and fresh vendor flow. No profitability claim.",
                    "No execution adapter, broker order route, partial exits or runners."]}
            from .research_admin import snapshot as research_admin_snapshot
            data['research_admin']=research_admin_snapshot(db,c,cfg,{"asof":now})
            return data

    def snapshot():
        # Full snapshot for server-side consumers: merge both tiers,
        # preferring the slow tier's full alert/flow lists over the fast
        # tier's recent slices.
        slow=snapshot_slow()
        fast=snapshot_fast()
        data={**slow,**fast,"alerts":slow["alerts"],"flow":slow["flow"]}
        return data

    from .snapshot_cache import SnapshotCache
    dashboard_cache = SnapshotCache()
    studies_cache = SnapshotCache(ttl=300)
    simple_cache = SnapshotCache(ttl=60, stale_on_error=True,
                                 background_refresh=True)

    @app.get("/api/state")
    def get_state(): return dashboard_cache.get(snapshot_fast)

    @app.get("/api/state/studies")
    def get_state_studies(): return studies_cache.get(snapshot_slow)

    @app.get('/api/research-admin')
    def get_research_admin(download:bool=False):
        headers={'Content-Disposition':'attachment; filename="compass-research-status.json"'} if download else None
        return JSONResponse(snapshot_slow()['research_admin'],headers=headers)

    @app.get("/api/setup-study")
    def get_setup_study():
        with db.tx() as c: return study_snapshot(db,c,cfg,time.time())

    @app.get("/api/calendar")
    def get_calendar(month: str = None):
        from .calendar_pnl import month_calendar
        with db.tx() as c:
            return month_calendar(db, c, month, cfg.dashboard_cutoff)

    @app.get('/api/session-gaps')
    def get_session_gaps(asset:str=Query('future',pattern=r'^(future|option)$'),
            scope:str=Query('cash',pattern=r'^(cash|full)$'),
            session_day:str|None=Query(None,pattern=r'^\d{4}-\d{2}-\d{2}$'),
            limit:int=Query(100,ge=1,le=100),cursor:str=Query('',max_length=1024)):
        from .session_gaps import window, totals, gap_page
        now=time.time()
        try:
            with db.tx() as c:
                page=gap_page(c,now,asset=asset,session_day=session_day,limit=limit,cursor=cursor,scope=scope)
                return {**page,'summary':totals(c,window(page['asof'],page['day'],asset,scope))}
        except (ValueError,OverflowError) as error:raise HTTPException(400,str(error)) from error

    @app.get('/api/tm-study')
    def get_tm_study():
        with db.tx() as c:
            return {**db.get(c,'tm-study-v1:report',{}),'worker':db.get(c,'tm-study-v1:worker',{})}

    @app.get('/api/apex-magnets')
    def get_apex_magnets():
        from .apex_magnet import display
        with db.tx() as c:
            return display(db,c,time.time())

    @app.get('/api/apex-magnets/hit-rates')
    def get_apex_hit_rates(lookback_days:int=Query(14,ge=1,le=90)):
        from .apex_magnet import hit_rates
        with db.tx() as c:
            return hit_rates(db,c,time.time(),lookback_days=lookback_days)

    @app.get('/api/tape-confirmed')
    def get_tape_confirmed():
        from .tape_confirmed import display
        with db.tx() as c:
            return display(db,c,time.time())

    @app.get('/api/flow-pulse')
    def get_flow_pulse():
        from .flow_pulse import display
        with db.tx() as c:
            return display(db,c,time.time())

    @app.get('/api/day-digest')
    def get_day_digest():
        # End-of-day summary, one section per signal type. Read-only.
        from .day_digest import assemble
        with db.tx() as c:
            return assemble(db,c,time.time())

    @app.get('/api/subscription-slots')
    def get_subscription_slots():
        # Diagnostic: what's filling the Massive option subscription slots.
        # Shows active vs requested vs background breakdown.
        with db.tx() as c:
            report = db.get(c,'options:subscriptions',{})
            return {
                "at": report.get("at"),
                "capacity": report.get("capacity"),
                "total_selected": len(report.get("symbols",[])),
                "active_contracts": report.get("active_contracts"),
                "active_symbols": report.get("active_symbols",[]),
                "active_missing": report.get("active_missing",[]),
                "requested_ideas": report.get("requested_ideas"),
                "waiting_ideas": report.get("waiting_ideas"),
                "symbols": report.get("symbols",[]),
            }

    @app.get('/api/simple')
    def get_simple():
        # Plain-English scoreboards + drill-downs. Read-only.
        # Through SnapshotCache (Task 003 item 7): summary() runs five
        # prefix scans plus a Config() rebuild, and this route is
        # public — every hit used to rescan. Bursts share one build.
        # The simple cache runs a 60s TTL with serve-stale-on-error:
        # the build is heavy (tens of seconds under DB load), and a
        # failed refresh must return the last good payload as valid
        # JSON rather than a 500 — the public page and the cockpit
        # assembler both parse this route (2026-12-11 fix).
        # Since 2026-12-16 it also runs stale-while-revalidate
        # (background_refresh): once a payload exists, a request never
        # waits for the rebuild — an expired payload is served at once
        # and a single-flight background thread refreshes behind it,
        # so a returning visitor no longer pays the ~40s cold build
        # that the first post-TTL request used to absorb.
        def build():
            from .simple import summary
            with db.tx() as c:
                return summary(db, c, time.time())
        return simple_cache.get(build)

    @app.get('/api/simple/calendar')
    def get_simple_calendar(request: Request):
        # P&L / counts per day per type for a month. Read-only.
        from .simple import calendar
        from datetime import datetime
        from zoneinfo import ZoneInfo
        month = (request.query_params.get('month') or '').strip()  # YYYY-MM
        try:
            year, mon = [int(x) for x in month.split('-')]
            assert 1 <= mon <= 12
        except (ValueError, AssertionError):
            now_c = datetime.fromtimestamp(time.time(), ZoneInfo('America/Chicago'))
            year, mon = now_c.year, now_c.month
        with db.tx() as c:
            return calendar(db,c,time.time(),year,mon)

    @app.get('/api/simple/detail')
    def get_simple_detail(type: str = Query(...), name: str = Query(...)):
        # Level 3: per-ticker weeks, per-method trades, per-direction tracks,
        # per-pattern setups, per-plan/alert lists. Read-only.
        from .simple import detail
        with db.tx() as c:
            d = detail(db, c, time.time(), type, name)
        if d is None:
            raise HTTPException(400, 'unknown detail type')
        return d

    @app.get('/ideas', response_class=HTMLResponse)
    def ideas_page():
        # Standalone Ideas page: swing ideas (1-21 DTE) that also go to Discord #ideas.
        # Server-rendered (CSP blocks inline scripts).
        from .option_ideas import ideas as ideas_tbl
        from sqlalchemy import select, desc
        from datetime import datetime
        from zoneinfo import ZoneInfo
        cards = ""
        try:
            with db.tx() as c:
                rows = c.execute(
                    select(ideas_tbl).order_by(desc(ideas_tbl.c.created)).limit(50)
                ).mappings().all()
                for r in rows:
                    p = r.get("payload") or {}
                    contract = p.get("contract", {})
                    signal = p.get("signal", {})
                    side = (signal.get("side") or "").lower()
                    badge_cls = "long" if side == "long" else "short" if side == "short" else ""
                    dt = datetime.fromtimestamp(r.get("created", 0), ZoneInfo("America/Chicago"))
                    dt_str = dt.strftime("%m/%d %H:%M CT")
                    detail = ""
                    if contract.get("symbol"):
                        detail += " · " + str(contract["symbol"])
                    if contract.get("strike"):
                        detail += " · $%s %s" % (contract["strike"], (contract.get("type") or "").upper())
                    if contract.get("expiry"):
                        detail += " · exp " + str(contract["expiry"])
                    reason = signal.get("reason") or ""
                    reason_html = '<div style="font-size:.9em;color:#aaa">%s</div>' % reason if reason else ""
                    cards += (
                        '<div class="card"><h3>%s '
                        '<span class="badge %s">%s</span>'
                        '<span class="badge" style="background:#222;color:#aaa">%s</span></h3>'
                        '<div class="meta">%s%s</div>%s</div>'
                        % (r.get("underlying"), badge_cls, (signal.get("side") or "").upper(),
                           r.get("status"), dt_str, detail, reason_html))
                if not cards:
                    cards = '<p style="color:#666">No ideas yet.</p>'
        except Exception as e:
            cards = '<p style="color:#f77">Error loading ideas.</p>'
        return """<!DOCTYPE html><html><head><meta charset="utf-8">
<title>Compass Ideas</title>
<style>body{background:#0a0a0a;color:#e0e0e0;font-family:system-ui,sans-serif;max-width:800px;margin:40px auto;padding:0 20px}
h1{font-size:1.4em;border-bottom:1px solid #333;padding-bottom:10px}
.card{background:#141414;border:1px solid #2a2a2a;border-radius:8px;padding:16px;margin:12px 0}
.card h3{margin:0 0 6px;font-size:1em}
.meta{color:#888;font-size:.85em;margin-bottom:8px}
.badge{display:inline-block;padding:2px 8px;border-radius:4px;font-size:.8em;margin-right:6px}
.long{background:#1a3a1a;color:#7f7}.short{background:#3a1a1a;color:#f77}
a{color:#888}</style></head><body>
<h1>Option Ideas <span style="font-size:.6em;color:#666">1-21 DTE swings</span></h1>
""" + cards + """
<p><a href="/detailed">← Back to workspace</a></p>
</body></html>"""

    @app.get('/admin', response_class=HTMLResponse)
    def admin_page():
        return """<!DOCTYPE html><html><head><meta charset="utf-8">
<title>Compass Admin</title>
<style>body{background:#0a0a0a;color:#e0e0e0;font-family:system-ui,sans-serif;max-width:600px;margin:40px auto;padding:0 20px}
h1{font-size:1.4em;border-bottom:1px solid #333;padding-bottom:10px}
.card{background:#141414;border:1px solid #2a2a2a;border-radius:8px;padding:20px;margin:16px 0}
.card h2{margin:0 0 8px;font-size:1.1em}
.card p{color:#999;font-size:.9em;margin:0 0 12px}
button{background:#c0392b;color:#fff;border:none;border-radius:6px;padding:10px 20px;font-size:1em;cursor:pointer}
button:hover{background:#e74c3c}
a{color:#888}</style></head><body>
<h1>Compass Admin</h1>
<div class="card"><h2>Reset futures paper book</h2>
<p>Clears all ICT futures paper trades, open positions, and the risk ledger. Starts a fresh sample. The paper_decision audit log is preserved. <strong>This cannot be undone.</strong></p>
<form method="post" action="/api/admin/reset-futures-paper">
<input type="hidden" name="confirm" value="reset-futures-paper">
<button type="submit">Reset futures paper</button></form></div>
<p><a href="/detailed">← Back to workspace</a></p>
</body></html>"""

    @app.get('/api/admin/s3-test')
    def get_s3_test():
        """Test S3 archive connectivity. Admin-only (not in public set)."""
        import os
        required = ['ARCHIVE_BUCKET', 'ARCHIVE_ENDPOINT', 'ARCHIVE_REGION',
                    'ARCHIVE_ACCESS_KEY_ID', 'ARCHIVE_SECRET_ACCESS_KEY']
        missing = [k for k in required if not os.environ.get(k)]
        if missing:
            return {'ok': False, 'missing': missing}
        try:
            import boto3
            from botocore.config import Config as BotoConfig
            client = boto3.client('s3',
                endpoint_url=os.environ['ARCHIVE_ENDPOINT'],
                region_name=os.environ['ARCHIVE_REGION'],
                aws_access_key_id=os.environ['ARCHIVE_ACCESS_KEY_ID'],
                aws_secret_access_key=os.environ['ARCHIVE_SECRET_ACCESS_KEY'],
                config=BotoConfig(connect_timeout=5, read_timeout=10,
                    retries={'mode': 'standard', 'max_attempts': 2}))
            bucket = os.environ['ARCHIVE_BUCKET']
            # Test: list objects (read-only check)
            resp = client.list_objects_v2(Bucket=bucket, MaxKeys=1)
            # Test: write and delete a small test object
            test_key = '_compass-connectivity-test'
            client.put_object(Bucket=bucket, Key=test_key, Body=b'test')
            client.delete_object(Bucket=bucket, Key=test_key)
            return {'ok': True, 'bucket': bucket,
                    'endpoint': os.environ['ARCHIVE_ENDPOINT'],
                    'region': os.environ['ARCHIVE_REGION']}
        except Exception as e:
            return {'ok': False, 'error': str(e)[:500]}

    @app.get('/api/admin/archive-dry-run')
    def get_archive_dry_run():
        """Show archive retention policies. Admin-only, dry-run only.
        Exact row counts timeout on the 133M-row events table, so this
        returns the policies and known table sizes instead."""
        from .archive_prune import EVENT_POLICY, STUDY_POLICY
        return {'ok': True,
                'note': 'Exact counts timeout on 133M-row events table. '
                        'From Postgres dashboard 2026-10-10: events=103.6GB/133.5M rows. '
                        'Policies below show what would be archived per retention.',
                'event_policies': {k: {'kinds': v['kinds'],
                                       'retention_days': v['retention_days'],
                                       'requires_archive': v['requires_archive']}
                                   for k, v in EVENT_POLICY.items()},
                'study_policies': [{'name': s['name'], 'retention_days': s['retention_days']}
                                   for s in STUDY_POLICY]}

    # Archive export background task state
    _archive_state = {'running': False, 'started_at': None, 'result': None, 'error': None}

    @app.post('/api/admin/archive-start')
    @app.get('/api/admin/archive-start')
    def post_archive_start():
        """Start archive export to R2 in background. Admin-only."""
        import threading
        if _archive_state['running']:
            return {'ok': False, 'error': 'Archive already running'}
        _archive_state['running'] = True
        _archive_state['started_at'] = time.time()
        _archive_state['result'] = None
        _archive_state['error'] = None

        def _run():
            try:
                from .archive_object import main as archive_main
                import io
                from contextlib import redirect_stdout
                buf = io.StringIO()
                with redirect_stdout(buf):
                    archive_main()
                _archive_state['result'] = buf.getvalue()[-2000:]
            except Exception as e:
                _archive_state['error'] = str(e)[:1000]
            finally:
                _archive_state['running'] = False

        threading.Thread(target=_run, daemon=True).start()
        return {'ok': True, 'started': True}

    @app.get('/api/admin/archive-status')
    def get_archive_status():
        """Check archive export progress. Admin-only."""
        return {'ok': True, **_archive_state}

    _simple_archive_state = {'running': False, 'started_at': None,
                             'result': None, 'error': None}

    @app.post('/api/admin/simple-archive-start')
    @app.get('/api/admin/simple-archive-start')
    def post_simple_archive_start():
        """Start simple archive (no safety checks). Admin-only."""
        import threading
        if _simple_archive_state['running']:
            return {'ok': False, 'error': 'Already running'}
        _simple_archive_state.update(running=True, started_at=time.time(),
                                     result=None, error=None)

        def _run():
            try:
                from .simple_archive import run_simple_archive, _s3_client
                import os
                client = _s3_client()
                bucket = os.environ['ARCHIVE_BUCKET']
                result = run_simple_archive(db, client, bucket)
                _simple_archive_state['result'] = result
            except Exception as e:
                import traceback
                _simple_archive_state['error'] = str(e)[:2000] + "\n" + traceback.format_exc()[-2000:]
            finally:
                _simple_archive_state['running'] = False

        threading.Thread(target=_run, daemon=True).start()
        return {'ok': True, 'started': True}

    @app.get('/api/admin/simple-archive-status')
    def get_simple_archive_status():
        """Check simple archive progress. Admin-only."""
        return {'ok': True, **_simple_archive_state}

    @app.post('/api/admin/simple-archive-chunk')
    @app.get('/api/admin/simple-archive-chunk')
    def post_simple_archive_chunk():
        """Process one chunk (20 batches) of the archive synchronously.
        Admin-only. Safe to call repeatedly - resumes from DB progress.
        Returns immediately with results (no background thread)."""
        from .simple_archive import run_archive_chunk, _s3_client
        import os
        try:
            client = _s3_client()
            bucket = os.environ['ARCHIVE_BUCKET']
            result = run_archive_chunk(db, client, bucket, max_batches=20)
            return {'ok': True, **result}
        except Exception as e:
            # 2026-10-15: Don't return tracebacks - leaks internal details.
            # Log full traceback server-side, return generic error.
            import logging
            logging.getLogger('uvicorn.error').exception('simple-archive-chunk failed')
            return {'ok': False, 'error': 'Archive chunk failed. Check server logs.'}

    @app.post('/api/admin/copy-archive-chunk')
    @app.get('/api/admin/copy-archive-chunk')
    def post_copy_archive_chunk():
        """Process up to 6 (kind, week) chunks via COPY. Public for cron.
        Each call exports whole weeks using COPY TO STDOUT (fast).
        Safe to call repeatedly; resumes from DB progress."""
        from .copy_archive import run_copy_chunk, _s3_client
        import os
        try:
            client = _s3_client()
            bucket = os.environ['ARCHIVE_BUCKET']
            result = run_copy_chunk(db, client, bucket, max_months=6)
            return {'ok': True, **result}
        except Exception as e:
            # 2026-10-15: Don't return tracebacks - leaks internal details.
            import logging
            logging.getLogger('uvicorn.error').exception('copy-archive-chunk failed')
            return {'ok': False, 'error': 'Archive chunk failed. Check server logs.'}

    @app.post('/api/admin/chain-eod-snapshot')
    def post_chain_eod_snapshot(date: str = None):
        """Start today's end-of-day option-chain snapshot (chain_eod
        archive; see compass/chain_eod.py). Cron-token gated. Returns
        immediately; the run proceeds in the background and is idempotent
        per date — poll GET for the manifest."""
        from .chain_eod import start_snapshot_background
        try:
            return start_snapshot_background(db, cfg, date_str=date)
        except Exception:
            import logging
            logging.getLogger('uvicorn.error').exception('chain-eod-snapshot start failed')
            return {'ok': False, 'error': 'Snapshot start failed. Check server logs.'}

    @app.get('/api/admin/chain-eod-snapshot')
    def get_chain_eod_snapshot(date: str = None):
        """Read one day's snapshot manifest (per-symbol outcomes, totals)."""
        from .chain_eod import read_manifest
        from .market import day as _day
        try:
            return {'ok': True, **read_manifest(db, date or _day(time.time()))}
        except Exception:
            import logging
            logging.getLogger('uvicorn.error').exception('chain-eod-snapshot read failed')
            return {'ok': False, 'error': 'Snapshot manifest read failed. Check server logs.'}

    @app.post('/api/admin/chain-open-snapshot')
    def post_chain_open_snapshot(date: str = None):
        """Start today's morning option-chain snapshot (chain_open
        archive; see compass/chain_open.py). Cron-token gated. Returns
        immediately; the run proceeds in the background and is idempotent
        per date — poll GET for the manifest."""
        from .chain_open import start_snapshot_background
        try:
            return start_snapshot_background(db, cfg, date_str=date)
        except Exception:
            import logging
            logging.getLogger('uvicorn.error').exception('chain-open-snapshot start failed')
            return {'ok': False, 'error': 'Snapshot start failed. Check server logs.'}

    @app.get('/api/admin/chain-open-snapshot')
    def get_chain_open_snapshot(date: str = None):
        """Read one day's morning snapshot manifest (per-symbol outcomes,
        totals)."""
        from .chain_open import read_manifest
        from .market import day as _day
        try:
            return {'ok': True, **read_manifest(db, date or _day(time.time()))}
        except Exception:
            import logging
            logging.getLogger('uvicorn.error').exception('chain-open-snapshot read failed')
            return {'ok': False, 'error': 'Snapshot manifest read failed. Check server logs.'}

    @app.post('/api/admin/structural-0dte-ndx-capture')
    def post_structural_0dte_ndx_capture(payload: dict):
        """Store one morning NDXP open-interest capture for the
        Structural 0DTE shadow (registration 2026-12-17; see
        compass/structural_0dte.py). Cron-token gated. The capture
        cron pulls OPRA statistics itself and posts the per-strike
        OI + the frozen NDX/QQQ prior-close ratio; the engine reads
        the stored row when it builds NDX's day state. Idempotent
        per date."""
        from .structural_0dte import NDX_CAPTURE_PREFIX, validate_capture
        try:
            ok, err = validate_capture(payload)
            if not ok:
                return {'ok': False, 'error': 'invalid capture: ' + err}
            with db.tx() as c:
                db.put(c, NDX_CAPTURE_PREFIX + payload['date'], payload)
            return {'ok': True, 'date': payload['date'],
                    'strikes': len(payload['oi'])}
        except Exception:
            import logging
            logging.getLogger('uvicorn.error').exception(
                'structural-0dte ndx capture store failed')
            return {'ok': False,
                    'error': 'Capture store failed. Check server logs.'}

    @app.get('/api/admin/structural-0dte-ndx-capture')
    def get_structural_0dte_ndx_capture(date: str = None):
        """Read back one stored NDXP capture (verification)."""
        from .market import day as _day
        from .structural_0dte import NDX_CAPTURE_PREFIX
        try:
            with db.tx() as c:
                row = db.get(c, NDX_CAPTURE_PREFIX
                             + (date or _day(time.time())))
            return {'ok': True, 'capture': row}
        except Exception:
            import logging
            logging.getLogger('uvicorn.error').exception(
                'structural-0dte ndx capture read failed')
            return {'ok': False,
                    'error': 'Capture read failed. Check server logs.'}

    @app.get('/api/admin/events-export')
    def get_events_export(kind: str = None, symbol: str = None,
                          since: float = None, until: float = None,
                          after_id: int = 0, limit: int = 100):
        """Paged raw event reads (cron-token gated). Added 2026-10-31 so
        research jobs can pull the payloads no endpoint served before —
        chain_eod per-(date, symbol) chains and native_premium quote
        paths (the Smoothers archive re-score / cutoff curve were both
        blocked on exactly this). kind is required; page by feeding the
        returned next_after_id back as after_id until it comes back
        null. Payloads can be large (a chain_eod event is ~100 KB), so
        the page size is capped at 200."""
        import logging
        import re as _re
        if not kind or not _re.fullmatch(r'[a-z0-9_]{1,40}', kind):
            return JSONResponse({'ok': False, 'error': 'A valid kind is required'}, status_code=400)
        if after_id < 0 or not 1 <= limit <= 200:
            return JSONResponse({'ok': False, 'error': 'after_id must be >= 0 and limit 1-200'}, status_code=400)
        try:
            with db.tx() as c:
                rows = db.export_events(c, kind, symbol=symbol, since=since,
                                        until=until, after_id=after_id, limit=limit)
            return {'ok': True, 'kind': kind, 'count': len(rows),
                    'next_after_id': rows[-1]['id'] if len(rows) == limit else None,
                    'rows': rows}
        except Exception:
            logging.getLogger('uvicorn.error').exception('events-export failed')
            return {'ok': False, 'error': 'Events export failed. Check server logs.'}

    @app.post('/api/admin/ema-a3-state')
    async def post_ema_a3_state(request: Request):
        """Store the EMA Pullback A3 nightly signal-ledger state
        (cron-token gated, CRON_TOKEN_PATHS). The nightly scan that
        runs outside the engine (goal ema-pullback-a3-small-shares-
        account) computes the frozen-rules signals for Josh's MANUAL
        $2,600 shares account, forward-scores the posted signals on
        the backtest's exit ruler, and POSTs the whole ledger here;
        the Simple page's Swings block reads it back from the
        'ema_a3:state' row. Display only — nothing consumes it for
        order generation. Schema-checked and size-bounded; malformed
        payloads are rejected, never stored."""
        try:
            payload = await request.json()
        except Exception:
            return JSONResponse({'ok': False, 'error': 'Invalid JSON body'},
                                status_code=400)
        err = _ema_a3_state_error(payload)
        if err:
            return JSONResponse({'ok': False, 'error': err}, status_code=400)
        record = {k: payload.get(k) for k in
                  ("version", "as_of", "scan_date", "regime", "latest",
                   "positions", "history", "summary")}
        try:
            with db.tx() as c:
                db.put(c, "ema_a3:state", record)
            return {'ok': True, 'stored': True,
                    'scan_date': record.get("scan_date"),
                    'positions': len(record.get("positions") or [])}
        except Exception:
            import logging
            logging.getLogger('uvicorn.error').exception(
                'ema-a3-state store failed')
            return JSONResponse(
                {'ok': False, 'error': 'Store failed. Check server logs.'},
                status_code=500)

    @app.get('/api/admin/ema-a3-state')
    def get_ema_a3_state():
        """Read back the stored A3 ledger state (cron-token gated) —
        the same row the Simple page renders."""
        try:
            with db.tx() as c:
                st = db.get(c, "ema_a3:state")
            return {'ok': True, 'state': st}
        except Exception:
            import logging
            logging.getLogger('uvicorn.error').exception(
                'ema-a3-state read failed')
            return JSONResponse(
                {'ok': False, 'error': 'Read failed. Check server logs.'},
                status_code=500)

    @app.get('/api/admin/ice-shadow-export')
    def get_ice_shadow_export(variant: str = None, symbol: str = None,
                              side: str = None, since: float = None,
                              until: float = None, after_ts: float = None,
                              after_id: str = None, limit: int = 100):
        """Paged row-level reads of ice_shadow_fires_v1 (cron-token
        gated). Added 2026-11-02 for the ICE long-side forward
        registration (goal files/ice-longside-forward-registration-
        2026-11-02.md): /api/ice-shadow-status serves aggregates only,
        and the registration's decisive cuts (side x unit x session)
        need per-fire rows — variant, side, symbol, fire ts/session,
        entry reference and the +30/+60/+120m horizon resolutions.
        Fire ids are content hashes (not monotonic), so the cursor is
        the (fire_ts, id) pair: page by feeding the returned
        next_after_ts / next_after_id back until both come back null.
        Page size capped at 200, like events-export. Read-only."""
        import logging
        if variant is not None and variant not in ('base', 'max6rsi'):
            return JSONResponse({'ok': False, 'error': 'variant must be base or max6rsi'}, status_code=400)
        if side is not None and side not in ('long', 'short'):
            return JSONResponse({'ok': False, 'error': 'side must be long or short'}, status_code=400)
        if after_ts is not None and after_ts < 0:
            return JSONResponse({'ok': False, 'error': 'after_ts must be >= 0'}, status_code=400)
        if not 1 <= limit <= 200:
            return JSONResponse({'ok': False, 'error': 'limit must be 1-200'}, status_code=400)
        try:
            from . import ice_shadow
            with db.tx() as c:
                rows = ice_shadow.export_fires(
                    c, variant=variant, symbol=symbol, side=side,
                    since=since, until=until, after_ts=after_ts,
                    after_id=after_id, limit=limit)
            last = rows[-1] if len(rows) == limit else None
            return {'ok': True, 'count': len(rows),
                    'next_after_ts': last['fire_ts'] if last else None,
                    'next_after_id': last['id'] if last else None,
                    'rows': rows}
        except Exception:
            logging.getLogger('uvicorn.error').exception('ice-shadow-export failed')
            return {'ok': False, 'error': 'ICE shadow export failed. Check server logs.'}

    @app.get('/api/admin/predictive-zones-export')
    def get_predictive_zones_export(arm: str = None, family: str = None,
                                    symbol: str = None,
                                    since: float = None,
                                    until: float = None,
                                    after_ts: float = None,
                                    after_id: str = None,
                                    limit: int = 100):
        """Paged RAW record reads of the Predictive Zones shadow book
        (cron-token gated). Added 2026-12-14 (Josh: 'Build the export
        and list the trades'): the book's records are state rows under
        shadow:predictive-zones- — not events, excluded from /api/state
        snapshots — and /api/simple serves only scorecard() aggregates,
        so the book's figures (and its frozen January verdict) could
        never be recounted from its own rows. Rows come back exactly
        as stored; arm (A/C/C2) matches records whose that-arm is
        closed, family is 'control' or 'v1' (the records' entry_module
        'control' / 'hypothesis_v1'), since/until window on the
        record's close timestamp. Record ids are not monotonic, so the
        cursor is the (ts, id) pair: page by feeding the returned
        next_after_ts / next_after_id back until both come back null.
        Page size capped at 200, like events-export. Read-only."""
        import logging
        if arm is not None and arm not in ('A', 'C', 'C2'):
            return JSONResponse({'ok': False, 'error': 'arm must be A, C or C2'}, status_code=400)
        if family is not None and family not in ('control', 'v1',
                                                  'hypothesis_v1'):
            return JSONResponse({'ok': False, 'error': 'family must be control or v1'}, status_code=400)
        if after_ts is not None and after_ts < 0:
            return JSONResponse({'ok': False, 'error': 'after_ts must be >= 0'}, status_code=400)
        if since is not None and since < 0:
            return JSONResponse({'ok': False, 'error': 'since must be >= 0'}, status_code=400)
        if until is not None and until < 0:
            return JSONResponse({'ok': False, 'error': 'until must be >= 0'}, status_code=400)
        if not 1 <= limit <= 200:
            return JSONResponse({'ok': False, 'error': 'limit must be 1-200'}, status_code=400)
        try:
            from . import predictive_zones
            with db.tx() as c:
                rows = predictive_zones.export_records(
                    db, c, arm=arm, family=family, symbol=symbol,
                    since=since, until=until, after_ts=after_ts,
                    after_id=after_id, limit=limit)
            last = rows[-1] if len(rows) == limit else None
            return {'ok': True, 'count': len(rows),
                    'next_after_ts': (predictive_zones._export_ts(last)
                                      if last else None),
                    'next_after_id': last['id'] if last else None,
                    'rows': rows}
        except Exception:
            logging.getLogger('uvicorn.error').exception('predictive-zones-export failed')
            return {'ok': False, 'error': 'Predictive Zones export failed. Check server logs.'}

    @app.get('/api/admin/scanner-tm-ab-export')
    def get_scanner_tm_ab_export(since: float = None,
                                 after_started: float = None,
                                 after_id: str = None,
                                 limit: int = 100):
        """Paged RAW trial reads for the Scanner x TM A/B shadow
        (cron-token gated; registration 2026-12-14). The arms' records
        are setup-study trial payloads — B trials emit no events by
        design (alerted=False), so no events surface can recount them;
        this export is the readout's read path. Rows come back exactly
        as stored for every trial on a TM-covered symbol, in
        (started, id) order; page by feeding next_after_started /
        next_after_id back until both come back null. Page size capped
        at 200, like the sibling exports. Read-only."""
        import logging
        if since is not None and since < 0:
            return JSONResponse({'ok': False, 'error': 'since must be >= 0'}, status_code=400)
        if after_started is not None and after_started < 0:
            return JSONResponse({'ok': False, 'error': 'after_started must be >= 0'}, status_code=400)
        if not 1 <= limit <= 200:
            return JSONResponse({'ok': False, 'error': 'limit must be 1-200'}, status_code=400)
        try:
            from .setup_study import export_tm_ab
            with db.tx() as c:
                rows = export_tm_ab(c, since=since,
                                    after_started=after_started,
                                    after_id=after_id, limit=limit)
            last = rows[-1] if len(rows) == limit else None
            return {'ok': True, 'count': len(rows),
                    'next_after_started': last['started'] if last else None,
                    'next_after_id': last['id'] if last else None,
                    'rows': rows}
        except Exception:
            logging.getLogger('uvicorn.error').exception('scanner-tm-ab-export failed')
            return {'ok': False, 'error': 'Scanner TM A/B export failed. Check server logs.'}

    @app.get('/api/admin/daily-spread-export')
    def get_daily_spread_export(since: str = None, until: str = None,
                                after_date: str = None, limit: int = 100):
        """Paged RAW day-record reads of the Daily Spread paper book
        (cron-token gated). Added 2026-12-25 (Josh: 'Build the
        path'): the book's records are state rows under
        daily_spread:day: — not events, excluded from /api/state
        snapshots — and the engine's status row serves only the
        current day's ledger summary, so the book's figures could
        never be recounted from its own rows (blind spot documented
        2026-12-17; the same gap predictive-zones-export closed for
        that book). Rows come back exactly as stored, one per CT
        date in date order, alongside the stored ledger and its PF;
        since/until window on the record date. The cursor is the
        date itself: page by feeding the returned next_after_date
        back until it comes back null. Page size capped at 200,
        like the sibling exports. Read-only. Since 2026-12-30 the
        response also carries the shadow second-look lines
        (daily_spread:second_look: rows, same paging window) in
        'second_looks' — the registered forward measurement beside
        the book; the day rows and ledger are unchanged. Since
        2026-12-30 the response also carries the QQQ and IWM shadow
        arms (registrations frozen 2026-12-30) in 'index_arms':
        each arm's raw day rows, its own ledger/PF/verdict, and the
        frozen head-to-head comparison against this book — the arms
        never write to the parent's rows or ledger. Since
        2026-12-30 the response also carries the LoR3zz-spec shadow
        arm (registration frozen 2026-12-30) in 'lor3zz_arm': its
        raw day rows, its own ledger/PF/verdict, and the frozen
        head-to-head comparison against this book."""
        import logging
        from datetime import datetime as _dt
        for name, value in (('since', since), ('until', until),
                            ('after_date', after_date)):
            if value is not None:
                try:
                    _dt.strptime(value, '%Y-%m-%d')
                except (TypeError, ValueError):
                    return JSONResponse(
                        {'ok': False,
                         'error': f'{name} must be YYYY-MM-DD'},
                        status_code=400)
        if not 1 <= limit <= 200:
            return JSONResponse({'ok': False, 'error': 'limit must be 1-200'}, status_code=400)
        try:
            from . import daily_spread
            from . import daily_spread_second_look
            from . import daily_spread_index_arms
            from . import daily_spread_lor3zz_arm
            with db.tx() as c:
                rows = daily_spread.export_days(
                    db, c, since=since, until=until,
                    after_date=after_date, limit=limit)
                snap = daily_spread.ledger_snapshot(db, c)
                second_looks = \
                    daily_spread_second_look.export_second_looks(
                        db, c, since=since, until=until,
                        after_date=after_date, limit=limit)
                index_arms = {}
                for _sym in daily_spread_index_arms.SYMBOLS:
                    _arm_rows = daily_spread_index_arms.export_arm(
                        db, c, _sym, since=since, until=until,
                        after_date=after_date, limit=limit)
                    _today = (_arm_rows[-1].get('date')
                              if _arm_rows else None)
                    _snap = daily_spread_index_arms.arm_snapshot(
                        db, c, _sym, today=_today)
                    index_arms[_sym] = {
                        'rows': _arm_rows, 'count': len(_arm_rows),
                        'ledger': _snap['ledger'], 'pf': _snap['pf'],
                        'verdict': _snap.get('verdict'),
                        'head_to_head':
                            daily_spread_index_arms.head_to_head(
                                db, c, _sym)}
                _lz_rows = daily_spread_lor3zz_arm.export_arm(
                    db, c, since=since, until=until,
                    after_date=after_date, limit=limit)
                _lz_today = (_lz_rows[-1].get('date')
                             if _lz_rows else None)
                _lz_snap = daily_spread_lor3zz_arm.arm_snapshot(
                    db, c, today=_lz_today)
                lor3zz_arm = {
                    'rows': _lz_rows, 'count': len(_lz_rows),
                    'ledger': _lz_snap['ledger'],
                    'pf': _lz_snap['pf'],
                    'verdict': _lz_snap.get('verdict'),
                    'head_to_head':
                        daily_spread_lor3zz_arm.head_to_head(db, c)}
            last = rows[-1] if len(rows) == limit else None
            return {'ok': True, 'count': len(rows),
                    'next_after_date': (last.get('date')
                                        if last else None),
                    'rows': rows, 'ledger': snap['ledger'],
                    'pf': snap['pf'],
                    'second_looks': second_looks,
                    'second_look_count': len(second_looks),
                    'index_arms': index_arms,
                    'lor3zz_arm': lor3zz_arm}
        except Exception:
            logging.getLogger('uvicorn.error').exception('daily-spread-export failed')
            return {'ok': False, 'error': 'Daily Spread export failed. Check server logs.'}

    @app.post('/api/admin/survivor-fill-verdict')
    @app.get('/api/admin/survivor-fill-verdict')
    async def survivor_fill_verdict(request: Request):
        """Broker fill verdicts for live survivor trades (2026-11-02).

        Cron-token gated (CRON_TOKEN_PATHS). A TradersPost webhook
        acceptance is NOT a fill — fills and rejections are only visible
        at the executor (TradersPost UI → signal trade detail; no
        self-serve status API exists). This endpoint is how a
        broker-verified outcome enters the book: POST one leg's verdict
        {trade_id, leg: entry|exit, verdict: filled|rejected|no_order,
        price + at (required for filled), reason, source, recorded_by,
        force?}. First verdict wins unless force=true. The exit leg's
        verdict records the LEG's fill truth (the position closed at
        the broker at that price — by bracket fill or exit signal), not
        the exit signal's acceptance. GET ?trade_id= reads a trade's
        verdicts + live projection; GET without one lists every sent
        survivor trade's confirmation status (the pending worklist).
        Recording a verdict immediately re-runs the survivors
        accounting, so counters/tripwire/digest read the confirmed
        truth without waiting for the next engine scan."""
        import time as _time
        from . import fill_confirmation as fc
        from . import survivors as _survivors
        now = _time.time()
        if request.method == 'GET':
            trade_id = request.query_params.get('trade_id')
            try:
                with db.tx() as c:
                    if trade_id:
                        trade = db.get(c, 'trade:' + trade_id)
                        if not isinstance(trade, dict):
                            return JSONResponse(
                                {'ok': False, 'error': 'unknown trade'},
                                status_code=404)
                        verdicts = fc.get_verdicts(db, c, trade_id)
                        return {'ok': True, 'trade_id': trade_id,
                                'verdicts': verdicts,
                                'live': fc.derive_live(trade, verdicts)}
                    rows = []
                    trades = db.prefix(c, 'trade:ict-survivor_')
                    for t in (trades or {}).values():
                        if not isinstance(t, dict) or not t.get('id'):
                            continue
                        verdicts = fc.get_verdicts(db, c, t['id'])
                        if not t.get('traderspost_sent') and not verdicts:
                            continue
                        proj = fc.derive_live(t, verdicts)
                        rows.append({'trade_id': t['id'],
                                     'detector': t.get('detector'),
                                     'symbol': t.get('symbol'),
                                     'status': t.get('status'),
                                     'live_status': proj['live_status'],
                                     'live_confirmed_pnl':
                                         proj['live_confirmed_pnl']})
                    return {'ok': True, 'trades': rows}
            except Exception:
                logging.getLogger('uvicorn.error').exception(
                    'survivor-fill-verdict read failed')
                return JSONResponse(
                    {'ok': False, 'error': 'Read failed. Check server logs.'},
                    status_code=500)
        try:
            data = await request.json()
        except Exception:
            return JSONResponse({'ok': False, 'error': 'Body must be JSON'},
                                status_code=400)
        if not isinstance(data, dict):
            return JSONResponse(
                {'ok': False, 'error': 'Body must be a JSON object'},
                status_code=400)
        trade_id = data.get('trade_id')
        try:
            with db.tx() as c:
                trade = db.get(c, 'trade:' + str(trade_id))
                if not isinstance(trade, dict) or \
                        not str(trade.get('detector') or '').startswith(
                            'survivor_'):
                    return JSONResponse(
                        {'ok': False,
                         'error': 'trade_id must name a survivor trade'},
                        status_code=400)
                row, created = fc.record_verdict(
                    db, c, str(trade_id), data.get('leg'),
                    data.get('verdict'), now,
                    price=data.get('price'), at=data.get('at'),
                    reason=data.get('reason'), source=data.get('source'),
                    recorded_by=data.get('recorded_by'),
                    force=bool(data.get('force')))
                st = _survivors.ensure_state(db, c, now)
                st = _survivors.account_live(db, c, st, now)
                trade = db.get(c, 'trade:' + str(trade_id)) or trade
                proj = fc.derive_live(
                    trade, fc.get_verdicts(db, c, str(trade_id)))
            return {'ok': True, 'created': created, 'verdict': row,
                    'live_status': proj['live_status'],
                    'live_confirmed_pnl': proj['live_confirmed_pnl'],
                    'state': {k: st.get(k) for k in (
                        'combined_live_pnl', 'live_fills',
                        'live_trades_closed',
                        'live_pending', 'live_not_filled', 'live')}}
        except ValueError as e:
            return JSONResponse({'ok': False, 'error': str(e)},
                                status_code=400)
        except Exception:
            logging.getLogger('uvicorn.error').exception(
                'survivor-fill-verdict write failed')
            return JSONResponse(
                {'ok': False, 'error': 'Write failed. Check server logs.'},
                status_code=500)

    @app.post('/api/admin/daily-backfill')
    @app.get('/api/admin/daily-backfill')
    async def daily_backfill(request: Request):
        """Fill-only daily-bar history backfill (2026-11-03).

        Cron-token gated (CRON_TOKEN_PATHS). POST one watchlist
        symbol's derived daily bars {symbol, factor, bars: [{date, o,
        h, l, c, v}]}: compass.daily_backfill.fill_bars inserts ONLY
        the sessions the archive lacks entirely — a session holding
        any collector 'daily' event is skipped untouched, completed
        XNYS sessions only, every bar held to the recovery's own
        valid_daily standard. One transaction per symbol; the call is
        idempotent (a re-run inserts nothing) and appends one
        'daily_backfill' summary event. GET ?symbol= reads the
        symbol's recorded fill summaries plus its current stored
        daily-session count over the census window."""
        import time as _time
        from datetime import date as _date, timedelta as _timedelta
        from . import daily_backfill as dfb
        from .market import day as _day
        from .store import identity as _identity
        from .swing_signals import sessions_between as _sessions_between
        from .swings_c2 import daily_series as _daily_series
        now = _time.time()
        if request.method == 'GET':
            symbol = str(request.query_params.get('symbol') or '').upper()
            if symbol not in cfg.watch_symbols:
                return JSONResponse(
                    {'ok': False, 'error': 'symbol must be on the watchlist'},
                    status_code=400)
            try:
                with db.tx() as c:
                    fills = [r['payload'] for r in db.recent(
                        c, 'daily_backfill', symbol, limit=50)]
                    today = _date.fromisoformat(_day(now))
                    start = (today - _timedelta(days=1100)).isoformat()
                    window = list(_sessions_between(start, today.isoformat()))
                    stored = len(_daily_series(db, c, symbol, window))
                return {'ok': True, 'symbol': symbol,
                        'stored_sessions': stored,
                        'fills': sorted(fills, key=lambda p: p.get('at', 0))}
            except Exception:
                logging.getLogger('uvicorn.error').exception(
                    'daily-backfill read failed')
                return JSONResponse(
                    {'ok': False, 'error': 'Read failed. Check server logs.'},
                    status_code=500)
        try:
            data = await request.json()
        except Exception:
            return JSONResponse({'ok': False, 'error': 'Body must be JSON'},
                                status_code=400)
        if not isinstance(data, dict):
            return JSONResponse(
                {'ok': False, 'error': 'Body must be a JSON object'},
                status_code=400)
        symbol = str(data.get('symbol') or '').upper()
        if symbol not in cfg.watch_symbols:
            return JSONResponse(
                {'ok': False, 'error': 'symbol must be on the watchlist'},
                status_code=400)
        bars = data.get('bars')
        if not isinstance(bars, list) or not bars:
            return JSONResponse(
                {'ok': False, 'error': 'bars must be a non-empty list'},
                status_code=400)
        factor = data.get('factor')
        if factor is not None and not isinstance(factor, (int, float)):
            return JSONResponse(
                {'ok': False, 'error': 'factor must be a number'},
                status_code=400)
        try:
            with db.tx() as c:
                result = dfb.fill_bars(db, c, symbol, bars, now,
                                       factor=factor)
                summary = {'event': 'fill', 'at': now,
                           'inserted': len(result['inserted']),
                           'skipped_existing': len(result['skipped_existing']),
                           'refused': len(result['refused']),
                           'factor': factor,
                           'first_inserted': result['inserted'][0] if result['inserted'] else None,
                           'last_inserted': result['inserted'][-1] if result['inserted'] else None}
                db.append(c, 'daily_backfill', dfb.VERSION, symbol, now,
                          summary,
                          key=_identity('daily_backfill', symbol, now))
            return {'ok': True, 'symbol': symbol, **summary,
                    'refused_detail': result['refused'][:20]}
        except ValueError as e:
            return JSONResponse({'ok': False, 'error': str(e)},
                                status_code=400)
        except Exception:
            logging.getLogger('uvicorn.error').exception(
                'daily-backfill write failed')
            return JSONResponse(
                {'ok': False, 'error': 'Write failed. Check server logs.'},
                status_code=500)

    @app.post('/api/admin/smoothers-rescore')
    async def smoothers_rescore(request: Request):
        """Defect-correction re-score of one week's Smoothers shadow
        cells (2026-11-04 chain-contract symbol seam). Cron-token
        gated (CRON_TOKEN_PATHS). POST {week: 'YYYY-MM-DD'}:
        compass.native_smoothers.rescore_week_cells clears the named
        week's chain-derived 'unavailable' stamps (Wednesday horizon,
        Tuesday-entry cell, cohort-exit cell) and re-issues them under
        the frozen rules from the archived chain_eod data, refreshes
        the weekly summaries, and returns the before/after accounting
        (also appended as a smoothers_rescore event). Scored stamps
        and non-chain unavailable outcomes are never touched, and no
        Discord notice is queued. Idempotent: a second call finds no
        chain-derived unavailable stamps left to clear."""
        from . import native_smoothers as _ns
        try:
            data = await request.json()
        except Exception:
            return JSONResponse({'ok': False, 'error': 'Body must be JSON'},
                                status_code=400)
        if not isinstance(data, dict):
            return JSONResponse(
                {'ok': False, 'error': 'Body must be a JSON object'},
                status_code=400)
        week = str(data.get('week') or '')
        if not week:
            return JSONResponse({'ok': False, 'error': 'week is required'},
                                status_code=400)
        try:
            report = await asyncio.to_thread(
                _ns.rescore_week_cells, db, week, time.time())
        except Exception:
            logging.getLogger('uvicorn.error').exception(
                'smoothers rescore failed')
            return JSONResponse(
                {'ok': False, 'error': 'Rescore failed. Check server logs.'},
                status_code=500)
        return {'ok': True, **report}

    @app.post('/api/admin/smoothers-history-backfill')
    async def smoothers_history_backfill(request: Request):
        """Repair the 2026-11-16 Weeklies record gap. Cron-token
        gated (CRON_TOKEN_PATHS). POST {week: 'YYYY-MM-DD'}:
        compass.native_smoothers.backfill_week_historical_stats
        recomputes historical_stats for the named week's stored
        payloads (same get_ticker_stats, the week's frozen
        owned_since) and fills ONLY payloads whose stored record is
        empty — a populated record is never overwritten. Returns
        the before/after accounting (cohort, populated_before,
        filled, populated_after; also appended as a
        smoothers_history_backfill event). Idempotent: a second
        call fills 0."""
        from . import native_smoothers as _ns
        try:
            data = await request.json()
        except Exception:
            return JSONResponse({'ok': False, 'error': 'Body must be JSON'},
                                status_code=400)
        if not isinstance(data, dict):
            return JSONResponse(
                {'ok': False, 'error': 'Body must be a JSON object'},
                status_code=400)
        week = str(data.get('week') or '')
        if not week:
            return JSONResponse({'ok': False, 'error': 'week is required'},
                                status_code=400)
        try:
            report = await asyncio.to_thread(
                _ns.backfill_week_historical_stats, db, week, time.time())
        except Exception:
            logging.getLogger('uvicorn.error').exception(
                'smoothers history backfill failed')
            return JSONResponse(
                {'ok': False, 'error': 'Backfill failed. Check server logs.'},
                status_code=500)
        return {'ok': True, **report}

    @app.get('/api/admin/smoothers-board')
    def smoothers_board(week: str = Query('', max_length=10)):
        """Fast board read for the Monday Weeklies PDF pull (2026-11-23).
        Cron-token gated (CRON_TOKEN_PATHS). GET
        /api/admin/smoothers-board?week=YYYY-MM-DD returns
        {week, state, rows} for one week of the native smoothers board:
        state is the week's job state (waiting/running/complete/missed —
        the same value /api/native/report's smoothers section carries as
        job.state) and rows are the exact row objects
        /api/native/smoothers/history returns at limit=500, from the same
        data path (native_reports.smoothers) — no forked row building.
        Read-only: no writes, no state mutation. week defaults to the
        current week's Monday (America/Chicago). The session-gated
        history endpoint stays the dashboard's path; this one exists so
        the board pull takes seconds instead of a signed-in browser
        round-trip."""
        from datetime import datetime, timedelta
        from zoneinfo import ZoneInfo
        from . import native_reports as _nr
        if not week:
            today = datetime.now(ZoneInfo('America/Chicago')).date()
            week = (today - timedelta(days=today.weekday())).isoformat()
        try:
            with db.tx() as c:
                result = _nr.smoothers(db, c, time.time(), 500, week, '')
        except ValueError as e:
            return JSONResponse({'ok': False, 'error': str(e)},
                                status_code=422)
        except Exception:
            logging.getLogger('uvicorn.error').exception(
                'smoothers board read failed')
            return JSONResponse(
                {'ok': False, 'error': 'Board read failed. Check server logs.'},
                status_code=500)
        return {'week': result['week'],
                'state': (result.get('job') or {}).get('state'),
                'rows': result['rows']}

    @app.get('/api/admin/archive-coverage')
    def get_archive_coverage():
        """Per-kind copy-archive coverage + prune progress. Public for cron."""
        from . import archive_prune_copy
        try:
            return {'ok': True, **archive_prune_copy.coverage(db)}
        except Exception:
            import logging
            logging.getLogger('uvicorn.error').exception('archive-coverage failed')
            return {'ok': False, 'error': 'Coverage check failed. Check server logs.'}

    @app.post('/api/admin/archive-verify-samples')
    @app.get('/api/admin/archive-verify-samples')
    def post_archive_verify_samples():
        """Independent R2 readback: re-download sampled archived objects and
        recompute sha256 against the archive progress records. Public for cron."""
        from .copy_archive import _s3_client
        from . import archive_prune_copy
        import os
        try:
            result = archive_prune_copy.verify_sample(
                db, _s3_client(), os.environ['ARCHIVE_BUCKET'])
            return {'ok': result['ok'], **result}
        except Exception:
            import logging
            logging.getLogger('uvicorn.error').exception('archive-verify-samples failed')
            return {'ok': False, 'error': 'Verify failed. Check server logs.'}

    @app.post('/api/admin/archive-prune-chunk')
    def post_archive_prune_chunk():
        """Delete ONE batch of the oldest week whose R2 copy re-verifies at
        prune time (sha256 + exact row count). Refusals are sticky per week
        and reported, never silently skipped. Public for cron like the other
        archive endpoints; safety lives in the gate, not the route."""
        from .copy_archive import _s3_client
        from . import archive_prune_copy
        import logging
        import os
        import time as _time
        _diag = logging.getLogger('uvicorn.error')
        _t0 = _time.time()
        _diag.info('PRUNE-DIAG endpoint enter')
        try:
            client = _s3_client()
            _diag.info('PRUNE-DIAG client ready elapsed=%.1fs',
                       _time.time() - _t0)
            result = archive_prune_copy.prune_next(
                db, client, os.environ['ARCHIVE_BUCKET'])
            _diag.info('PRUNE-DIAG endpoint return action=%s elapsed=%.1fs',
                       result.get('action'), _time.time() - _t0)
            return {'ok': result.get('ok', False), **result}
        except Exception:
            import logging
            logging.getLogger('uvicorn.error').exception('archive-prune-chunk failed')
            return {'ok': False, 'error': 'Prune chunk failed. Check server logs.'}

    @app.get('/api/admin/archive-prune-status')
    def get_archive_prune_status():
        """Prune totals: weeks done, rows deleted, refusals. Public for cron."""
        from . import archive_prune_copy
        try:
            return {'ok': True, **archive_prune_copy.prune_status(db)}
        except Exception:
            import logging
            logging.getLogger('uvicorn.error').exception('archive-prune-status failed')
            return {'ok': False, 'error': 'Prune status failed. Check server logs.'}

    @app.post('/api/admin/archive-prune-rearm')
    def post_archive_prune_rearm(request: Request):
        """Deliberately re-arm ONE named week (?kind=&period=) whose
        retryable refusal exhausted its verify-attempt cap, so prune_next
        re-runs the full prune-time verification for it. Resets only the
        attempt counter — no row is deleted by this call, and the week
        still has to pass the untouched re-hash + exact-count gate.
        Evidence refusals are never re-armed. Cron-token like the other
        mutating archive endpoints; safety lives in the gate."""
        from . import archive_prune_copy
        kind = (request.query_params.get('kind') or '').strip()
        pstr = (request.query_params.get('period') or '').strip()
        if not kind or not pstr:
            return {'ok': False, 'error': 'kind and period query params are required.'}
        try:
            result = archive_prune_copy.rearm_verification(db, kind, pstr)
            return {'ok': result.get('ok', False), **result}
        except Exception:
            import logging
            logging.getLogger('uvicorn.error').exception('archive-prune-rearm failed')
            return {'ok': False, 'error': 'Prune re-arm failed. Check server logs.'}

    @app.post('/api/admin/archive-trigger')
    @app.get('/api/admin/archive-trigger')
    def trigger_archive_worker():
        """Trigger the archive worker in background. Returns immediately.
        Avoids the 60s HTTP timeout by running COPY in a background thread.
        Public for cron. Check /api/admin/archive-status for progress."""
        import threading
        import time

        # Prevent concurrent runs (check DB, not just memory). A worker
        # thread killed mid-run (e.g. by a service redeploy) never reaches
        # the finally that clears this flag, orphaning it forever — so a
        # "running" flag whose copy heartbeat is stale (or absent well
        # past startup) is treated as dead and cleared here. Bit
        # 2026-10-22: the 16:17 CT redeploy killed the W41 copy thread
        # and the orphaned flag blocked every hourly trigger for hours.
        with db.tx() as c:
            running = db.get(c, 'archive:worker:running', False)
            if running:
                last_run = db.get(c, 'archive:worker:last_run', None)
                heartbeat = db.get(c, 'copy-archive:heartbeat', None) or {}
                hb_at = heartbeat.get('at') if isinstance(heartbeat, dict) else None
                now_ts = time.time()
                fresh = (isinstance(hb_at, (int, float)) and now_ts - hb_at < 900) or \
                        (isinstance(last_run, (int, float)) and now_ts - last_run < 900)
                if fresh:
                    return {'ok': False, 'error': 'Archive worker already running',
                            'last_run': last_run}
                db.put(c, 'archive:worker:running', False)
            db.put(c, 'archive:worker:running', True)
            db.put(c, 'archive:worker:last_run', time.time())
            db.put(c, 'archive:worker:log', [f"{time.strftime('%Y-%m-%d %H:%M:%S')}: Triggered via API"])

        def _run():
            log = []
            def log_msg(msg):
                timestamp = time.strftime('%Y-%m-%d %H:%M:%S')
                log.append(f"{timestamp}: {msg}")
                # Update DB log
                try:
                    with db.tx() as c2:
                        db.put(c2, 'archive:worker:log', log[-20:])  # Keep last 20
                except:
                    pass

            try:
                log_msg("Background thread started")
                from .copy_archive import run_copy_chunk, _s3_client
                import os
                log_msg("Imports OK, creating S3 client")
                client = _s3_client()
                bucket = os.environ['ARCHIVE_BUCKET']
                log_msg(f"S3 client OK, bucket={bucket}, starting run_copy_chunk")
                # Process 6 chunks per trigger
                result = run_copy_chunk(db, client, bucket, max_months=6)
                log_msg(f"Completed: chunks={result.get('chunks_done')}, rows={result.get('rows')}, bytes={result.get('bytes')}")
                if result.get('error'):
                    log_msg(f"ERROR: {result.get('error')}")
                with db.tx() as c2:
                    db.put(c2, 'archive:worker:last_result', result)
                    db.put(c2, 'archive:worker:last_error', result.get('error'))
            except Exception as e:
                import traceback
                err = str(e)[:1000]
                tb = traceback.format_exc()[-2000:]
                log_msg(f"FATAL: {err}")
                log_msg(f"Traceback: {tb[:500]}")
                try:
                    with db.tx() as c2:
                        db.put(c2, 'archive:worker:last_error', err)
                        db.put(c2, 'archive:worker:last_traceback', tb)
                except:
                    pass
            finally:
                log_msg("Thread finishing, clearing running flag")
                try:
                    with db.tx() as c2:
                        db.put(c2, 'archive:worker:running', False)
                except:
                    pass

        threading.Thread(target=_run, daemon=True).start()
        return {'ok': True, 'started': True, 'message': 'Archive worker started in background'}

    @app.post('/api/admin/repair-smoothers-alerts')
    @app.get('/api/admin/repair-smoothers-alerts')
    def repair_smoothers_alerts():
        """Re-queue shadowed Smoothers exit alerts for the current week.
        
        Finds WINs in smoothers_weekly that have shadow/failed outbox entries
        (or no entry) for the 'target' event, and flips them to pending
        so the drainer will deliver them to Discord.
        
        This repairs the 2026-10-13 issue where 35 WINs didn't generate alerts.
        """
        from sqlalchemy import select, update
        from .native_smoothers import weekly
        from .native_outbox import outbox, owner
        from .store import identity
        import time
        
        now = time.time()
        repaired = []
        skipped = []
        
        with db.tx() as c:
            # Get current ownership epoch - drainer requires owner_epoch to match
            # or it skips the row. Alerts queued as shadow have owner_epoch=None,
            # so repair must set it to the current epoch.
            ownership = owner(db, c, 'smoothers', now)
            owner_epoch = ownership.get('epoch') if ownership else None
            
            # Get current week
            week_row = c.execute(
                select(weekly.c.week).order_by(weekly.c.week.desc()).limit(1)
            ).scalar()
            if not week_row:
                return {'ok': False, 'error': 'No weeks found'}
            
            # Get all WINs for current week
            rows = list(c.execute(
                select(weekly.c.id, weekly.c.ticker)
                .where(weekly.c.week == week_row)
                .where(weekly.c.status == 'WIN')
            ).mappings())
            
            for r in rows:
                pid = r['id']
                ticker = r['ticker']
                event_key = f"{pid}:target"
                outbox_id = identity('native-outbox-v1', 'smoothers', event_key)
                
                existing = c.execute(
                    select(outbox.c.status).where(outbox.c.id == outbox_id)
                ).first()
                
                if existing:
                    status = existing[0]
                    if status == 'delivered':
                        skipped.append(ticker)
                        continue
                    # 2026-10-14: Also update PENDING alerts to add bypass flag.
                    # First repair run (old code) set them to pending WITHOUT the flag,
                    # so second run skipped them. Need to add flag to pending ones too.
                    existing_row = c.execute(
                        select(outbox.c.delivery).where(outbox.c.id == outbox_id)
                    ).first()
                    delivery = dict(existing_row[0] or {}) if existing_row else {}
                    # Only repair if not already has bypass flag AND correct epoch
                    # (avoid double-count, but re-repair if epoch is stale)
                    # 2026-10-15: Do NOT skip if status is 'suppressed'. The drainer
                    # may have suppressed the alert before the publication-gate fix
                    # (d2b1d60) deployed. Suppressed alerts need to be reset to
                    # 'pending' so the fixed drainer can deliver them. The bypass
                    # flag alone is not enough — status must be pending.
                    if status == 'suppressed':
                        pass  # Fall through to reset status to pending
                    elif delivery.get('repair_bypass') and delivery.get('owner_epoch') == owner_epoch:
                        skipped.append(ticker)
                        continue
                    delivery['repair_bypass'] = True
                    delivery['repaired_at'] = now
                    # 2026-10-14: Set owner_epoch to match current ownership.
                    # Drainer skips rows where owner_epoch != ownership['epoch'].
                    # Shadow-queued alerts have owner_epoch=None, so they were
                    # being skipped even after repair set them to pending.
                    if owner_epoch:
                        delivery['owner_epoch'] = owner_epoch
                    c.execute(
                        update(outbox)
                        .where(outbox.c.id == outbox_id)
                        .values(status='pending', delivery=delivery)
                    )
                    repaired.append(ticker)
                else:
                    # No outbox entry at all - this shouldn't happen if queue_signal ran,
                    # but if it did, we can't reconstruct the payload here.
                    # Log it for manual investigation.
                    skipped.append(f"{ticker}(no outbox)")
        
        return {
            'ok': True,
            'week': week_row,
            'repaired': repaired,
            'repaired_count': len(repaired),
            'skipped': skipped,
            'skipped_count': len(skipped),
        }

    @app.post('/api/admin/repair-outbox')
    @app.get('/api/admin/repair-outbox')
    def repair_outbox(request: Request):
        """Revive epoch-stale native outbox rows under current ownership.

        Generalizes /api/admin/repair-smoothers-alerts (current-week
        ':target' rows only) to every row the audit #5 jam sweep resolved
        solely for a stale owner epoch — including Friday ':close' exits,
        which previously had no repair path and were skipped forever.
        Idempotent: already-armed or delivered rows are untouched, so a
        repeat call never double-sends. Optional ?program= filter.
        """
        from .native_outbox import repair_stale
        import time

        program = (request.query_params.get('program') or '').strip() or None
        repaired = repair_stale(db, now=time.time(), program=program)
        return {
            'ok': True,
            'repaired': [r['event_key'] for r in repaired],
            'repaired_count': len(repaired),
        }

    @app.post('/api/admin/archive-worker-reset')
    @app.get('/api/admin/archive-worker-reset')
    def reset_archive_worker():
        """Password-gated: force-clear a stuck archive worker running flag.

        Use when the worker thread died silently (no bucket growth, no log
        updates) and the flag is blocking hourly triggers at "already running".
        Safe: only clears the flag, does not touch data or R2.
        NOT in the public list, requires dashboard access password.
        """
        import time
        try:
            with db.tx() as c:
                was_running = db.get(c, 'archive:worker:running', False)
                last_run = db.get(c, 'archive:worker:last_run', None)
                db.put(c, 'archive:worker:running', False)
                db.put(c, 'archive:worker:log', [
                    f"{time.strftime('%Y-%m-%d %H:%M:%S')}: Flag force-cleared via API "
                    f"(was_running={was_running}, last_run={last_run})"
                ])
            return {'ok': True, 'cleared': True, 'was_running': was_running}
        except Exception as e:
            return {'ok': False, 'error': str(e)[:500]}

    @app.get('/api/admin/archive-log')
    def get_archive_log():
        """Public endpoint to see the archive worker log. For debugging."""
        try:
            with db.tx() as c:
                log = db.get(c, 'archive:worker:log', [])
                running = db.get(c, 'archive:worker:running', False)
                last_run = db.get(c, 'archive:worker:last_run', None)
                last_result = db.get(c, 'archive:worker:last_result', None)
                last_error = db.get(c, 'archive:worker:last_error', None)
                heartbeat = db.get(c, 'copy-archive:heartbeat', None)
            return {'ok': True, 'running': running, 'last_run': last_run,
                    'log': log, 'last_result': last_result, 'last_error': last_error,
                    'heartbeat': heartbeat}
        except Exception as e:
            return {'ok': False, 'error': str(e)[:500]}

    @app.post('/api/admin/db-maintenance')
    def db_maintenance():
        """Cron-token-gated DB maintenance: VACUUM ANALYZE + DESC index on events.

        Safe operations only:
        - VACUUM (ANALYZE) events: reclaims dead rows, non-blocking, loses no data
        - CREATE INDEX CONCURRENTLY: non-blocking index build for the slow
          ORDER BY ts DESC query pattern. Skipped if index already exists.

        Runs in background thread. Check /api/admin/db-maintenance-log for progress.
        Token-gated like the other admin cron endpoints (CRON_TOKEN_PATHS),
        so it can be triggered and monitored without a console session.
        """
        import threading
        import time

        with db.tx() as c:
            running = db.get(c, 'db:maintenance:running', False)
            started_at = db.get(c, 'db:maintenance:started_at', None)
            heartbeat = db.get(c, 'db:maintenance:heartbeat', None)
            now = time.time()
            if _maintenance_run_fresh(running, started_at, heartbeat, now):
                return {'ok': False, 'error': 'DB maintenance already running',
                        'started_at': started_at}
            # A flag left by a thread a redeploy killed is dead, not
            # running: fall through and start fresh (its stale log is
            # replaced below).
            db.put(c, 'db:maintenance:running', True)
            db.put(c, 'db:maintenance:started_at', now)
            db.put(c, 'db:maintenance:heartbeat', now)
            db.put(c, 'db:maintenance:last_error', None)
            db.put(c, 'db:maintenance:log', [f"{time.strftime('%Y-%m-%d %H:%M:%S')}: Started via API"])

        def _run():
            log = []
            def log_msg(msg):
                timestamp = time.strftime('%Y-%m-%d %H:%M:%S')
                log.append(f"{timestamp}: {msg}")
                try:
                    with db.tx() as c2:
                        db.put(c2, 'db:maintenance:log', log[-20:])
                        db.put(c2, 'db:maintenance:heartbeat', time.time())
                except:
                    pass

            # VACUUM and CREATE INDEX CONCURRENTLY run silently for
            # tens of minutes; heartbeat every 60s so the running flag
            # is provably alive (see _maintenance_run_fresh). Without
            # it, a thread killed by a redeploy leaves a flag that
            # reports running:true forever.
            hb_stop = threading.Event()
            def _heartbeat():
                while not hb_stop.wait(60):
                    try:
                        with db.tx() as c2:
                            db.put(c2, 'db:maintenance:heartbeat', time.time())
                    except:
                        pass
            threading.Thread(target=_heartbeat, daemon=True).start()

            try:
                log_msg("Background thread started")
                # Use a raw connection for VACUUM (can't run in transaction block)
                # and CREATE INDEX CONCURRENTLY (also can't be in transaction).
                # Credentials come from the app's own parsed engine URL —
                # the source this process already connects with — not a
                # re-read, scheme-edited copy of the env string.
                import psycopg
                log_msg(f"Connecting to DB")

                # VACUUM cannot run inside a transaction block, so we need
                # autocommit mode
                conn = psycopg.connect(autocommit=True,
                                       **_maintenance_connect_kwargs(db.engine.url))
                try:
                    with conn.cursor() as cur:
                        log_msg("Running VACUUM (ANALYZE) events...")
                        cur.execute("VACUUM (ANALYZE) events;")
                        log_msg("VACUUM complete")

                        # Check if index already exists
                        cur.execute("""
                            SELECT 1 FROM pg_indexes
                            WHERE indexname = 'events_kind_symbol_ts_desc'
                        """)
                        if cur.fetchone():
                            log_msg("Index events_kind_symbol_ts_desc already exists, skipping")
                        else:
                            log_msg("Creating index CONCURRENTLY (non-blocking, 10-30 min)...")
                            cur.execute("""
                                CREATE INDEX CONCURRENTLY IF NOT EXISTS
                                events_kind_symbol_ts_desc
                                ON events (kind, symbol, ts DESC, id DESC)
                            """)
                            log_msg("Index creation complete")

                        # Code-health 2026-10-29: state-table storage
                        # tuning. Quote upserts rewrite state rows at
                        # stream rate; fillfactor 70 leaves room for HOT
                        # updates and aggressive autovacuum keeps dead
                        # tuples from bloating the tick's hottest table.
                        # ALTER ... SET is metadata-only (no rewrite);
                        # idempotent, safe to re-run. Read-back of the
                        # catalog settings is the verification surface.
                        log_msg("Applying state table storage tuning...")
                        cur.execute("ALTER TABLE state SET (fillfactor=70, "
                            "autovacuum_vacuum_scale_factor=0.01, "
                            "autovacuum_vacuum_cost_limit=1000)")
                        cur.execute("SELECT reloptions FROM pg_class "
                            "WHERE relname='state'")
                        log_msg(f"state reloptions now: {cur.fetchone()}")
                        log_msg("Running VACUUM (ANALYZE) state...")
                        cur.execute("VACUUM (ANALYZE) state;")
                        log_msg("VACUUM state complete")
                finally:
                    conn.close()

                log_msg("DB maintenance complete")
                with db.tx() as c2:
                    db.put(c2, 'db:maintenance:last_result', {'ok': True, 'completed_at': time.time()})
            except Exception as e:
                import traceback
                err = str(e)[:1000]
                tb = traceback.format_exc()[-2000:]
                log_msg(f"FATAL: {err}")
                try:
                    with db.tx() as c2:
                        db.put(c2, 'db:maintenance:last_error', err)
                except:
                    pass
            finally:
                hb_stop.set()
                log_msg("Thread finishing, clearing running flag")
                try:
                    with db.tx() as c2:
                        db.put(c2, 'db:maintenance:running', False)
                except:
                    pass

        threading.Thread(target=_run, daemon=True).start()
        return {'ok': True, 'started': True, 'message': 'DB maintenance started in background. Check /api/admin/db-maintenance-log for progress.'}

    @app.get('/api/admin/db-maintenance-log')
    def get_db_maintenance_log():
        """Cron-token-gated endpoint to see DB maintenance progress.

        `running` is the EFFECTIVE state: the stored flag counts only
        while the worker's heartbeat is fresh, so a thread a redeploy
        killed stops reporting running:true (2026-10-30 fossil) —
        `running_flag` keeps the raw stored value for diagnosis.
        """
        try:
            with db.tx() as c:
                log = db.get(c, 'db:maintenance:log', [])
                running = db.get(c, 'db:maintenance:running', False)
                started_at = db.get(c, 'db:maintenance:started_at', None)
                heartbeat = db.get(c, 'db:maintenance:heartbeat', None)
                last_result = db.get(c, 'db:maintenance:last_result', None)
                last_error = db.get(c, 'db:maintenance:last_error', None)
            return {'ok': True,
                    'running': _maintenance_run_fresh(running, started_at,
                                                      heartbeat, time.time()),
                    'running_flag': running, 'started_at': started_at,
                    'heartbeat': heartbeat,
                    'log': log, 'last_result': last_result, 'last_error': last_error}
        except Exception as e:
            return {'ok': False, 'error': str(e)[:500]}

    @app.post('/api/admin/db-vacuum-full')
    def db_vacuum_full():
        """Cron-token-gated disk release: VACUUM (FULL, ANALYZE) events.

        The one heavyweight maintenance operation, kept separate from
        db-maintenance on purpose: VACUUM FULL rewrites the events
        table and holds an ACCESS EXCLUSIVE lock for its whole run, so
        it is triggered only as a deliberate, approved step (Josh's
        2026-11-18 disk release: return the prune-hollowed events
        table's dead space to the Postgres volume). Its state keys are
        its own (db:vacuum-full:*) so it can never collide with the
        db-maintenance job's flag, log, or heartbeat.

        Runs in background thread. Check /api/admin/db-vacuum-full-log
        for progress. Token-gated like the other admin cron endpoints
        (CRON_TOKEN_PATHS), so it can be triggered and monitored
        without a console session.
        """
        import threading
        import time

        with db.tx() as c:
            running = db.get(c, 'db:vacuum-full:running', False)
            started_at = db.get(c, 'db:vacuum-full:started_at', None)
            heartbeat = db.get(c, 'db:vacuum-full:heartbeat', None)
            now = time.time()
            if _maintenance_run_fresh(running, started_at, heartbeat, now):
                return {'ok': False, 'error': 'VACUUM FULL already running',
                        'started_at': started_at}
            # A flag left by a thread a redeploy killed is dead, not
            # running: fall through and start fresh (its stale log is
            # replaced below).
            db.put(c, 'db:vacuum-full:running', True)
            db.put(c, 'db:vacuum-full:started_at', now)
            db.put(c, 'db:vacuum-full:heartbeat', now)
            db.put(c, 'db:vacuum-full:last_error', None)
            db.put(c, 'db:vacuum-full:log', [f"{time.strftime('%Y-%m-%d %H:%M:%S')}: Started via API"])

        def _run():
            log = []
            def log_msg(msg):
                timestamp = time.strftime('%Y-%m-%d %H:%M:%S')
                log.append(f"{timestamp}: {msg}")
                try:
                    with db.tx() as c2:
                        db.put(c2, 'db:vacuum-full:log', log[-20:])
                        db.put(c2, 'db:vacuum-full:heartbeat', time.time())
                except:
                    pass

            # VACUUM FULL runs silently for a long while on a table
            # this size; heartbeat every 60s so the running flag is
            # provably alive (see _maintenance_run_fresh). Without it,
            # a thread killed by a redeploy leaves a flag that reports
            # running:true forever.
            hb_stop = threading.Event()
            def _heartbeat():
                while not hb_stop.wait(60):
                    try:
                        with db.tx() as c2:
                            db.put(c2, 'db:vacuum-full:heartbeat', time.time())
                    except:
                        pass
            threading.Thread(target=_heartbeat, daemon=True).start()

            try:
                log_msg("Background thread started")
                # Use a raw connection for VACUUM (can't run in a
                # transaction block). Credentials come from the app's
                # own parsed engine URL — the source this process
                # already connects with — not a re-read, scheme-edited
                # copy of the env string.
                import psycopg
                log_msg("Connecting to DB")

                # VACUUM cannot run inside a transaction block, so we
                # need autocommit mode.
                conn = psycopg.connect(autocommit=True,
                                       **_maintenance_connect_kwargs(db.engine.url))
                try:
                    with conn.cursor() as cur:
                        cur.execute("SELECT pg_total_relation_size('events');")
                        before_bytes = cur.fetchone()[0]
                        log_msg(f"events size before: {before_bytes} bytes")
                        log_msg("Running VACUUM (FULL, ANALYZE) events...")
                        cur.execute("VACUUM (FULL, ANALYZE) events;")
                        log_msg("VACUUM FULL complete")
                        cur.execute("SELECT pg_total_relation_size('events');")
                        after_bytes = cur.fetchone()[0]
                        log_msg(f"events size after: {after_bytes} bytes")
                finally:
                    conn.close()

                log_msg("DB vacuum-full complete")
                with db.tx() as c2:
                    db.put(c2, 'db:vacuum-full:last_result',
                           {'ok': True, 'before_bytes': before_bytes,
                            'after_bytes': after_bytes,
                            'completed_at': time.time()})
            except Exception as e:
                err = str(e)[:1000]
                log_msg(f"FATAL: {err}")
                try:
                    with db.tx() as c2:
                        db.put(c2, 'db:vacuum-full:last_error', err)
                except:
                    pass
            finally:
                hb_stop.set()
                log_msg("Thread finishing, clearing running flag")
                try:
                    with db.tx() as c2:
                        db.put(c2, 'db:vacuum-full:running', False)
                except:
                    pass

        threading.Thread(target=_run, daemon=True).start()
        return {'ok': True, 'started': True, 'message': 'DB vacuum-full started in background. Check /api/admin/db-vacuum-full-log for progress.'}

    @app.get('/api/admin/db-vacuum-full-log')
    def get_db_vacuum_full_log():
        """Cron-token-gated endpoint to see VACUUM FULL progress.

        `running` is the EFFECTIVE state: the stored flag counts only
        while the worker's heartbeat is fresh, so a thread a redeploy
        killed stops reporting running:true — `running_flag` keeps the
        raw stored value for diagnosis. Mirrors db-maintenance-log.
        """
        try:
            with db.tx() as c:
                log = db.get(c, 'db:vacuum-full:log', [])
                running = db.get(c, 'db:vacuum-full:running', False)
                started_at = db.get(c, 'db:vacuum-full:started_at', None)
                heartbeat = db.get(c, 'db:vacuum-full:heartbeat', None)
                last_result = db.get(c, 'db:vacuum-full:last_result', None)
                last_error = db.get(c, 'db:vacuum-full:last_error', None)
            return {'ok': True,
                    'running': _maintenance_run_fresh(running, started_at,
                                                      heartbeat, time.time()),
                    'running_flag': running, 'started_at': started_at,
                    'heartbeat': heartbeat,
                    'log': log, 'last_result': last_result, 'last_error': last_error}
        except Exception as e:
            return {'ok': False, 'error': str(e)[:500]}

    @app.post('/api/admin/backtest-scalp')
    @app.get('/api/admin/backtest-scalp')
    def backtest_scalp(request: Request):
        """Historical backtest for stock scalp strategies.

        Replays the gap-fade rule (>=2% gap between prior session close and
        session open) on 1-minute bars from the events table.
        Query params: days (default 30), symbols (comma-separated, default MU)
        Public for cron. Returns summary stats.
        """
        try:
            days = int(request.query_params.get('days', 30))
            symbols = request.query_params.get('symbols', 'MU').split(',')
            symbols = [s.strip().upper() for s in symbols if s.strip()]
            from .scalp_backtest import run_gap_backtest
            results = run_gap_backtest(db, days, symbols, now=time.time())
            return {'ok': True, 'days': days, 'results': results}
        except Exception as e:
            # 2026-10-15: Don't return tracebacks - leaks internal details.
            import logging
            logging.getLogger('uvicorn.error').exception('backtest-scalp failed')
            return {'ok': False, 'error': 'Backtest failed. Check server logs.'}

    @app.post('/api/admin/backtest-futures')
    @app.get('/api/admin/backtest-futures')
    def backtest_futures(request: Request):
        """Backtest ICT futures detectors on historical bars.

        Runs detector pure functions on bars from the DB, simulates
        execution, reports P&L. Used to validate fixes before deploying.

        Query params:
            detector: turtle_soup (default) or aoi_zones
            symbol: MNQ.c.0 (default), MES.c.0, MCL.v.0, MYM.c.0, etc.
            days: How many days back to test (default 30, max 90)
            Use POST for longer runs (GET has URL length limits).

        Returns: {ok, detector, symbol, days, summary, trades, signals}
        """
        try:
            detector = request.query_params.get('detector', 'turtle_soup').lower()
            symbol = request.query_params.get('symbol', 'MNQ.c.0')
            days = int(request.query_params.get('days', 30))
            days = max(1, min(days, 90))
            # Load bars from DB (bar_window keys)
            from .ict_common import ict_bars
            from .backtest import backtest_turtle_soup, backtest_aoi_zones
            with db.tx() as c:
                bars = ict_bars(db, c, symbol, limit=10000)
            if not bars:
                return {'ok': False, 'error': f'No bars for {symbol}'}
            # Filter to last N days
            import time as _time
            cutoff = _time.time() - days * 86400
            bars = [b for b in bars if b['ts'] >= cutoff]
            if len(bars) < 50:
                return {'ok': False, 'error': f'Only {len(bars)} bars for {symbol} in last {days}d, need 50+'}
            if detector == 'turtle_soup':
                result = backtest_turtle_soup(bars, symbol=symbol)
            elif detector == 'aoi_zones':
                result = backtest_aoi_zones(bars, symbol=symbol)
            else:
                return {'ok': False, 'error': f'Unknown detector: {detector}. Use turtle_soup or aoi_zones.'}
            return {
                'ok': True, 'detector': detector, 'symbol': symbol, 'days': days,
                'bars': len(bars), 'summary': result['summary'],
                'trades': result['trades'][:100],  # Limit to 100 for response size
                'n_trades': len(result['trades']),
                'n_signals': len(result['signals']),
            }
        except Exception as e:
            import logging
            logging.getLogger('uvicorn.error').exception('backtest-futures failed')
            return {'ok': False, 'error': 'Backtest failed. Check server logs.'}

    @app.post('/api/tradermatrix-intel/refresh')
    @app.get('/api/tradermatrix-intel/refresh')
    def tradermatrix_intel_refresh(request: Request):
        """Force immediate refresh of TraderMatrix intel (bypass hourly timer).
        
        Fetches Earnings Calendar, Economic Calendar, Market Health from API
        and stores in DB. Returns the fetched data.
        """
        try:
            from .tradermatrix_intel import refresh_intel
            with db.tx() as c:
                result = refresh_intel(db, c)
            return {"ok": True, "refreshed": result}
        except Exception as e:
            import logging
            logging.getLogger('uvicorn.error').exception('intel refresh failed')
            return {"ok": False, "error": str(e)}

    @app.get('/api/tradermatrix-intel')
    def tradermatrix_intel(request: Request):
        """TraderMatrix intelligence: Earnings, Economic Calendar, Market Health.
        
        Returns cached intel data from DB (refreshed hourly by engine).
        Also includes web-scraped data (Sector Flow, Reversal Finder, Earnings Flow)
        if available from scheduled scrape job.
        
        Returns: {ok, earnings, economic, market_health, web_scrape, last_refresh}
        """
        try:
            from datetime import datetime
            from zoneinfo import ZoneInfo
            CT = ZoneInfo("America/Chicago")
            today_str = datetime.now(CT).strftime("%Y-%m-%d")
            with db.tx() as c:
                earnings = db.get(c, f"intel:earnings:{today_str}")
                economic = db.get(c, f"intel:economic:{today_str}")
                health = db.get(c, "intel:market_health")
                last_refresh = db.get(c, "intel:last_refresh")
                # Web-scraped data (from cron job)
                web = db.get(c, "intel:web_scrape")
            return {
                "ok": True,
                "date": today_str,
                "earnings": earnings,
                "economic": economic,
                "market_health": health,
                "web_scrape": web,
                "last_refresh": last_refresh,
            }
        except Exception as e:
            import logging
            logging.getLogger('uvicorn.error').exception('tradermatrix-intel failed')
            return {"ok": False, "error": str(e)}

    @app.get('/api/traderspost-skips')
    def traderspost_skips(request: Request):
        """Recent TradersPost send/skip activity.

        Returns paper trades with traderspost_sent flag, showing which went
        live vs were skipped (with reasons). For Josh 2026-10-19: figure out
        why only 2 of 15 overnight paper trades went to TradersPost.

        Returns: {ok, sent: [...], skipped: [...], total}
        """
        try:
            import time
            now = time.time()
            # Last 24 hours
            since = now - 86400
            sent = []
            skipped = []
            with db.tx() as c:
                trades = db.prefix(c, "trade:ict-")
                for tid, t in trades.items():
                    if not isinstance(t, dict):
                        continue
                    # Only closed or recent trades
                    decided = t.get("decided_at") or t.get("signal_time") or 0
                    if decided < since:
                        continue
                    # Only trades that have the flag (newer trades)
                    if "traderspost_sent" not in t:
                        continue
                    entry = {
                        "trade_id": tid,
                        "detector": t.get("detector"),
                        "symbol": t.get("symbol"),
                        "side": t.get("side"),
                        "entry": t.get("entry"),
                        "pnl": t.get("pnl"),
                        "status": t.get("status"),
                        "decided_at": decided,
                    }
                    if t.get("traderspost_sent"):
                        sent.append(entry)
                    else:
                        entry["skip_reason"] = t.get("traderspost_skip_reason", "unknown")
                        skipped.append(entry)
            # Sort by decided_at descending
            sent.sort(key=lambda x: x["decided_at"], reverse=True)
            skipped.sort(key=lambda x: x["decided_at"], reverse=True)
            return {
                "ok": True,
                "sent": sent[:50],
                "skipped": skipped[:50],
                "sent_count": len(sent),
                "skipped_count": len(skipped),
            }
        except Exception as e:
            import logging
            logging.getLogger('uvicorn.error').exception('traderspost-skips failed')
            return {"ok": False, "error": str(e)}

    @app.get('/api/brake-shadow')
    def brake_shadow_summary(request: Request):
        """Shadow-brake evidence: what the candidate futures brakes
        (3-strike stand-down, correlation cap 1) would have done, scored
        against realized trade outcomes. Read-only; the brakes are NOT
        enforced. Query param: days (default 14)."""
        try:
            import time
            days = float(request.query_params.get('days', 14))
            days = max(0.1, min(days, 90.0))
            with db.tx() as c:
                from . import brake_shadow
                return {"ok": True,
                        **brake_shadow.summarize(db, c, time.time() - days * 86400)}
        except Exception as e:
            import logging
            logging.getLogger('uvicorn.error').exception('brake-shadow failed')
            return {"ok": False, "error": str(e)}

    @app.get('/api/iceberg-scorecard')
    def iceberg_scorecard(request: Request):
        """Shadow iceberg detector scorecard: fired accumulation alerts
        with scored outcomes (+1h / close / next close / expiry), weekly
        windows and the promotion-rule view (>=40 scored alerts,
        positive expectancy in two consecutive 4-week windows).
        Read-only; the detector never trades. Query param: days
        (default 90)."""
        try:
            import time
            days = float(request.query_params.get('days', 90))
            days = max(1.0, min(days, 365.0))
            with db.tx() as c:
                from . import iceberg
                return {"ok": True,
                        **iceberg.summarize(db, c, time.time(), days=days)}
        except Exception as e:
            import logging
            logging.getLogger('uvicorn.error').exception('iceberg-scorecard failed')
            return {"ok": False, "error": str(e)}

    @app.get('/api/iceberg-status')
    def iceberg_status(request: Request):
        """Shadow iceberg detector diag: stream counters (prints_seen,
        contracts_tracked, alerts_fired, last_alert_at), the persisted
        diag snapshot and alert totals. Read-only; this is the
        one-call production verification surface."""
        try:
            import time
            with db.tx() as c:
                from . import iceberg
                return {"ok": True, **iceberg.status(db, c, time.time())}
        except Exception as e:
            import logging
            logging.getLogger('uvicorn.error').exception('iceberg-status failed')
            return {"ok": False, "error": str(e)}

    @app.get('/api/ice-shadow-status')
    def ice_shadow_status(request: Request):
        """ICE shadow scorecard diag: enablement, worker heartbeat,
        per-variant fire counts and +60m shadow stats. Read-only; the
        scorecard never trades — this is the one-call production
        verification surface (mirrors /api/iceberg-status)."""
        try:
            import time
            with db.tx() as c:
                from . import ice_shadow
                return {"ok": True, **ice_shadow.status(db, c, cfg, time.time())}
        except Exception as e:
            import logging
            logging.getLogger('uvicorn.error').exception('ice-shadow-status failed')
            return {"ok": False, "error": str(e)}

    @app.get('/api/live-combo-scorecard')
    def live_combo_scorecard_summary(request: Request):
        """Trailing-28-day stats for the post-prune live futures combos
        (trades, win rate, PF, net $), flagging PF < 1.0 combos as the
        kill-rule watch. Read-only; nothing is enforced by this endpoint.
        Query param: days (default 28)."""
        try:
            import time
            days = float(request.query_params.get('days', 28))
            days = max(1.0, min(days, 90.0))
            with db.tx() as c:
                from . import live_combo_scorecard
                return {"ok": True,
                        **live_combo_scorecard.summarize(db, c, time.time(),
                                                         days=days)}
        except Exception as e:
            import logging
            logging.getLogger('uvicorn.error').exception(
                'live-combo-scorecard failed')
            return {"ok": False, "error": str(e)}

    @app.get('/api/scanner-shadow-scorecard')
    def scanner_shadow_scorecard_summary(request: Request):
        """Seat/shadow split for the 0DTE scanner (underlying-first
        validation, 2026-10-25): the effective paper seats, per-cell
        shadow stats (scored alerts, PF), and graduation flags against
        the >=20 scored / PF >= 1.2 bar. Read-only; graduation is
        flagged for a human decision, never auto-promoted."""
        try:
            with db.tx() as c:
                from . import scanner_shadow
                return {"ok": True,
                        **scanner_shadow.scorecard(db, c, cfg)}
        except Exception as e:
            import logging
            logging.getLogger('uvicorn.error').exception(
                'scanner-shadow-scorecard failed')
            return {"ok": False, "error": str(e)}

    @app.post('/api/tradermatrix-intel/web-scrape')
    async def tradermatrix_intel_web_scrape(request: Request):
        """Store web-scraped TraderMatrix tool data (Sector Flow, Earnings Flow,
        Reversal Finder).

        Public for cron. Evidence-only store: the scheduled tradermatrix-web-scrape
        worker (3x daily) POSTs the JSON it scraped from the three web-only tools
        (no API endpoints exist for them). The engine and Simple page read it back
        via GET /api/tradermatrix-intel. Nothing consumes it for order generation,
        so a malformed or hostile payload cannot cause trades; schema-validated
        anyway and malformed payloads are rejected.
        """
        try:
            payload = await request.json()
        except Exception:
            return {"ok": False, "error": "Invalid JSON body"}
        if not isinstance(payload, dict):
            return {"ok": False, "error": "Body must be a JSON object"}
        run = payload.get("run")
        if run not in ("morning", "midday", "afternoon"):
            return {"ok": False, "error": "run must be 'morning', 'midday' or 'afternoon'"}
        errors = payload.get("errors", [])
        if not isinstance(errors, list):
            return {"ok": False, "error": "errors must be a list"}
        record = {
            "date": payload.get("date"),
            "run": run,
            "scraped_at": payload.get("scraped_at"),
            "sector_flow": payload.get("sector_flow", []),
            "earnings_flow": payload.get("earnings_flow", []),
            "reversal_finder": payload.get("reversal_finder", []),
            "errors": errors[:20],
        }
        for key in ("sector_flow", "earnings_flow", "reversal_finder"):
            rows = record[key]
            if not isinstance(rows, list):
                return {"ok": False, "error": f"{key} must be a list"}
            if len(rows) > 200:
                return {"ok": False, "error": f"{key} too large (max 200 rows)"}
            for row in rows:
                if not isinstance(row, dict):
                    return {"ok": False, "error": f"{key} rows must be objects"}
        try:
            with db.tx() as c:
                db.put(c, "intel:web_scrape", record)
            return {"ok": True, "stored": True, "run": run,
                    "counts": {k: len(record[k])
                               for k in ("sector_flow", "earnings_flow",
                                         "reversal_finder")}}
        except Exception:
            import logging
            logging.getLogger('uvicorn.error').exception('web-scrape store failed')
            return {"ok": False, "error": "Store failed. Check server logs."}

    @app.post('/api/admin/archive-create-index')
    @app.get('/api/admin/archive-create-index')
    def post_archive_create_index():
        """Create (kind, id) index for archive queries. Admin-only.
        Uses CONCURRENTLY to avoid locking. Takes a while on 133M rows."""
        import threading
        _idx_state = getattr(post_archive_create_index, '_state',
                             {'running': False})
        if _idx_state['running']:
            return {'ok': False, 'error': 'Already running'}
        _idx_state['running'] = True
        post_archive_create_index._state = _idx_state

        def _run():
            try:
                with db.engine.connect() as conn:
                    conn.execute(__import__('sqlalchemy').text(
                        "CREATE INDEX CONCURRENTLY IF NOT EXISTS "
                        "ix_events_kind_id ON events (kind, id)"))
                    conn.commit()
                _idx_state['result'] = 'Index created'
            except Exception as e:
                _idx_state['error'] = str(e)[:1000]
            finally:
                _idx_state['running'] = False

        threading.Thread(target=_run, daemon=True).start()
        return {'ok': True, 'started': True}

    @app.post('/api/admin/archive-reset')
    @app.get('/api/admin/archive-reset')
    def post_archive_reset():
        """Reset archive progress (clears destination lock). Admin-only.
        Use when switching archive destinations."""
        import os, hashlib
        from .archive_schedule import KEY
        bucket = os.environ.get('ARCHIVE_BUCKET', '')
        destination = hashlib.sha256(bucket.encode()).hexdigest()
        with db.tx() as c:
            # Set fresh progress with correct destination
            db.put(c, KEY, dict(frontier=0, audit_cursor=0, audit_target=0,
                               verified_ranges=0, repairs=0, audit_passes=0,
                               width=100000, destination=destination))
        return {'ok': True, 'reset': True, 'destination': destination[:16]}
    @app.post('/api/admin/reset-futures-paper')
    async def post_reset_futures_paper(request: Request):
        # One-shot destructive reset of the ICT futures paper book, for
        # starting a fresh sample. Password-gated by the app guard (this
        # path is not in the public set) and requires
        # {"confirm": "reset-futures-paper"} in the JSON body as a second
        # key. Also accepts form-encoded confirm for the admin UI.
        # Clears paper trades, open paper positions, and the futures
        # paper-risk ledger; the paper_decision audit log is preserved.
        confirm = None
        # Read body once; try JSON, then form-encoded.
        try:
            raw = await request.body()
            ctype = request.headers.get('content-type', '')
            if 'application/json' in ctype:
                import json as _json
                body = _json.loads(raw.decode('utf-8'))
                if isinstance(body, dict):
                    confirm = body.get('confirm')
            else:
                from urllib.parse import parse_qs
                form = parse_qs(raw.decode('utf-8'))
                vals = form.get('confirm')
                if vals:
                    confirm = vals[0]
        except Exception:
            pass
        if confirm != 'reset-futures-paper':
            raise HTTPException(400, 'body must confirm reset-futures-paper')
        from . import ict_paper
        # Retry loop for lock contention: the engine holds row locks during
        # its per-tick updates. If we hit LockNotAvailable, rollback and
        # retry after a brief pause. The engine's transactions are short,
        # so a retry usually succeeds between ticks.
        import time as _time
        last_err = None
        for attempt in range(5):
            try:
                with db.tx() as c:
                    counts = ict_paper.reset_paper_book(db, c, time.time())
                break
            except Exception as e:
                last_err = e
                err_str = str(e).lower()
                # Only retry on lock contention; other errors fail fast
                if 'lock' not in err_str and 'timeout' not in err_str:
                    import traceback
                    return {"error": str(e), "traceback": traceback.format_exc(limit=10)}
                if attempt < 4:
                    _time.sleep(1.5 * (attempt + 1))  # backoff: 1.5s, 3s, 4.5s, 6s
                continue
        else:
            import traceback
            return {"error": "Reset failed after 5 attempts (lock contention with running engine). Try again in a moment.",
                    "last_error": str(last_err)}
        return {'reset': True, **counts}

    @app.get('/api/option-stream-parity')
    def get_option_stream_parity():
        # Massive vs Alpaca side-by-side comparison for the migration.
        from .alpaca_option_stream import compare_sources
        try:
            return compare_sources(db)
        except Exception:
            # Public endpoint: log the traceback server-side, return clean
            # error JSON (audit #3, same rule as the 2026-10-15 cleanup).
            import logging
            logging.getLogger('uvicorn.error').exception('option-stream-parity failed')
            return {"error": "Option stream parity failed. Check server logs."}

    @app.get('/api/option-ideas')
    def get_option_ideas():
        # Swing ideas (1-21 DTE) for the dashboard Ideas section.
        from .option_ideas import ideas
        from sqlalchemy import select, desc
        try:
            with db.tx() as c:
                rows = c.execute(
                    select(ideas).order_by(desc(ideas.c.created)).limit(50)
                ).mappings().all()
                out = []
                for r in rows:
                    p = r.get("payload") or {}
                    out.append({
                        "id": r.get("id"),
                        "underlying": r.get("underlying"),
                        "status": r.get("status"),
                        "created": r.get("created"),
                        "contract": p.get("contract", {}),
                        "signal": p.get("signal", {}),
                    })
                return {"ideas": out}
        except Exception as e:
            import traceback
            return {"error": str(e), "traceback": traceback.format_exc(limit=5)}

    @app.get('/api/alpaca-stream-status')
    def get_alpaca_stream_status():
        # Diagnostic: BOTH option streams, always present and labeled.
        # The old version returned Massive's row alone whenever Massive
        # had subscriptions — a healthy Massive row masked a dead Alpaca
        # stream for weeks (audit #11, 2026-10-19). Never substitute one
        # stream's health for the other's.
        try:
            with db.tx() as c:
                h_alpaca = db.get(c, "health:alpaca_option_stream", {})
                h_option = db.get(c, "health:option_stream", {})
            now = time.time()

            def shaped(h, source):
                out = dict(h)
                out['_source'] = source
                checked = h.get('checked_at')
                out['age_seconds'] = round(now - checked, 1) if checked else None
                return out

            return {"alpaca": shaped(h_alpaca, 'alpaca_option_stream'),
                    "massive": shaped(h_option, 'option_stream')}
        except Exception:
            # Public endpoint: log the traceback server-side, return clean
            # error JSON (audit #3, same rule as the 2026-10-15 cleanup).
            import logging
            logging.getLogger('uvicorn.error').exception('alpaca-stream-status failed')
            return {"error": "Alpaca stream status failed. Check server logs."}

    @app.get('/api/provider-usage')
    def get_provider_usage(request: Request):
        # Provider cost-effectiveness monitor.
        # Shows API call volume, success rate, and cost per provider.
        # Use ?days=7 for weekly summary, ?day=YYYY-MM-DD for specific day.
        # (Was permanently broken: it imported flask's request inside this
        # FastAPI app — audit #3. Now uses the FastAPI request like every
        # other handler.)
        from .provider_monitor import get_daily_usage, get_all_providers_usage, get_weekly_summary
        try:
            days = request.query_params.get('days', '1')
            day = request.query_params.get('day')

            with db.tx() as c:
                # Trick: provider_monitor expects db with .conn and .get/.put
                # We pass db directly and use c for the context
                class DBCtx:
                    def __init__(self, db, c):
                        self.db = db
                        self.conn = c
                    def get(self, c, k, d=None):
                        return self.db.get(c, k, d)
                    def put(self, c, k, v):
                        return self.db.put(c, k, v)

                ctx = DBCtx(db, c)
                if days == '7':
                    result = get_weekly_summary(ctx)
                elif day:
                    result = get_all_providers_usage(ctx, day)
                else:
                    result = get_all_providers_usage(ctx)

            return {"providers": result}
        except Exception:
            import logging
            logging.getLogger('uvicorn.error').exception('provider-usage failed')
            return {"error": "Provider usage failed. Check server logs."}

    @app.get('/api/deck')
    def get_deck():
        # Command deck: one aggregated at-a-glance payload for the tile grid.
        # Each tile shows its key metric; details stay in the full sections.
        from . import darkpool, iv_rank, flow_pulse, squeeze, apex_magnet
        from .futures import futures_session
        now = time.time()
        with db.tx() as c:
            dp = darkpool.display(db, c, now)
            iv = iv_rank.display(db, c, now)
            fp = flow_pulse.display(db, c, now, days=1)
            sq = squeeze.display(db, c, now, days=1)
            ax = apex_magnet.display(db, c, now)
            # Gamma walls for the index ETFs.
            gamma = {}
            for sym in ("SPY", "QQQ"):
                g = db.get(c, "gamma_levels:" + sym) or {}
                if g.get("levels"):
                    gamma[sym] = g["levels"]
            # Day board A+ setups for today (Chicago date).
            import datetime
            today = datetime.datetime.fromtimestamp(
                now, datetime.timezone(datetime.timedelta(hours=-5))).strftime("%Y-%m-%d")
            board = db.get(c, "day_board:" + today, {}) or {}
            aplas = [s for s in (board.get("setups") or []) if s.get("grade") == "A+"]
            sess = futures_session(now)
            # Recent alerts for the deck tile.
            alert_rows = db.recent(c, "alert", limit=5)
            alerts = [{"ts": a.get("ts"), "kind": (a.get("payload") or {}).get("kind"),
                       "text": (a.get("payload") or {}).get("text") or (a.get("payload") or {}).get("title")}
                      for a in alert_rows]
            return {"asof": now,
                    "flow_pulse": (fp.get("pulses") or [])[:3],
                    "darkpool": {"print_count": dp.get("print_count", 0),
                                 "symbols": (dp.get("symbols") or [])[:5],
                                 "status": dp.get("status")},
                    "iv_rank": {s: v for s, v in (iv.get("ranks") or {}).items()
                                if s in ("SPY", "QQQ", "IWM")},
                    "gamma": gamma,
                    "day_board_aplus": [{"symbol": s.get("symbol"), "score": s.get("score")}
                                        for s in aplas[:5]],
                    "apex": (ax.get("signals") or [])[:5],
                    "squeeze": sq.get("states") or {},
                    "futures_session": {"is_open": sess.get("is_open"),
                                         "entry_open": sess.get("entry_open"),
                                         "day": sess.get("day")},
                    "alerts": alerts}

    @app.get('/api/darkpool')
    def get_darkpool():
        # Evidence-only dark pool flow via MCP.
        from .darkpool import display
        with db.tx() as c:
            return display(db,c,time.time())

    @app.get('/api/iv-rank')
    def get_iv_rank():
        # Evidence: IV rank per symbol for premium bias.
        from .iv_rank import display
        with db.tx() as c:
            return display(db,c,time.time())

    @app.get('/api/gap-continuation')
    def get_gap_continuation():
        from .gap_continuation import display
        with db.tx() as c:
            return display(db,c,time.time())

    @app.get('/api/breakouts')
    def get_breakouts():
        from .breakouts import display
        with db.tx() as c:
            return display(db,c,time.time())

    @app.get('/api/day-trading-board')
    def get_day_trading_board():
        from .day_trading_board import display
        with db.tx() as c:
            return display(db,c,time.time())

    # ICT futures concept detectors (Phase 1: evidence-only, read-only).
    @app.get('/api/ict-session-liquidity')
    def get_ict_session_liquidity():
        from .session_liquidity import display
        with db.tx() as c:
            return display(db,c,time.time())

    @app.get('/api/ict-htf-levels')
    def get_ict_htf_levels():
        from .htf_levels import display
        with db.tx() as c:
            return display(db,c,time.time())

    @app.get('/api/ict-turtle-soup')
    def get_ict_turtle_soup():
        from .turtle_soup import display
        with db.tx() as c:
            return display(db,c,time.time())

    @app.get('/api/ict-smt-divergence')
    def get_ict_smt_divergence():
        from .smt_divergence import display
        with db.tx() as c:
            return display(db,c,time.time())

    @app.get('/api/ict-aoi-zones')
    def get_ict_aoi_zones():
        from .aoi_zones import display
        with db.tx() as c:
            return display(db,c,time.time())

    @app.get('/api/ict-aoi-fade')
    def get_ict_aoi_fade():
        from .aoi_fade import display
        with db.tx() as c:
            return display(db,c,time.time())

    @app.get('/api/ict-tier-a-b')
    def get_ict_tier_a_b():
        from .tier_a_b import display
        with db.tx() as c:
            return display(db,c,time.time())

    @app.get('/api/ict-golden-zone')
    def get_ict_golden_zone():
        from .golden_zone import display
        with db.tx() as c:
            return display(db,c,time.time())

    @app.get('/api/ict-bos-fvg')
    def get_ict_bos_fvg():
        from .bos_fvg import display
        with db.tx() as c:
            return display(db,c,time.time())

    @app.get('/api/ict-bos-gz-vwap')
    def get_ict_bos_gz_vwap():
        from .bos_gz_vwap import display
        with db.tx() as c:
            return display(db,c,time.time())

    @app.get('/api/ict-paper-attribution')
    def get_ict_paper_attribution():
        from .ict_paper import attribution
        with db.tx() as c:
            return {'asof': time.time(), 'attribution': attribution(db, c)}

    @app.get('/api/yt-rumers-box')
    def get_yt_rumers_box():
        from .rumers_box import display
        with db.tx() as c:
            return display(db,c,time.time())

    @app.get('/api/trend-bias')
    def get_trend_bias():
        from .trend_bias import display
        with db.tx() as c:
            return display(db,c,time.time())

    class PickCheckIn(BaseModel):
        ticker:str=Field(min_length=1,max_length=12)
        direction:str=Field(min_length=1,max_length=10)
        entry:float|None=None
        target:float|None=None
        source:str=Field(default='',max_length=120)

    @app.post('/api/pick-check')
    def post_pick_check(pick:PickCheckIn):
        from .pick_check import check
        try:
            with db.tx() as c:
                return check(db,c,time.time(),pick.ticker,pick.direction,pick.entry,pick.target,pick.source,cfg)
        except ValueError as e:raise HTTPException(400,str(e))

    @app.get('/api/pick-check/auto')
    def auto_pick_check(ticker:str=Query(...,min_length=1,max_length=12),
                        direction:str=Query(...,min_length=1,max_length=10),
                        entry:float|None=None,target:float|None=None,
                        invalidation:float|None=None,
                        pattern:str|None=Query(None,max_length=80),
                        score:float|None=None,
                        source:str=Query('flash_agentic',max_length=120)):
        # GET variant of the pick checker for automation (e.g. the Flash Agentic
        # watch) that can only issue GETs. Same evidence-only check, same logging.
        from .pick_check import check
        try:
            with db.tx() as c:
                return check(db,c,time.time(),ticker,direction,entry,target,source,cfg,
                             pattern=pattern,setup_score=score,invalidation=invalidation)
        except ValueError as e:raise HTTPException(400,str(e))

    @app.get('/api/pick-check/recent')
    def get_pick_check_recent(limit:int=Query(1,ge=1,le=100)):
        from .pick_check import recent
        with db.tx() as c:
            return {'checks':recent(db,c,limit)}

    @app.get('/api/pick-check/scorecard')
    def get_pick_check_scorecard(limit:int=Query(1,ge=1,le=200),horizon:int=Query(5,ge=1,le=20)):
        from . import pick_scorecard
        with db.tx() as c:
            return pick_scorecard.scorecard(db,c,time.time(),limit=limit,horizon_sessions=horizon)

    @app.get('/api/ticker-read')
    def get_ticker_read(symbol:str=Query(...,min_length=1,max_length=12)):
        # Mechanical ticker read: structured directional read from Compass's
        # own data. Evidence only — no entries, no targets, no trade signal.
        from .ticker_read import read
        return read(db, symbol, time.time())

    @app.get('/api/discovery')
    def get_discovery():
        from .discovery import report
        with db.tx() as c:
            from .weekday_candidates import report as weekday_report
            now=time.time()
            return {**report(db,c,now),'weekday':weekday_report(db,c,now)}

    @app.get('/api/swing-study')
    def get_swing_study():
        with db.tx() as c:
            return {**db.get(c,'swing-flow-study-v1:report',{}),'worker':db.get(c,'swing-flow-study-v1:worker',{})}

    @app.get('/api/spy-study')
    def get_spy_study():
        with db.tx() as c:
            return {**db.get(c,'spy-plan-0dte-v1:report',{}),'worker':db.get(c,'spy-plan-0dte-v1:worker',{}),
                'timeframes':{**db.get(c,'spy-timeframes-v1:report',{}),'worker':db.get(c,'spy-timeframes-v1:worker',{})}}

    @app.get('/api/spy-timeframes/records')
    def get_spy_timeframe_records(timeframe:int=Query(0),offset:int=Query(0,ge=0),limit:int=Query(100,ge=1,le=100)):
        from .spy_timeframe_report import records
        try:
            with db.tx() as c:return records(c,time.time(),timeframe=timeframe,offset=offset,limit=limit)
        except ValueError as error:raise HTTPException(400,str(error)) from error

    @app.get('/api/spy-study/records')
    def get_spy_study_records(cohort:str=Query('all',max_length=30),limit:int=Query(100,ge=1,le=100),
            asof:float|None=Query(None,gt=0,allow_inf_nan=False),cursor:str=Query('',max_length=1024)):
        from .spy_study_report import record_page
        try:
            with db.tx() as c:return record_page(c,time.time(),cohort=cohort,limit=limit,asof=asof,cursor=cursor)
        except ValueError as error:raise HTTPException(400,str(error)) from error

    @app.get('/api/spy-study/marks/{id}')
    def get_spy_study_marks(id:str,limit:int=Query(100,ge=1,le=100),
            asof:float|None=Query(None,gt=0,allow_inf_nan=False),cursor:str=Query('',max_length=1024)):
        from .spy_study_report import mark_page
        try:
            with db.tx() as c:return mark_page(c,time.time(),id,limit=limit,asof=asof,cursor=cursor)
        except ValueError as error:raise HTTPException(400,str(error)) from error
        except LookupError as error:raise HTTPException(404,str(error)) from error

    @app.get('/api/swing-study/records')
    def get_swing_study_records(cohort:str=Query('all',max_length=30),limit:int=Query(100,ge=1,le=100),
            asof:float|None=Query(None,gt=0,allow_inf_nan=False),cursor:str=Query('',max_length=1024)):
        from .swing_study_report import record_page
        try:
            with db.tx() as c:return record_page(c,time.time(),cohort=cohort,limit=limit,asof=asof,cursor=cursor)
        except ValueError as error:raise HTTPException(400,str(error)) from error

    @app.get('/api/tm-study/records')
    def get_tm_records(cohort:str=Query('all',max_length=30),limit:int=Query(100,ge=1,le=100),
            asof:float|None=Query(None,gt=0,allow_inf_nan=False),cursor:str=Query('',max_length=1024)):
        from .tm_reporting import record_page
        try:
            with db.tx() as c:return record_page(c,time.time(),cohort=cohort,limit=limit,asof=asof,cursor=cursor)
        except ValueError as error:raise HTTPException(400,str(error)) from error

    @app.get('/api/tm-study/record')
    def get_tm_record(id:str=Query(...,pattern=r'^[a-f0-9]{64}$')):
        from .tm_reporting import detail
        with db.tx() as c:result=detail(c,id)
        if result is None:raise HTTPException(404,'Unknown TM study record')
        return result

    @app.get('/api/setup-study/records')
    def get_setup_records(cohort:str=Query('all',pattern=r'^(all|alerted|quiet)$'),
            limit:int=Query(100,ge=1,le=100),
            asof:float|None=Query(None,gt=0,allow_inf_nan=False),
            cursor:str=Query('',max_length=1024)):
        from .setup_reporting import record_page
        try:
            with db.tx() as c:
                return record_page(c,setup_trials,time.time(),cohort=cohort,limit=limit,asof=asof,cursor=cursor)
        except ValueError as error:
            raise HTTPException(400,str(error)) from error

    @app.get("/api/setup-study/record")
    def get_setup_record(id: str):
        with db.tx() as c:
            row=c.execute(select(setup_trials.c.payload).where(setup_trials.c.id==id)).scalar_one_or_none()
        if row is None: raise HTTPException(404,"Unknown setup trial")
        return row

    @app.get("/api/projects")
    def get_projects():
        with db.tx() as c: return projects_snapshot(db,c,cfg,time.time())

    @app.get('/api/projects/morning/report')
    def get_morning_report(limit:int=Query(100,ge=1,le=200),
            start:str=Query('',max_length=10),end:str=Query('',max_length=10),
            ticker:str=Query('',max_length=50,pattern=r'^[A-Za-z0-9_:!.\-]*$'),
            stream:str=Query('',max_length=32,pattern=r'^[A-Za-z0-9_\-]*$'),download:bool=False):
        try:
            with db.tx() as c: report=morning_report(db,c,time.time(),limit,start,end,ticker.upper(),stream)
        except ValueError as exc:raise HTTPException(422,str(exc)) from exc
        headers={'Content-Disposition':'attachment; filename="morning-stock-research.json"'} if download else None
        return JSONResponse(report,headers=headers)

    @app.get('/api/daily-results')
    def get_daily_results(session_day:str=Query('',max_length=10),download:bool=False):
        from .daily_results import build as daily_results
        try:
            with db.tx() as c: report=daily_results(db,c,cfg,time.time(),session_day or None)
        except ValueError as exc: raise HTTPException(422,str(exc)) from exc
        headers={'Content-Disposition':'attachment; filename="daily-results.json"'} if download else None
        return JSONResponse(report,headers=headers)

    @app.get('/api/summary')
    def get_summary():
        from .summary import build as summary_build
        with db.tx() as c:
            return summary_build(db, c, time.time())

    @app.get('/api/daily-status')
    def get_daily_status(day:str=Query('',max_length=10)):
        from .daily_status import build as daily_status_build
        try:
            with db.tx() as c:
                return daily_status_build(db, c, cfg, time.time(), day or None)
        except ValueError as exc:
            raise HTTPException(422,str(exc)) from exc

    @app.get("/api/secondary")
    def get_secondary():
        with db.tx() as c: return secondary_snapshot(db,c,time.time(),clock=time.time)

    @app.get("/api/secondary/record")
    def get_secondary_record(id:str):
        if not re.fullmatch(r"[a-f0-9]{64}",id): raise HTTPException(422,"Invalid review identity")
        with db.tx() as c:
            row=c.execute(select(secondary_reviews).where(secondary_reviews.c.id==id)).mappings().first()
        if row is None: raise HTTPException(404,"Review not found")
        return dict(row)

    @app.get('/api/observation-audit')
    def observation_audit_report():
        with db.tx() as c:
            return db.get(c, 'observation_audit:report', {'status':'waiting'})

    @app.get('/api/secondary/report')
    def get_secondary_report(since:float):
        from .secondary import build_report
        try:
            with db.tx() as c:
                return build_report(db,c,time.time(),since=since)
        except ValueError as error:
            raise HTTPException(422,str(error)) from error

    @app.get("/api/projects/record")
    def get_project_record(project:str,id:str):
        if project not in PROJECTS or len(id)>1000: raise HTTPException(422,"Invalid source identity")
        with db.tx() as c:
            row=c.execute(select(project_records.c.payload,project_records.c.context).where(
                project_records.c.project==project,project_records.c.source_id==id)).mappings().first()
        if row is None: raise HTTPException(404,"Source record not found")
        return {"project":project,"record":row['payload'],"context":row['context']}

    @app.get('/api/research/feeds')
    def get_research_feeds():
        # Lightweight catalog for the Research tab dropdown. The full feeds
        # list also ships in the studies tier, but that payload is large
        # enough to stall first paint; this lets the tab populate instantly.
        from .research import catalog
        with db.tx() as c:
            return catalog(db,c,cfg,time.time())

    @app.get('/api/research')
    def get_research(key:str):
        allowed={feed.key for feed in FEEDS}|{'apex_'+symbol for symbol in cfg.watch_symbols}
        if key not in allowed:
            raise HTTPException(400,'Unknown research source')
        with db.tx() as c:
            value=db.get(c,'research:'+key)
        return value or {'key':key,'status':'waiting','items':[],'data':None,'source_ts':None,'received':None}

    @app.get('/api/matrix')
    def get_matrix(symbol:str):
        if symbol not in cfg.watch_symbols:
            raise HTTPException(400,'Unknown watchlist symbol')
        with db.tx() as c:
            item=db.get(c,'matrix:'+symbol)
        return item or {'symbol':symbol,'status':'waiting','strikes':[],'expirations':[]}

    @app.get('/api/gamma-flip')
    def get_gamma_flip(symbol:str):
        # Evidence-only regime context; futures GEX symbols included.
        if symbol not in set(cfg.watch_symbols) | {'NQ','ES'}:
            raise HTTPException(400,'Unknown symbol')
        with db.tx() as c:
            item=db.get(c,'gamma_flip:'+symbol)
        return item or {'symbol':symbol,'status':'waiting','flip':None}

    @app.get('/api/gamma-levels')
    def get_gamma_levels(symbol:str):
        # Evidence-only dealer levels (call wall, put wall, neutral gamma).
        if symbol not in set(cfg.watch_symbols) | {'NQ','ES'}:
            raise HTTPException(400,'Unknown symbol')
        with db.tx() as c:
            item=db.get(c,'gamma_levels:'+symbol)
        return item or {'symbol':symbol,'status':'waiting','levels':None}

    @app.get('/api/scanner')
    def get_scanner():
        with db.tx() as c:
            return scanner_snapshot(db,c,cfg,time.time())

    def _bar_rows(c,symbol,limit):
        """Recent bar rows for a symbol, resolving a bare futures alias
        to its dated-contract key exactly as /api/bars does."""
        rows=db.recent(c,"bar",symbol,limit=limit)
        if not rows and "@" not in symbol:
            # Futures bars are keyed by the DATED contract the
            # Databento writer resolves (e.g. "MESZ6@<iid>"), never
            # the continuous alias. Resolve exactly the way the ICT
            # detectors do (ict_common.resolve_bar_key over the
            # bar_window keys), then fall back to an events range
            # scan for any "<alias>@<iid>" keys. (The first version
            # of this used a parameterized LIKE, whose generic plan
            # ignored the (kind, symbol, ts) index and died on the
            # statement timeout in production, 2026-10-22.)
            from .ict_common import resolve_bar_key
            variant=resolve_bar_key(db,c,symbol)
            if variant and variant!=symbol:
                rows=db.recent(c,"bar",variant,limit=limit)
            if not rows:
                from sqlalchemy import text as sql_text
                found=c.execute(sql_text(
                    _bars_fallback_stmt(c.dialect.name)),
                    {"lo":symbol+"@","hi":symbol+"@\uffff",
                     "since":time.time()-14*86400}).scalar()
                if found:
                    rows=db.recent(c,"bar",found,limit=limit)
        return rows

    @app.get("/api/bars")
    def get_bars(symbol:str,limit:int=120):
        limit=min(max(limit,1),1000)
        with db.tx() as c:
            return _bar_rows(c,symbol,limit)

    @app.get("/api/chart-markers")
    def get_chart_markers(symbol:str,limit:int=200):
        """Detector signal markers for the Compass Chart, for one symbol.

        Stocks: MU-scalp gap/spike fades (alert events, source mu_scalp).
        Futures: the ICT + YouTube-method detector signal events, keyed by
        the continuous alias (MNQ.c.0 etc.). All payloads share
        direction/entry/stop/target, so markers normalize to
        {ts, label, direction, entry, stop, target} newest first.
        """
        kinds={
            'ict_aoi_fade_signal':'AOI Fade','ict_aoi_signal':'AOI Zones',
            'ict_bos_fvg_signal':'BOS+FVG','ict_bos_gz_vwap_signal':'BOS+GZ/VWAP',
            'ict_continuation_signal':'Continuation',
            'ict_golden_zone_signal':'Golden Zone',
            'ict_session_liquidity_signal':'Session Liquidity',
            'ict_turtle_soup_signal':'Turtle Soup',
            'ict_smt_signal':'SMT Divergence',
            'morning_drive_signal':'Morning Drive','icc_signal':'ICC',
            'rumers_box_signal':'Rumers Box',
        }
        scalp_labels={'mu_gap_fade':'Gap Fade','mu_spike_fade':'Spike Fade'}
        out=[]
        with db.tx() as c:
            for kind,label in kinds.items():
                for row in db.recent(c,kind,symbol,limit=60):
                    p=row.get('payload') or {}
                    out.append({'ts':row.get('ts'),'label':label,'id':row.get('id'),
                                'direction':str(p.get('direction') or '').lower(),
                                'entry':p.get('entry'),'stop':p.get('stop'),
                                'target':p.get('target')})
            for row in db.recent(c,'alert',symbol,limit=60):
                if row.get('source')!='mu_scalp':
                    continue
                p=row.get('payload') or {}
                label=scalp_labels.get(p.get('detector'))
                if not label:
                    continue
                out.append({'ts':row.get('ts'),'label':label,'id':row.get('id'),
                            'direction':str(p.get('direction') or '').lower(),
                            'entry':p.get('entry'),'stop':p.get('stop'),
                            'target':p.get('target')})
            # Window + scale guard: the chart draws the newest 600 bars,
            # so markers older than that window (e.g. a detector that
            # last fired weeks ago, when the future traded thousands of
            # points away) can only render as a misleading stack clamped
            # to the chart's left edge, and a marker stamped on the wrong
            # instrument's scale is wrong at any age. Historical signal
            # rows are NOT rewritten; the endpoint simply serves only
            # markers that belong on the chart the caller is drawing.
            # With no bars stored there is no window to judge against
            # and markers pass through unfiltered.
            bars=_bar_rows(c,symbol,600)
            if bars:
                start=min(r.get('ts') or 0 for r in bars)
                lows,highs=[],[]
                for r in bars:
                    p=r.get('payload') or {}
                    if p.get('l'): lows.append(p['l'])
                    if p.get('h'): highs.append(p['h'])
                band=None
                if lows and highs:
                    band=(min(lows)*0.90,max(highs)*1.10)
                def _in_window(m):
                    if m['ts']<start:
                        return False
                    if band is None or m.get('entry') is None:
                        return True
                    try:
                        entry=float(m['entry'])
                    except (TypeError,ValueError):
                        return False
                    return band[0]<=entry<=band[1]
                out=[m for m in out if _in_window(m)]
        out=[m for m in out if m['ts']]
        out.sort(key=lambda m:m['ts'],reverse=True)
        return out[:max(1,min(limit,500))]

    @app.get("/api/alert-detail")
    def get_alert_detail(id:int):
        """One stored alert/signal record + the drawing its detector
        published (alert charts, 2026-12-10). Read-only; session-gated
        like /api/bars. The drawing is copied from the record's own
        payload by compass/alert_chart — never recomputed. Sweep
        lifecycle rows resolve their episode record (whose signal block
        was frozen at creation) for the opening-range band. A record
        with no drawable geometry returns drawing=null plus the plain
        reason, so the chart can say so instead of inventing lines."""
        from .alert_chart import drawing_for,no_drawing_reason
        from .store import stock_sweeps_episodes,futures_sweep_episodes
        with db.tx() as c:
            row=c.execute(select(events).where(events.c.id==id)).mappings().first()
            if row is None:
                raise HTTPException(404,'Unknown alert')
            row=dict(row)
            episode=None
            if row['kind'] in ('stock_sweeps','futures_sweep'):
                table=(stock_sweeps_episodes if row['kind']=='stock_sweeps'
                       else futures_sweep_episodes)
                episode_id=(row.get('payload') or {}).get('episode_id')
                if episode_id:
                    episode=c.execute(select(table.c.payload).where(
                        table.c.id==episode_id)).scalars().first()
        drawing=drawing_for(row,episode=episode)
        return {'id':row['id'],'kind':row['kind'],'source':row['source'],
                'symbol':row['symbol'],'ts':row['ts'],'drawing':drawing,
                'reason':None if drawing else no_drawing_reason(row)}

    @app.get("/api/events")
    def get_events(kind:str="alert",limit:int=100):
        if kind not in {"alert","alert_delivery","signal","bar","daily","flow","vendor_flow","mapping","exposure","matrix_raw","research","opportunity","opportunity_update","secondary_review","secondary_error"}:
            raise HTTPException(400,"Unsupported event kind")
        with db.tx() as c: return db.recent(c,kind,limit=min(max(limit,1),1000))

    @app.get("/api/readiness")
    def readiness():
        data=snapshot()
        required=["alpaca_stocks","databento_futures","option_chain","option_stream"]
        status={h["name"]:h["status"] for h in data["health"]}
        return {"process_running":True,"live_validated":False,
            "checks":[{"name":k,"status":status.get(k,"not_started")} for k in required],
            "quotes":data["quote_checks"],"delivery":data["delivery"],
            "next":["Connections have been checked; open-market data quality remains unverified.",
                "Verify live quote ages and target-chain OI/Greek coverage during an open session.",
                "Verify nonempty TraderMatrix flow and advancing matrix source timestamps.",
                "Observe entries, stops and alerts before evaluating strategy performance."]}

    class AlertTest(BaseModel):
        request_id:uuid.UUID
        route:str='research'

    @app.post("/api/alerts/test")
    def test_alert(body:AlertTest):
        # Discord cleanup (Josh, 2026-12-29): a test post reached a
        # live channel on 2026-12-22, so the delivery-test path is
        # disabled unless DISCORD_TEST_ALERTS_ENABLED=true is set
        # explicitly on this service.
        if not getattr(cfg,'discord_test_alerts_enabled',False):
            raise HTTPException(403,'Discord test alerts are disabled')
        from .alert_routes import ROUTES
        if body.route not in ROUTES:
            raise HTTPException(422,'Unknown delivery route')
        now=time.time()
        key="test-alert:"+str(body.request_id)
        with db.tx() as c:
            existing=db.get(c,key)
            if existing: return existing
            status=db.get(c,"health:discord:"+body.route,db.get(c,"health:discord",{})).get("status")
            if status not in {"connected","delivered","error"}:
                raise HTTPException(409,"Discord worker has not verified its configuration yet")
            if not db.lease(c,"discord-test-rate",str(body.request_id),60):
                raise HTTPException(429,"A delivery test was requested in the last minute")
            db.append(c,"alert","owner","SYSTEM",now,{"mode":"TEST","status":"notification_test",
                "reason":"Explicit alert-channel check; no trade or position","request_id":str(body.request_id),
                "delivery_route":body.route},key)
            event_id=c.execute(select(events.c.id).where(events.c.key==key)).scalar_one()
            result={"event_id":event_id,"status":"queued","at":now}
            db.put(c,key,result)
        return result

    return app

app=create_app()
