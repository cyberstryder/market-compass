import os
from dataclasses import dataclass, field
from .universe import symbols, saved_watchlist, EXCLUDED_STOCKS

def env(k, default=""):
    return os.environ.get(k, default).strip()

def _env_float(k, default=0.0):
    try:
        return float(env(k, "") or default)
    except ValueError:
        return default

@dataclass
class Config:
    storage_budget_gb: float = field(default_factory=lambda: float(env("STORAGE_BUDGET_GB","0")))
    db: str = field(default_factory=lambda: env("DATABASE_URL","sqlite:///compass.db"))
    role: str = field(default_factory=lambda: env("COMPASS_ROLE","all"))
    password: str = field(default_factory=lambda: env("COMPASS_PASSWORD"))
    secret: str = field(default_factory=lambda: env("SESSION_SECRET"))
    local: bool = field(default_factory=lambda: env("COMPASS_LOCAL")=="true")
    stocks: tuple = field(default_factory=lambda: tuple(env("STOCK_SYMBOLS","SPY,QQQ,IWM,NVDA,AAPL").split(",")))
    # Sector ETFs for the day trading board's sector feed — QUOTES/BARS ONLY.
    # These must never enter the trading/scan universe: no option chains, no
    # 0DTE scanning, no paper trading. They exist solely so the sector
    # rotation feed (day_board_feeds.sector_dashboard_from_closes) has daily
    # bars. Wired into data collection via universe.data_symbols + the
    # "dayboard" project in secondary_data.coverage, deliberately separate
    # from cfg.stocks which drives every scanner and trading path.
    sector_etfs: tuple = field(default_factory=lambda: tuple(s.strip() for s in env("SECTOR_ETF_SYMBOLS","XLK,XLF,XLE,XLV,XLY,XLP,XLI,XLB,XLU,XLRE,XLC").split(",") if s.strip()))
    futures: tuple = field(default_factory=lambda: tuple(env("FUTURES_SYMBOLS","MES.c.0,MNQ.c.0").split(",")))
    extra_futures: tuple = field(default_factory=lambda: tuple(s.strip() for s in env("EXTRA_FUTURES_SYMBOLS","MGC.v.0,GC.v.0,MCL.v.0,CL.v.0,YM.v.0,MYM.v.0").split(",") if s.strip()))
    alpaca_key: str = field(default_factory=lambda: env("APCA_API_KEY_ID"))
    alpaca_secret: str = field(default_factory=lambda: env("APCA_API_SECRET_KEY"))
    # Dedicated OPRA stream keys (defaults to main keys if not set).
    # Use these to give the OPRA WebSocket its own API keys, avoiding
    # the 1-connection-per-account limit when another app (e.g. Obsidian)
    # holds a stream with the main keys.
    alpaca_opra_key: str = field(default_factory=lambda: env("APCA_OPRA_KEY_ID") or env("APCA_API_KEY_ID"))
    alpaca_opra_secret: str = field(default_factory=lambda: env("APCA_OPRA_SECRET_KEY") or env("APCA_API_SECRET_KEY"))
    # Alpaca API base URL: live (https://api.alpaca.markets) vs paper
    # (https://paper-api.alpaca.markets). Defaults to live; set to paper
    # explicitly for paper trading.
    alpaca_base_url: str = field(default_factory=lambda: env("APCA_API_BASE_URL", "https://api.alpaca.markets"))
    feed: str = field(default_factory=lambda: env("ALPACA_FEED","sip"))
    databento: str = field(default_factory=lambda: env("DATABENTO_API_KEY"))
    massive: str = field(default_factory=lambda: env("MASSIVE_API_KEY"))
    # Massive->Alpaca migration (2026-11-14): which vendor serves option
    # chain snapshots FIRST, everywhere chains are read (Collectors.chains
    # lanes and chain_eod.fetch_chain). 'alpaca' (the default since
    # 2026-11-16) makes Alpaca primary; 'massive' selected Massive
    # primary with Alpaca fallback while both were live. Massive was
    # CANCELLED 2026-11-16 and its key removed, so the Massive fallback
    # leg is inert in production; the default is 'alpaca' so a dropped
    # env var can never resurrect Massive-primary.
    chain_source: str = field(default_factory=lambda: env("OPTION_CHAIN_SOURCE","alpaca").strip().lower())
    # VIX has no Alpaca equivalent (Alpaca offers no index data). With
    # this flag on, vix_regime.scan falls back to Yahoo Finance ^VIX —
    # the same public reference source index_reference already uses for
    # ^GSPC — when Massive is absent or its VIX fetch fails. Default
    # off: VIX remains Massive-only, exactly as before.
    vix_yahoo_fallback: bool = field(default_factory=lambda: env("VIX_YAHOO_FALLBACK","false")=="true")
    matrix: str = field(default_factory=lambda: env("TRADERMATRIX_API_KEY"))
    fmp_key: str = field(default_factory=lambda: env("FMP_API_KEY",""))
    discord: str = field(default_factory=lambda: env("DISCORD_WEBHOOK_URL"))
    discord_routes: dict = field(default_factory=lambda: {
        key: env('DISCORD_' + key.upper() + '_WEBHOOK_URL')
        # Condensed 2026-09-28: one route per Discord channel. Dead variables
        # DISCORD_UNUSUAL_OPTIONS_WEBHOOK_URL, DISCORD_SWING_WEBHOOK_URL,
        # DISCORD_SYSTEM_WEBHOOK_URL and DISCORD_EXPOSURE_WEBHOOK_URL are gone.
        for key in ('spy_morning', 'options_0dte', 'intraday', 'magnets', 'options_ideas',
                    'smoothers', 'futures', 'research')})
    discord_fallback: bool = field(default_factory=lambda: env('DISCORD_SHARED_FALLBACK', 'true') == 'true')
    # Public origin of the dashboard, used for links out of the app
    # (alert-chart deep links appended to Discord alerts, 2026-12-10).
    # PUBLIC_BASE_URL wins; Railway injects RAILWAY_PUBLIC_DOMAIN on the
    # web service; the production domain is the fallback so the links
    # never silently vanish because an env var moved.
    public_base_url: str = field(default_factory=lambda: env("PUBLIC_BASE_URL") or ("https://" + env("RAILWAY_PUBLIC_DOMAIN") if env("RAILWAY_PUBLIC_DOMAIN") else "https://marketcompass.up.railway.app"))
    spy_morning_brief: bool = field(default_factory=lambda: env("SPY_MORNING_BRIEF_ENABLED", "false") == "true")
    spy_chart_discord: bool = field(default_factory=lambda: env("SPY_CHART_DISCORD_ENABLED", "true") == "true")
    # Discord delivery-test endpoint (POST /api/test-alert): disabled
    # unless explicitly enabled (Discord cleanup, Josh, 2026-12-29 —
    # a test post reached a live channel on 2026-12-22; the test path
    # no longer exists by default).
    discord_test_alerts_enabled: bool = field(default_factory=lambda: env("DISCORD_TEST_ALERTS_ENABLED", "false") == "true")
    # TradingView Master Suite webhook receiver (2027-01-01): Josh's
    # TradingView charts POST the suite's own alert() messages to
    # POST /api/webhooks/tradingview/master-suite?key=<token> on the
    # dashboard. TV webhooks cannot set custom headers, so the key in
    # the query string is the only credential (constant-time compared
    # in the handler; unset key = endpoint refuses everything).
    tv_master_suite_webhook_key: str = field(default_factory=lambda: env("TV_MASTER_SUITE_WEBHOOK_KEY"), repr=False)
    # Dedicated Discord channel for Master Suite cards. Unset = the
    # receiver is log-only: alerts are recorded as events and nothing
    # is posted. NEVER falls back to the shared or any other channel
    # webhook (compass/master_suite_webhook.py).
    master_suite_discord_webhook: str = field(default_factory=lambda: env("MASTER_SUITE_DISCORD_WEBHOOK_URL"))
    spy_timeframes_enabled: bool = field(default_factory=lambda: env("SPY_TIMEFRAMES_ENABLED", "false") == "true")
    paper_trading: bool = field(default_factory=lambda: env("PAPER_TRADING_ENABLED", "false") == "true")
    stock_paper_trades: bool = field(default_factory=lambda: env("STOCK_PAPER_TRADES", "false") == "true")
    risk: float = field(default_factory=lambda: float(env("SHADOW_RISK_DOLLARS","100")))
    max_entries: int = field(default_factory=lambda: int(env("SHADOW_MAX_ENTRIES","0")))
    setup_study: bool = field(default_factory=lambda: env("SETUP_STUDY_ENABLED","true")=="true")
    apex_magnet: bool = field(default_factory=lambda: env("APEX_MAGNET_ENABLED","true")=="true")
    apex_magnet_radius: float = field(default_factory=lambda: float(env("APEX_MAGNET_RADIUS","0.02")))
    apex_magnet_tolerance: float = field(default_factory=lambda: float(env("APEX_MAGNET_TOLERANCE","0.001")))
    magnet_push_enabled: bool = field(default_factory=lambda: env("MAGNET_PUSH_ENABLED","false")=="true")
    magnet_push_signals: tuple = field(default_factory=lambda: tuple(
        s.strip() for s in env("MAGNET_PUSH_SIGNALS","broke_through").split(",") if s.strip()))
    flow_pulse: bool = field(default_factory=lambda: env("FLOW_PULSE_ENABLED","true")=="true")
    zero_dte_paper: bool = field(default_factory=lambda: env("ZERO_DTE_PAPER_ENABLED","true")=="true")
    # 0DTE scanner seat/shadow split (underlying-first validation, 2026-10-25).
    # Empty = the validated defaults in compass/scanner_shadow.py. Override
    # format: "family:NAME,NAME;family2:NAME" (seats) / "family,family".
    scanner_paper_seats: str = field(default_factory=lambda: env("SCANNER_PAPER_SEATS",""))
    scanner_promoted_families: str = field(default_factory=lambda: env("SCANNER_PROMOTED_FAMILIES",""))
    # Whole-list 0DTE book (respec 2026-11-01): decision-time freshness
    # bound for the scanner trigger gate, and the operator seating action.
    # Seats default EMPTY — no grandfathering: AMD/MU/NFLX start in
    # Shadow under the respec and are seated only by an explicit env
    # action after a name-gate flag. Format matches SCANNER_PAPER_SEATS.
    scanner_trigger_quote_max_age: int = field(default_factory=lambda: int(env("SCANNER_TRIGGER_QUOTE_MAX_AGE","60")))
    odte_book_seated_names: str = field(default_factory=lambda: env("ODTE_BOOK_SEATED_NAMES",""))
    darkpool: bool = field(default_factory=lambda: env("DARKPOOL_ENABLED","true")=="true")
    iv_rank: bool = field(default_factory=lambda: env("IV_RANK_ENABLED","true")=="true")
    squeeze: bool = field(default_factory=lambda: env("SQUEEZE_ENABLED","true")=="true")
    flow_pulse_min_premium: float = field(default_factory=lambda: float(env("FLOW_PULSE_MIN_PREMIUM","1000000")))
    flow_pulse_min_score: float = field(default_factory=lambda: float(env("FLOW_PULSE_MIN_SCORE","90")))
    flow_pulse_min_ratio: float = field(default_factory=lambda: float(env("FLOW_PULSE_MIN_RATIO","2.0")))
    flow_pulse_max_dte: float = field(default_factory=lambda: float(env("FLOW_PULSE_MAX_DTE","45")))
    flow_pulse_push_enabled: bool = field(default_factory=lambda: env("FLOW_PULSE_PUSH_ENABLED","false")=="true")
    flow_pulse_track_enabled: bool = field(default_factory=lambda: env("FLOW_PULSE_TRACK_ENABLED","true")=="true")
    # Trend-Day Watcher shadow book (2026-12-05): default OFF — it arms
    # only when its registration freezes and the build is verified.
    trend_day_watcher: bool = field(default_factory=lambda: env("TREND_DAY_WATCHER_ENABLED","false")=="true")
    # Quote persistence sampling (storage-audit cut 2, Josh 2026-12-11):
    # when true, kind='quote' events persist at most one row per
    # (source, symbol, source-second) — the last presented for that
    # second (compass/quote_sampling.py). The live stream and the
    # latest-quote state rows are untouched. Default OFF = today's
    # persist-every-sample behavior exactly. DO NOT enable before the
    # 2026-12-16 Stock Sweeps fill-quality verdict read has delivered:
    # that read consumes the stored episode quotes at full density.
    quote_sample_1hz: bool = field(default_factory=lambda: env("QUOTE_SAMPLE_1HZ_ENABLED","false")=="true")
    # Call–Put IV-Spread forward accrual shadow book (2026-12-06):
    # default OFF — it arms only when its registration is frozen and
    # the build is production-verified.
    iv_spread_shadow: bool = field(default_factory=lambda: env("IV_SPREAD_ENABLED","false")=="true")
    # Predictive Zones shadow book (2026-12-06): Josh's own method
    # (Zero-Lag Predictive Zones Section 7 triggers + his fill-based
    # management as Arm C) accrued forward on MES/MNQ/MGC. Default
    # OFF — it arms only when its registration is frozen and the
    # build is production-verified. Tracking only, never sends.
    predictive_zones: bool = field(default_factory=lambda: env("PREDICTIVE_ZONES_ENABLED","false")=="true")
    # Session Breakout shadow book (2026-12-07): two frozen forward
    # families (A evening-range break, B prior-day-range break) on
    # MES/MNQ/MGC/MCL overnight sessions, control exit headline +
    # Arm C comparison. Default OFF — it arms only when its
    # registration is frozen and the build is production-verified.
    # Tracking only, never sends.
    session_breakout: bool = field(default_factory=lambda: env("SESSION_BREAKOUT_ENABLED","false")=="true")
    # Daily Spread paper book (2026-12-13): one SPY 3-wide 0DTE
    # vertical per day, direction from the TraderMatrix GEX snapshot
    # vs the gamma flip frozen at ~09:35 CT selection, 5-min-close
    # trigger, exits on liquidation value. Default OFF — it arms
    # only after the build is production-verified. TRACKING only;
    # posts go to the Spy-plays webhook, whose URL lives ONLY in
    # the engine env var below (never in code or state).
    daily_spread: bool = field(default_factory=lambda: env("DAILY_SPREAD_ENABLED","false")=="true")
    # Scanner x TraderMatrix A/B shadow (registration 2026-12-14):
    # covered-name setups are TM-stamped and duplicated into the B1
    # (filter) / B2 (TM construction) shadow arms. Measurement only —
    # no change to what fires, the funnel, or any output. Default OFF;
    # armed on the engine only at deploy.
    scanner_tm_ab: bool = field(default_factory=lambda: env("SCANNER_TM_AB_ENABLED","false")=="true")
    daily_spread_webhook: str = field(default_factory=lambda: env("DAILY_SPREAD_WEBHOOK_URL",""))
    # Daily Spread Discord posts (Discord cleanup, Josh, 2026-12-29):
    # the book is a shadow/paper book and reports in the EOD digest
    # only. Its Spy-plays posts are OFF unless explicitly enabled;
    # the book's selection, booking and scoring are untouched.
    daily_spread_push_enabled: bool = field(default_factory=lambda: env("DAILY_SPREAD_PUSH_ENABLED","false")=="true")
    alpaca_option_stream: bool = field(default_factory=lambda: env("ALPACA_OPTION_STREAM_ENABLED","false")=="true")
    flow_pulse_webhook: str = field(default_factory=lambda: env("DISCORD_FLOW_PULSE_WEBHOOK_URL",""))
    ict_push_enabled: bool = field(default_factory=lambda: env("ICT_PUSH_ENABLED","false")=="true")
    ict_push_webhook: str = field(default_factory=lambda: env("DISCORD_ICT_WEBHOOK_URL",""))
    # Bundle 3 (2026-10-30): route all five push channels through the
    # unified push_outbox_v1 table + single drainer. Default OFF; the
    # legacy per-channel tables/loops are the production path until a
    # supervised flip (see compass/push_outbox.py).
    push_outbox_unified: bool = field(default_factory=lambda: env("PUSH_OUTBOX_UNIFIED","false")=="true")
    # CrossTrade webhook bridge for live futures automation (2026-10-13)
    # Disabled by default; enable with CROSSTRADE_ENABLED=true
    crosstrade_enabled: bool = field(default_factory=lambda: env("CROSSTRADE_ENABLED","false")=="true")
    crosstrade_webhook_url: str = field(default_factory=lambda: env("CROSSTRADE_WEBHOOK_URL",""))
    crosstrade_key: str = field(default_factory=lambda: env("CROSSTRADE_KEY",""))
    crosstrade_account: str = field(default_factory=lambda: env("CROSSTRADE_ACCOUNT",""))
    traderspost_enabled: bool = field(default_factory=lambda: env("TRADERSPOST_ENABLED","false")=="true")
    # Master TradersPost SEND gate (2026-11-19, Josh: nothing goes
    # live ever again — every book is tracking / measurement only).
    # Default OFF, including when the env var is absent entirely:
    # compass/traderspost.py's send functions return before any
    # network call unless TRADERSPOST_SENDS_ENABLED=true is set
    # explicitly. The gate sits ABOVE traderspost_enabled and the
    # per-strategy SURVIVOR_LIVE_STRATEGIES gate (both unchanged
    # underneath it): detection, booking, queueing and exits are
    # unaffected — only the transmission is gated.
    traderspost_sends_enabled: bool = field(default_factory=lambda: env("TRADERSPOST_SENDS_ENABLED","false")=="true")
    traderspost_webhook_url: str = field(default_factory=lambda: env("TRADERSPOST_WEBHOOK_URL",""))
    traderspost_webhook_url_2: str = field(default_factory=lambda: env("TRADERSPOST_WEBHOOK_URL_2",""))
    # Per-strategy live-send gate for the Claude survivors (2026-11-09,
    # Josh's decision to pull S2 while S1/S3/S4 run to the 50-fill
    # review): comma-separated strategy ids allowed to queue
    # TradersPost entries while the survivors book is live. Default is
    # all four — pre-gate behavior. A strategy outside the set still
    # books paper exactly as when the book-level live flag is off;
    # only its live entry send is skipped. EXITS are not gated by this
    # set: engine.exits() keys live closes off the position's own
    # traderspost_sent flag, so a position live-sent before its
    # strategy was pulled still exits normally.
    survivor_live_strategies: frozenset = field(default_factory=lambda: frozenset(
        s.strip() for s in env("SURVIVOR_LIVE_STRATEGIES", "S1,S2,S3,S4").split(",") if s.strip()))
    tape_confirmed: bool = field(default_factory=lambda: env("TAPE_CONFIRMED_ENABLED","true")=="true")
    gap_push_enabled: bool = field(default_factory=lambda: env("GAP_PUSH_ENABLED","true")=="true")
    day_board_push_enabled: bool = field(default_factory=lambda: env("DAY_BOARD_PUSH_ENABLED","true")=="true")
    futures_scanner_push_enabled: bool = field(default_factory=lambda: env("FUTURES_SCANNER_PUSH_ENABLED","false")=="true")
    # ICT futures detectors. Defaults mirror PRODUCTION (verified
    # 2026-10-19 against /api/simple drill stats: every detector listed
    # default-true below has live paper trades this epoch; the env var
    # remains as an override — set it to "false" to disable. Continuation
    # and trend_rider stay default-OFF deliberately (Josh, 2026-10-14 /
    # 2026-10-08). Before this cleanup every default read "false" while
    # production ran them all via env vars — a lost env var would have
    # silently disabled live detectors on redeploy.
    # PRUNE (Josh, 2026-10-24, futures plan phase 1): bos_fvg, bos_gz_vwap,
    # aoi_zones and smt_divergence now default OFF. Three datasets agree
    # (production-config backtest, the full strategy x ticker matrix, and
    # an independent 8-week replay): the structure-chasing detectors bleed
    # while the level-fades earn. Env vars remain as overrides, and the
    # ict_paper allowlists block their old combos as defense in depth.
    ict_session_liquidity: bool = field(default_factory=lambda: env("ICT_SESSION_LIQUIDITY_ENABLED","true")=="true")
    ict_htf_levels: bool = field(default_factory=lambda: env("ICT_HTF_LEVELS_ENABLED","true")=="true")
    ict_turtle_soup: bool = field(default_factory=lambda: env("ICT_TURTLE_SOUP_ENABLED","true")=="true")
    ict_smt_divergence: bool = field(default_factory=lambda: env("ICT_SMT_DIVERGENCE_ENABLED","false")=="true")
    ict_aoi_zones: bool = field(default_factory=lambda: env("ICT_AOI_ZONES_ENABLED","false")=="true")
    ict_aoi_fade: bool = field(default_factory=lambda: env("ICT_AOI_FADE_ENABLED","true")=="true")
    ict_trend_rider: bool = field(default_factory=lambda: env("ICT_TREND_RIDER_ENABLED","false")=="true")
    # VIX regime filter: adjust strategy selection based on VIX level
    vix_regime_enabled: bool = field(default_factory=lambda: env("VIX_REGIME_ENABLED","true")=="true")
    vix_low_threshold: float = field(default_factory=lambda: float(env("VIX_LOW_THRESHOLD","15.0")))
    vix_high_threshold: float = field(default_factory=lambda: float(env("VIX_HIGH_THRESHOLD","25.0")))
    # Stock scalp book CLOSED 2026-11-22 (Josh): final tracked record
    # 592 trades, 208 wins (35%), -$39,271.29 (MU alone 135 trades /
    # -$19,539) — the trigger fired plenty (132 gap signals in 60 days);
    # the average trade lost. Default OFF, including when the env var
    # is absent entirely (it is unset in Railway): the engine's scalp
    # segment no longer runs, so no new gap/spike fade trades are
    # generated or tracked. Historical trade:mu- records are untouched
    # and still read by the /api/simple drill. Re-enable only by
    # explicitly setting MU_SCALP_ENABLED=true.
    mu_scalp: bool = field(default_factory=lambda: env("MU_SCALP_ENABLED","false")=="true")
    ict_tier_a_b: bool = field(default_factory=lambda: env("ICT_TIER_A_B_ENABLED","false")=="true")
    ict_golden_zone: bool = field(default_factory=lambda: env("ICT_GOLDEN_ZONE_ENABLED","true")=="true")
    ict_gz_ema_fast: int = field(default_factory=lambda: int(env("ICT_GZ_EMA_FAST","9")))
    ict_gz_ema_slow: int = field(default_factory=lambda: int(env("ICT_GZ_EMA_SLOW","21")))
    ict_gz_ema_cross_lookback: int = field(default_factory=lambda: int(env("ICT_GZ_EMA_CROSS_LOOKBACK","5")))
    ict_gz_ema_cross: bool = field(default_factory=lambda: env("ICT_GZ_EMA_CROSS_ENABLED","false")=="true")
    ict_bos_fvg: bool = field(default_factory=lambda: env("ICT_BOS_FVG_ENABLED","false")=="true")
    ict_bos_gz_vwap: bool = field(default_factory=lambda: env("ICT_BOS_GZ_VWAP_ENABLED","false")=="true")
    ict_rumers_box: bool = field(default_factory=lambda: env("ICT_RUMERS_BOX_ENABLED","true")=="true")
    ict_trend_bias: bool = field(default_factory=lambda: env("ICT_TREND_BIAS_ENABLED","false")=="true")
    ict_trend_bias_sma_len: int = field(default_factory=lambda: int(env("ICT_TREND_BIAS_SMA_LEN","50")))
    ict_futures_paper: bool = field(default_factory=lambda: env("ICT_FUTURES_PAPER_ENABLED","true")=="true")
    # Claude gauntlet survivors (2026-10-28, Josh's swap decision):
    # compass/survivors.py detectors S1-S4. Default ON in code — the
    # deploy is the enablement act; live sends additionally require the
    # survivors:state tripwire to be un-tripped (see survivors.py).
    survivor_enabled: bool = field(default_factory=lambda: env("SURVIVOR_DETECTORS_ENABLED","true")=="true")
    # ICE shadow scorecard (2026-10-29): forward-scored evidence for
    # ICE base + Max6+RSI. The frozen study's VIABLE verdicts were
    # WITHDRAWN 2026-10-29 (reconciliation: pooled-R was a
    # normalisation artifact); this is the forward check on the
    # residual long-side gross-drift observation. SHADOW ONLY —
    # scored rows, never trades, alerts, or premium
    # (compass/ice_shadow.py). Default ON.
    ice_shadow_enabled: bool = field(default_factory=lambda: env("ICE_SHADOW_ENABLED","true")=="true")
    ict_paper_min_stop_atr: float = field(default_factory=lambda: float(env("ICT_PAPER_MIN_STOP_ATR","0.5")))
    ict_paper_cooldown_min: float = field(default_factory=lambda: float(env("ICT_PAPER_COOLDOWN_MIN","15")))
    ict_brake_shadow: bool = field(default_factory=lambda: env("ICT_BRAKE_SHADOW_ENABLED", "true") == "true")
    # Freshness guard (Josh 2026-10-26, go-live): at the TradersPost
    # send-queue decision in ict_paper.submit(), skip the LIVE send
    # when the fresh quote is already beyond the trade's approved
    # stop/target, or has moved adversely from the booked entry by
    # >10% of target distance (see compass/freshness_guard.py). The
    # paper trade books regardless. Default ON — production needs no
    # var set; FRESHNESS_GUARD_ENABLED=false is the no-deploy rollback.
    freshness_guard: bool = field(default_factory=lambda: env("FRESHNESS_GUARD_ENABLED", "true") == "true")
    # Shadow iceberg detector (2026-10-25): reconstructs institutional
    # options accumulation from the OPRA print stream. SHADOW ONLY —
    # logs alerts + scored outcomes, never trades, never alerts Discord
    # in v1. Defaults: an institutional parent worked in slices over
    # half an hour is hundreds of contracts, tens of prints, five
    # figures of premium, predominantly at the ask, spread across
    # several 5-minute sub-windows; see compass/iceberg.py.
    iceberg_detector: bool = field(default_factory=lambda: env("ICEBERG_DETECTOR_ENABLED","true")=="true")
    iceberg_min_contracts_30m: int = field(default_factory=lambda: int(env("ICEBERG_MIN_CONTRACTS_30M","500")))
    iceberg_min_premium_30m: float = field(default_factory=lambda: float(env("ICEBERG_MIN_PREMIUM_30M","25000")))
    iceberg_min_prints_30m: int = field(default_factory=lambda: int(env("ICEBERG_MIN_PRINTS_30M","25")))
    iceberg_min_ask_share: float = field(default_factory=lambda: float(env("ICEBERG_MIN_ASK_SHARE","0.65")))
    iceberg_min_active_subwindows: int = field(default_factory=lambda: int(env("ICEBERG_MIN_ACTIVE_SUBWINDOWS","3")))
    iceberg_vol_oi_ratio: float = field(default_factory=lambda: float(env("ICEBERG_VOL_OI_RATIO","0.5")))
    iceberg_no_concession_tol: float = field(default_factory=lambda: float(env("ICEBERG_NO_CONCESSION_TOL","0.05")))
    iceberg_cooldown_min: float = field(default_factory=lambda: float(env("ICEBERG_COOLDOWN_MIN","30")))
    iceberg_max_tracked: int = field(default_factory=lambda: int(env("ICEBERG_MAX_TRACKED_CONTRACTS","5000")))
    ict_symbols: tuple = field(default_factory=lambda: tuple(s.strip() for s in env("ICT_SYMBOLS","MNQ.c.0,MES.c.0,MGC.v.0,MCL.v.0,MYM.c.0,M2K.c.0,M6A.c.0,M6E.c.0").split(",") if s.strip()))
    ict_htf_tradingview: bool = field(default_factory=lambda: env("ICT_HTF_TRADINGVIEW","false")=="true")
    ict_tv_cache_dir: str = field(default_factory=lambda: env("ICT_TV_CACHE_DIR",""))
    ict_smt_pairs: tuple = field(default_factory=lambda: tuple(p.strip() for p in env("ICT_SMT_PAIRS","MNQ.c.0:MES.c.0").split(",") if p.strip()))
    gap_continuation: bool = field(default_factory=lambda: env("GAP_CONTINUATION_ENABLED","true")=="true")
    gap_min_gap: float = field(default_factory=lambda: float(env("GAP_MIN_GAP","0.015")))
    gap_large_caps: str = field(default_factory=lambda: env("GAP_LARGE_CAP_SYMBOLS",""))
    breakouts: bool = field(default_factory=lambda: env("BREAKOUTS_ENABLED","true")=="true")
    trap_paper: bool = field(default_factory=lambda: env("TRAP_PAPER_ENABLED","false")=="true")
    # Dashboard display cutoff: stats and the P/L calendar ignore records
    # created before this day (options-only regime began 2026-09-30).
    # Display-only; nothing is deleted.
    dashboard_cutoff: str = field(default_factory=lambda: env("DASHBOARD_CUTOFF_DAY","2026-09-30"))
    # REVIVED 2026-10-01: Day board rebuilt on alternative feeds —
    # sector performance from sector ETF daily bars (SECTOR_ETF_SYMBOLS,
    # quotes/bars only), a static 2026 economic calendar, and an FMP
    # earnings feed (stubbed until FMP_API_KEY is set). The dead vendor
    # research keys are no longer used. See day_board_feeds.py.
    day_trading_board: bool = field(default_factory=lambda: env("DAY_TRADING_BOARD_ENABLED","true")=="true")
    option_ideas: bool = field(default_factory=lambda: env("OPTION_IDEAS_ENABLED","true")=="true")
    ideas_alerts: bool = field(default_factory=lambda: env("OPTION_IDEAS_ALERTS","true")=="true")
    ideas_min_dte: int = field(default_factory=lambda: int(env("OPTION_IDEAS_MIN_DTE","1")))
    ideas_max_dte: int = field(default_factory=lambda: int(env("OPTION_IDEAS_MAX_DTE","21")))
    ideas_target_dte: int = field(default_factory=lambda: int(env("OPTION_IDEAS_TARGET_DTE","7")))
    # RETIRED 2026-11-01 (Josh): the swing-ideas surface's generator is
    # the closed three-rule family (closure 2026-10-29); the surface
    # tracked 410 ideas with zero ever opening. Flag layer only, SPY-plan
    # precedent: code and history preserved, generation off by default.
    # Coupled effect (disclosed, accepted): discover() also stops the
    # swing_candidate study feed. Re-enable only with a new generator.
    swing_ideas: bool = field(default_factory=lambda: env("SWING_IDEAS_ENABLED","false")=="true")
    # C2 forward premium scorer (2026-11-02, Josh): paper/measurement
    # only — shadow-fires the gauntlet's C2 weekly momentum and scores
    # premium from the EOD chain archive. Independent of the retired
    # swing-ideas flag above; see compass/swings_c2.py.
    swings_c2: bool = field(default_factory=lambda: env("SWINGS_C2_ENABLED","true")=="true")
    # C2 new-episode creation gate (closure 2026-12-06, Josh: the
    # swings books are dropped as DOESN'T WORK). Default ON preserves
    # the frozen behavior; setting SWINGS_C2_ENTRIES_ENABLED=false
    # stops new basket episodes at rebalances while stop checks,
    # membership exits and premium pricing for existing episodes keep
    # running on their frozen rules until the last one resolves.
    swings_c2_entries: bool = field(default_factory=lambda: env("SWINGS_C2_ENTRIES_ENABLED","true")=="true")
    # Connors RSI(2) SSC forward premium scorer (2026-11-03, Josh):
    # paper/measurement only — scores the frozen SSC translation from
    # the EOD chain archive in its own short-dated premium cell; see
    # compass/connors_ssc.py.
    connors_ssc: bool = field(default_factory=lambda: env("CONNORS_SSC_ENABLED","true")=="true")
    # Connors SSC new-episode creation gate (closure 2026-12-06,
    # Josh: the swings books are dropped as DOESN'T WORK). Default ON
    # preserves the frozen behavior; setting
    # CONNORS_SSC_ENTRIES_ENABLED=false suppresses new episode
    # creation at accepted signals (counted as suppressed in the
    # session census) while underlying exits and premium pricing for
    # existing episodes keep running on their frozen rules.
    connors_ssc_entries: bool = field(default_factory=lambda: env("CONNORS_SSC_ENTRIES_ENABLED","true")=="true")
    # Stock Sweeps forward shadow (2026-11-16, Josh): paper/measurement
    # only — shadow-fires the frozen 23-symbol Stock_Sweeps book on
    # live 15-minute bars as an engine pre-ICT unit, underlying-scored
    # with a nearest-expiry premium measurement; see
    # compass/stock_sweeps.py.
    stock_sweeps: bool = field(default_factory=lambda: env("STOCK_SWEEPS_ENABLED","true")=="true")
    # Stock Sweeps display-only shadow alerts to the #compass Discord
    # channel (research route; 2026-11-16 registration, moved off the
    # 0DTE channel 2026-11-25): rendering only — scoring is
    # byte-identical with this flag on or off.
    stock_sweeps_alerts: bool = field(default_factory=lambda: env("STOCK_SWEEPS_ALERTS_ENABLED","true")=="true")
    # Futures Sweep (ORB HUD) forward shadow (2026-11-16, Josh):
    # paper/measurement only — shadow-fires the frozen 8-root HUD
    # book (as-written one-trade/day plus the amendment's unlimited
    # configuration) on live 5-minute bars as an engine pre-ICT
    # unit; see compass/futures_sweep.py.
    futures_sweep: bool = field(default_factory=lambda: env("FUTURES_SWEEP_ENABLED","true")=="true")
    # Futures Sweep display-only shadow alerts to the futures Discord
    # channel (2026-11-16 registration + amendment): rendering only —
    # scoring is byte-identical with this flag on or off, and only
    # the as-written book alerts.
    futures_sweep_alerts: bool = field(default_factory=lambda: env("FUTURES_SWEEP_ALERTS_ENABLED","true")=="true")
    # Futures Sweep SHADOW alert cards specifically (Discord cleanup,
    # Josh, 2026-12-29): the book is shadow-only since the live trial
    # ended 2026-12-29 and reports in the EOD digest. Shadow entry /
    # exit cards are OFF unless explicitly enabled. This flag gates
    # ONLY the shadow cards: the kill-switch trip card and the live
    # entry/exit cards keep their own paths (queue_alert /
    # _queue_alert_row) and are NOT affected by it.
    futures_sweep_shadow_alerts: bool = field(default_factory=lambda: env("FUTURES_SWEEP_SHADOW_ALERTS_ENABLED","false")=="true")
    # Futures Sweep LIVE sends (2026-12-16, Josh's explicit override
    # of the never-live verdict gate for this book only — see
    # files/futures-sweep-live-send-override-2026-12-16.md): the
    # UNLIMITED configuration's MES/MNQ/MYM episodes send to
    # TradersPost when — and only when — this flag is set. Default
    # OFF, including when the env var is absent. Independent of
    # TRADERSPOST_SENDS_ENABLED: this book carries its own gate, and
    # compass/futures_sweep.py's live-send section is the only caller
    # that consults it. OFF = zero sends and zero behavioural change
    # to the shadow book.
    futures_sweep_sends_enabled: bool = field(default_factory=lambda: env("FUTURES_SWEEP_SENDS_ENABLED","false")=="true")
    # Futures Sweep kill-switch reset (2026-12-28, Josh's decision
    # after the 2026-12-23 trip): FUTURES_SWEEP_KS_RESET_AT carries
    # an epoch-seconds marker; when it is newer than the marker
    # recorded in the guard state, the engine zeroes the guard
    # baseline (cum_pnl / hwm) and clears the latched stop on the
    # next live-send hook. One-shot per marker value — re-arming
    # again means setting a newer marker. Unset/unparseable = 0 =
    # never resets.
    futures_sweep_ks_reset_at: float = field(default_factory=lambda: _env_float("FUTURES_SWEEP_KS_RESET_AT", 0.0))
    # Predictive Zones C2 LIVE sends (2026-12-22, Josh's explicit
    # override of the never-live verdict gate for this arm only —
    # see files/predictive-zones-c2-live-send-override-2026-12-22.md):
    # arm C2's MES/MNQ/MGC positions send to TradersPost when — and
    # only when — this flag is set. Default OFF, including when the
    # env var is absent. Independent of TRADERSPOST_SENDS_ENABLED:
    # this arm carries its own gate, and the live-send section of
    # compass/predictive_zones.py is the only caller that consults
    # it. OFF = zero sends and zero behavioural change to the
    # shadow book.
    predictive_zones_c2_sends_enabled: bool = field(default_factory=lambda: env("PREDICTIVE_ZONES_C2_SENDS_ENABLED","false")=="true")
    # HH/LL Arm C (2026-12-29, Josh's Override 3 — see
    # files/hhll-arm-c-live-spec-2026-12-29.md): the fenced Arm C
    # book's engine unit (compass/hhll_arm_c_live.py). Default ON:
    # the machine itself is measurement — it only sends when the
    # sends flag below is also set.
    hhll_arm_c_enabled: bool = field(default_factory=lambda: env("HHLL_ARM_C_ENABLED","true")=="true")
    # HH/LL Arm C LIVE sends (Override 3): Arm C's limit entries,
    # cancels and exits send to TradersPost when — and only when —
    # this flag is set. Default OFF, including when the env var is
    # absent. Independent of TRADERSPOST_SENDS_ENABLED: this book
    # carries its own gate, and compass/hhll_arm_c_live.py is the
    # only caller that consults it. OFF = the machine still runs
    # and every would-be dispatch is recorded as a dry run; zero
    # sends. Josh WAIVED the guard/cap for this book — the
    # live_send_state row is reporting only, never a gate.
    hhll_arm_c_sends_enabled: bool = field(default_factory=lambda: env("HHLL_ARM_C_SENDS_ENABLED","false")=="true")
    # Arm C's dedicated TradersPost strategy webhook (Override 3):
    # Arm C posts ONLY to this URL — never the shared route — and
    # dispatch fails closed when it is unset. The value is a
    # secret: never logged, never recorded anywhere.
    traderspost_hhll_arm_c_webhook_url: str = field(default_factory=lambda: env("TRADERSPOST_HHLL_ARM_C_WEBHOOK_URL",""))
    # Futures Sweep OVERNIGHT forward shadow (2026-12-16, Josh;
    # files/futures-sweep-overnight-forward-shadow-registration-
    # 2026-12-16.md): the parent HUD transplanted to a 02:00-02:15
    # CT London-anchor range on MES/MNQ/MYM, TRACKING only — no
    # alerts, no sends, no interaction with the parent book. Runs
    # as an engine pre-ICT unit only when this flag is set (set on
    # the ENGINE only when arming the shadow); default OFF,
    # including when the env var is absent. See
    # compass/futures_sweep_overnight.py.
    futures_sweep_overnight_enabled: bool = field(default_factory=lambda: env("FUTURES_SWEEP_OVERNIGHT_ENABLED","false")=="true")
    # Structural 0DTE forward shadow (2026-12-17, Josh; registration
    # files/structural-0dte-shadow-registration-2026-12-17.md):
    # forced-flow 0DTE setups on QQQ/NDXP + six single names,
    # TRACKING only — signal stamps only, no alerts, no sends; fills
    # and exits are tape-scored in arrears by the book's scorer.
    # Runs as an engine pre-ICT unit only when this flag is set (set
    # on the ENGINE only when arming the shadow); default OFF,
    # including when the env var is absent. See
    # compass/structural_0dte.py.
    structural_0dte_enabled: bool = field(default_factory=lambda: env("STRUCTURAL_0DTE_ENABLED","false")=="true")
    # Flip/Magnet multi-name paper book (2026-12-18, Josh): the Daily
    # Spread recipe (flip direction, magnet-anchored 3-strike vertical)
    # ported to QQQ/NDX(proxy)/NVDA/AMZN/AMD/TSLA/MSFT, TRACKING only —
    # selection + trigger stamps only, no posts, no sends; fills and
    # exits are tape-scored in arrears by the book's scorer. Runs as an
    # engine pre-ICT unit only when this flag is set (set on the ENGINE
    # only when arming the book); default OFF, including when the env
    # var is absent. See compass/flip_magnet.py.
    flip_magnet_enabled: bool = field(default_factory=lambda: env("FLIP_MAGNET_ENABLED","false")=="true")
    # MYM Turn-of-Month forward shadow (2026-11-18, Josh): paper /
    # measurement only — shadow-fires the frozen MYM TOM cell (the
    # 2026-11-10 Session Rules gauntlet's one passing cell) on live
    # 1-minute bars as an engine pre-ICT unit; see compass/mym_tom.py.
    mym_tom: bool = field(default_factory=lambda: env("MYM_TOM_ENABLED","true")=="true")
    # MYM TOM display-only shadow alerts to the futures Discord
    # channel (2026-11-18 registration): rendering only — scoring is
    # byte-identical with this flag on or off.
    mym_tom_alerts: bool = field(default_factory=lambda: env("MYM_TOM_ALERTS_ENABLED","true")=="true")
    # Overnight Morning-Change (OMC) forward scorer (2026-11-03, Josh):
    # paper/measurement only — scores the frozen overnight/morning
    # registration from the chain_eod + chain_open archives in its own
    # premium cell; see compass/overnight_omc.py.
    overnight_omc: bool = field(default_factory=lambda: env("OVERNIGHT_OMC_ENABLED","true")=="true")
    # Structure Hunter SPY options forward premium scorer (2026-11-04,
    # Josh): paper/measurement only — scores the frozen S3R3 options
    # expression from live SPY 1-minute bars and live OPRA quotes in
    # its own premium cell; see compass/sh_spy_options.py.
    sh_spy_options: bool = field(default_factory=lambda: env("SH_SPY_OPTIONS_ENABLED","true")=="true")
    # SH-SPY display-only shadow alerts to the #compass Discord
    # channel (research route; registration §6 amendment, Josh
    # 2026-11-04; moved off the 0DTE channel 2026-11-25): rendering
    # only —
    # scoring is byte-identical with this flag on or off.
    sh_spy_alerts: bool = field(default_factory=lambda: env("SH_SPY_ALERTS_ENABLED","true")=="true")
    # Connors SSC display-only shadow alerts to the #compass Discord
    # channel (research route; 2026-11-13 addendum to the translation
    # registration, Josh; moved off the 0DTE channel 2026-11-25):
    # rendering only — scoring is byte-identical with this
    # flag on or off; see compass/connors_ssc.py.
    connors_alerts: bool = field(default_factory=lambda: env("CONNORS_ALERTS_ENABLED","true")=="true")
    # C2 swings display-only shadow alerts to the #compass Discord
    # channel (research route; 2026-11-13 addendum to the swings
    # registration, Josh; moved off the 0DTE channel 2026-11-25):
    # one basket message per rebalance plus per-episode closes;
    # rendering only — scoring is byte-identical with this flag on
    # or off; see compass/swings_c2.py.
    swings_c2_alerts: bool = field(default_factory=lambda: env("SWINGS_C2_ALERTS_ENABLED","true")=="true")
    # MES VWAP-continuation forward shadow scorer (2026-11-07, Josh):
    # paper/measurement only — forward-scores the momentum/trend
    # sweep's one full pass (vwapc_z1.5_h60_long) from the first full
    # session after deploy; see compass/vwap_cont_mes.py.
    vwap_cont_mes: bool = field(default_factory=lambda: env("VWAP_CONT_MES_ENABLED","true")=="true")
    # MNQ post-news fade (t60) forward shadow scorer (2026-11-07,
    # Josh): paper/measurement only — forward-scores the post-news
    # study's PROVISIONAL pass from the first ET date after deploy;
    # see compass/postnews_fade.py.
    postnews_fade: bool = field(default_factory=lambda: env("POSTNEWS_FADE_ENABLED","true")=="true")
    # Post-shock next-session fade forward shadow scorer
    # (2026-11-07, Josh): paper/measurement only — forward-scores the
    # variance screen's pass (pooled p97.5 + MNQ p95) from the first
    # full session after deploy; see compass/shock_fade.py.
    shock_fade: bool = field(default_factory=lambda: env("SHOCK_FADE_ENABLED","true")=="true")
    swing_alerts: bool = field(default_factory=lambda: env("SWING_IDEAS_ALERTS","true")=="true")
    swing_min_dte: int = field(default_factory=lambda: int(env("SWING_MIN_DTE","14")))
    swing_max_dte: int = field(default_factory=lambda: int(env("SWING_MAX_DTE","60")))
    swing_target_dte: int = field(default_factory=lambda: int(env("SWING_TARGET_DTE","30")))
    swing_hold_sessions: int = field(default_factory=lambda: int(env("SWING_MAX_HOLD_SESSIONS","10")))
    stream_limit: int = field(default_factory=lambda: min(900,max(10,int(env("OPTION_STREAM_CONTRACTS","500")))))
    # Massive's OWN subscription cap, independent of the shared selection
    # size above: both streams subscribe the shared set, so the
    # OPTION_STREAM_CONTRACTS raise aimed at Alpaca (500 -> 900 on
    # 2026-10-20) oversubscribed Massive past its vendor limit and it
    # errored instead of streaming; it had already died once at the 500
    # cap when intraday pinned demand peaked the set. Default 500 = the
    # level Massive last verifiably delivered at (2026-10-20 morning
    # parity run); lower MASSIVE_OPTION_STREAM_CONTRACTS if the vendor
    # limit trips again. Massive takes its subset in selection priority
    # order (see option_stream.massive_wanted).
    massive_stream_limit: int = field(default_factory=lambda: min(900,max(10,int(env("MASSIVE_OPTION_STREAM_CONTRACTS","500")))))
    history_budget: float = field(default_factory=lambda: float(env("FUTURES_HISTORY_BUDGET_USD","0.10")))
    watchlist: tuple = field(default_factory=lambda: symbols(env("WATCH_SYMBOLS")))
    discovery: bool = field(default_factory=lambda: env("DISCOVERY_RESEARCH_ENABLED","false")=="true")
    discovery_seeds: tuple = field(default_factory=lambda: symbols(env("DISCOVERY_SEED_SYMBOLS","PONY,FLY,ENPH,AAOI,DAL,S,TTWO,RIG,CARR,PGEN,SDGR,EWTX,ASX")))
    discovery_limit: int = field(default_factory=lambda: int(env("DISCOVERY_DYNAMIC_LIMIT","50")))
    scanner: bool = field(default_factory=lambda: env("SCANNER_ENABLED","true")=="true")
    scanner_paper: bool = field(default_factory=lambda: env("SCANNER_PAPER_TRADES","true")=="true")
    research: bool = field(default_factory=lambda: env("RESEARCH_FEEDS_ENABLED","true")=="true")
    option_focus: int = field(default_factory=lambda: int(env("OPTION_FOCUS_SYMBOLS","16")))
    chain_dte: int = field(default_factory=lambda: int(env("OPTION_CHAIN_MAX_DTE","90")))
    # 0DTE option entry gates (relaxed 2026-09-30: the 5s quote / 8% spread /
    # 30-min-cutoff trio was rejecting most same-day contracts; late session
    # tightened further the same day: 5-min entry cutoff + 5-min flatten so
    # late-day legs like the 2026-09-30 SPY drop are tradable).
    option_quote_max_age: int = field(default_factory=lambda: int(env("OPTION_QUOTE_MAX_AGE","60")))
    option_max_spread_pct: float = field(default_factory=lambda: float(env("OPTION_MAX_SPREAD_PCT","0.12")))
    option_entry_cutoff_min: int = field(default_factory=lambda: int(env("OPTION_ENTRY_CUTOFF_MIN","5")))
    # Late-session flatten for intraday option positions (default 5 min before the
    # close). The entry cutoff must be >= this: entries allowed after the flatten
    # would be flattened on the next tick.
    option_flatten_min: int = field(default_factory=lambda: int(env("OPTION_FLATTEN_MIN","5")))
    # 0DTE contract pool: the scanner day-trades short-dated contracts for 0DTE-style
    # moves. 0 = same-day expiry only; 7 (default) includes the nearest weekly so
    # names without daily expirations (e.g. MU) are covered too. Positions still
    # flatten 5 minutes before the close (OPTION_FLATTEN_MIN) regardless of expiry.
    option_0dte_max_dte: int = field(default_factory=lambda: int(env("OPTION_0DTE_MAX_DTE","7")))
    obsidian_url: str = field(default_factory=lambda: env("OBSIDIAN_FEED_URL"), repr=False)
    # Morning/ORB retired 2026-10 (see ops/ORB_RETIREMENT.md); default off, env override still honored.
    morning_enabled: bool = field(default_factory=lambda: env("MORNING_ORB_ENABLED","false")=="true")
    orb_setups: bool = field(default_factory=lambda: env("ORB_SETUPS_ENABLED","false")=="true")
    morning_url: str = field(default_factory=lambda: env("MORNING_SOURCE_URL"))
    morning_token: str = field(default_factory=lambda: env("MORNING_INTEGRATION_TOKEN"))
    native_morning_intake_token: str = field(default_factory=lambda: env("NATIVE_MORNING_INTAKE_TOKEN"), repr=False)
    smoothers_url: str = field(default_factory=lambda: env("SMOOTHERS_SOURCE_URL"))
    smoothers_token: str = field(default_factory=lambda: env("SMOOTHERS_INTEGRATION_TOKEN"))
    futures_observer_token: str = field(default_factory=lambda: env("FUTURES_OBSERVER_TOKEN"))
    # Audit #3 endpoint lockdown: bearer token for the state-mutating
    # cron/agent endpoints (see CRON_TOKEN_ENDPOINTS in app.py). Empty =
    # lockdown off, endpoints keep their historical public behavior.
    cron_token: str = field(default_factory=lambda: env("COMPASS_CRON_TOKEN"), repr=False)
    observer_streams: tuple = field(default_factory=lambda: tuple(s for s in env("FUTURES_OBSERVER_STREAMS").split(",") if s))
    secondary: bool = field(default_factory=lambda: env("SECONDARY_REVIEW_ENABLED", "true") == "true")
    secondary_alerts: bool = field(default_factory=lambda: env("SECONDARY_REVIEW_ALERTS", "true") == "true")
    secondary_native: bool = field(default_factory=lambda: env("SECONDARY_REVIEW_COMPASS_FUTURES", "true") == "true")

    @property
    def watch_symbols(self):
        extra = self.watchlist or (saved_watchlist() if not self.local and self.scanner else ())
        # 2026-10-15: REVERTED OPRA filter (d35d433). The filter restricted
        # scanning from 144 tickers to 16 OPRA tickers, which may have killed
        # 0DTE/Ideas signals on tickers outside the 16. The MRNA observation_gap
        # problem should be handled per-ticker, not by nuking scanner coverage.
        return tuple(s for s in symbols((*self.stocks, *extra)) if s not in EXCLUDED_STOCKS)

    def validate(self):
        import math
        if not math.isfinite(self.storage_budget_gb) or self.storage_budget_gb < 0:
            raise ValueError("Invalid storage budget")
        if self.obsidian_url:
            from .obsidian import validate_url
            validate_url(self.obsidian_url)
        if self.role not in {"all","web","collector","engine"}:
            raise ValueError("Invalid COMPASS_ROLE")
        if not self.local and self.db.startswith("sqlite"):
            raise ValueError("Production requires persistent PostgreSQL")
        if self.password and len(self.password)<16:
            raise ValueError("COMPASS_PASSWORD must be at least 16 characters")
        if any(s not in {root+suffix for root in ("MES","MNQ","ES","NQ") for suffix in (".c.0",".v.0")} for s in self.futures):
            raise ValueError("Futures specifications support ES/NQ/MES/MNQ only")
        # SIL/SI dropped 2026-10-15: Tradeify does not support SIL.
        if any(s not in {r+'.v.0' for r in ('MGC','GC','MCL','CL','YM','MYM')} for s in self.extra_futures):
            raise ValueError("Additional futures require supported volume-ranked symbols")
        if self.max_entries < 0:
            raise ValueError("SHADOW_MAX_ENTRIES must be zero (unlimited) or positive")
        if self.feed not in {"sip","iex"} or self.risk<=0:
            raise ValueError("Invalid feed or simulation risk")
        if not 0<=self.history_budget<=1: raise ValueError("History recovery budget must be between $0 and $1 cumulative")
        if not 1<=self.ideas_min_dte<=self.ideas_target_dte<=self.ideas_max_dte<=90:
            raise ValueError("Invalid options ideas expiration range")
        if self.option_ideas and self.chain_dte<self.ideas_max_dte:
            raise ValueError("Options chain horizon must cover the ideas expiration range")
        if not 7<=self.swing_min_dte<=self.swing_target_dte<=self.swing_max_dte<=90 or not 1<=self.swing_hold_sessions<=30:
            raise ValueError("Invalid swing expiration range or holding period")
        if self.swing_ideas and self.chain_dte<self.swing_max_dte:
            raise ValueError("Options chain horizon must cover the swing expiration range")
        if not 1<=self.option_focus<=30 or not 1<=self.chain_dte<=180:
            raise ValueError("Invalid options focus or expiration horizon")
        if not 1<=self.option_quote_max_age<=600:
            raise ValueError("OPTION_QUOTE_MAX_AGE must be 1-600 seconds")
        if not 1<=self.scanner_trigger_quote_max_age<=600:
            raise ValueError("SCANNER_TRIGGER_QUOTE_MAX_AGE must be 1-600 seconds")
        if not 0.01<=self.option_max_spread_pct<=0.50:
            raise ValueError("OPTION_MAX_SPREAD_PCT must be 0.01-0.50")
        if not 0<=self.option_entry_cutoff_min<=120:
            raise ValueError("OPTION_ENTRY_CUTOFF_MIN must be 0-120 minutes")
        if not 0<=self.option_flatten_min<=120:
            raise ValueError("OPTION_FLATTEN_MIN must be 0-120 minutes")
        if self.option_entry_cutoff_min<self.option_flatten_min:
            raise ValueError("OPTION_ENTRY_CUTOFF_MIN must be >= OPTION_FLATTEN_MIN")
        if not 0<=self.option_0dte_max_dte<=30:
            raise ValueError("OPTION_0DTE_MAX_DTE must be 0-30 days")
        if self.iceberg_min_contracts_30m<1 or self.iceberg_min_premium_30m<=0 or self.iceberg_min_prints_30m<1:
            raise ValueError("ICEBERG volume/premium/print thresholds must be positive")
        if not 0<self.iceberg_min_ask_share<=1 or not 1<=self.iceberg_min_active_subwindows<=6:
            raise ValueError("ICEBERG ask share must be in (0,1] and active subwindows 1-6")
        if self.iceberg_vol_oi_ratio<=0 or not 0<=self.iceberg_no_concession_tol<1 or self.iceberg_cooldown_min<0 or self.iceberg_max_tracked<100:
            raise ValueError("Invalid ICEBERG detector bounds")
        if not 0<=self.discovery_limit<=100 or len(self.discovery_seeds)>100:
            raise ValueError("Discovery limits must be between zero and 100")
        if self.discovery and len(set(self.watch_symbols)|set(self.discovery_seeds))>500:
            raise ValueError("Discovery base coverage exceeds 500 symbols")
        if not self.watch_symbols or len(self.watch_symbols)>500:
            raise ValueError("Watchlist must contain 1–500 symbols")
        for token in (self.morning_token, self.native_morning_intake_token, self.smoothers_token, self.futures_observer_token, self.cron_token):
            if token and len(token) < 32: raise ValueError("Integration tokens require 32 or more characters")
        for url in (self.morning_url, self.smoothers_url):
            if url and not url.startswith("https://"): raise ValueError("Source connections require HTTPS")
        if not set(self.observer_streams)<= {"mnq","mgc"}: raise ValueError("Unknown configured observer stream")
