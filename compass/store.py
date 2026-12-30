import hashlib
import json
import time
import threading
import logging
from contextlib import contextmanager
from sqlalchemy import create_engine, MetaData, Table, Column, Integer, String, Float, JSON, Index, select, text, update, delete, cast, case, event, DDL, func
from sqlalchemy.engine import make_url
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sq_insert

meta=MetaData()
PENDING_PREFIXES=('pending_options:','pending_research_options:')
# Pending lifecycle end states (Scanner.retry_options performs every
# transition): a row in one of these is never selected from again and
# nothing transitions it onward. 'waiting' is the only live status.
TERMINAL_PENDING_STATUSES=('expired','observed','entered',
    'routed_to_book_path','paused')
events=Table("events",meta,
    Column("id",Integer,primary_key=True,autoincrement=True),
    Column("key",String(240),unique=True,nullable=False),
    Column("kind",String(40),nullable=False),
    Column("source",String(40),nullable=False),
    Column("symbol",String(100),nullable=False),
    Column("ts",Float,nullable=False),
    Column("received",Float,nullable=False),
    Column("payload",JSON,nullable=False))
Index("events_kind_symbol_time",events.c.kind,events.c.symbol,events.c.ts)
# The db.recent() read pattern (ORDER BY ts DESC, id DESC) needs the
# descending twin; production got it via /api/admin/db-maintenance raw SQL
# in Oct 2026. Declared here so fresh environments get it from create_all
# (checkfirst skips it where the maintenance endpoint already built it).
Index("events_kind_symbol_ts_desc",events.c.kind,events.c.symbol,events.c.ts.desc(),events.c.id.desc())
discord_jobs=Table('discord_jobs_v1',meta,
    Column('event_id',Integer,primary_key=True),Column('route',String(40),nullable=False),
    Column('status',String(20),nullable=False),Column('queued_at',Float,nullable=False),
    Column('confirmation',JSON,nullable=False))
Index('discord_jobs_route_status_id',discord_jobs.c.route,discord_jobs.c.status,discord_jobs.c.event_id)
state=Table("state",meta,Column("key",String(240),primary_key=True),
    Column("value",JSON,nullable=False),Column("updated",Float,nullable=False))
# fillfactor/autovacuum for the tick's hottest table: quote upserts rewrite
# state rows at stream rate; fillfactor 70 leaves room for HOT updates and
# aggressive autovacuum keeps dead tuples from bloating prefix scans. Fires
# only when create_all actually creates the table (fresh environments);
# existing production tables get the same settings via
# /api/admin/db-maintenance.
event.listen(state,"after_create",
    DDL("ALTER TABLE state SET (fillfactor=70,"
        " autovacuum_vacuum_scale_factor=0.01,"
        " autovacuum_vacuum_cost_limit=1000)").execute_if(dialect="postgresql"))
leases=Table("leases",meta,Column("key",String(100),primary_key=True),
    Column("owner",String(100),nullable=False),Column("until",Float,nullable=False))
gap_followups=Table('gap_followups_v1',meta,
    Column('id',String(64),primary_key=True),Column('status',String(24),nullable=False),
    Column('created',Float,nullable=False),Column('deadline',Float,nullable=False),
    Column('payload',JSON,nullable=False))
Index('gap_followups_active',gap_followups.c.status,gap_followups.c.deadline)
# Durable outbox for push-on-transition magnet notifications. The scanner's
# evidence function writes rows here; a drainer POSTs them to Discord.
magnet_push_outbox=Table('magnet_push_outbox_v1',meta,
    Column('id',String(64),primary_key=True),Column('status',String(24),nullable=False),
    Column('created',Float,nullable=False),Column('payload',JSON,nullable=False),
    Column('delivery',JSON,nullable=False))
Index('magnet_push_pending',magnet_push_outbox.c.status,magnet_push_outbox.c.created)
flow_pulse_outbox=Table('flow_pulse_outbox_v1',meta,
    Column('id',String(64),primary_key=True),Column('status',String(24),nullable=False),
    Column('created',Float,nullable=False),Column('payload',JSON,nullable=False),
    Column('delivery',JSON,nullable=False))
Index('flow_pulse_pending',flow_pulse_outbox.c.status,flow_pulse_outbox.c.created)
ict_push_outbox=Table('ict_push_outbox_v1',meta,
    Column('id',String(64),primary_key=True),Column('status',String(24),nullable=False),
    Column('created',Float,nullable=False),Column('payload',JSON,nullable=False),
    Column('delivery',JSON,nullable=False))
Index('ict_push_pending',ict_push_outbox.c.status,ict_push_outbox.c.created)
gap_push_outbox=Table('gap_push_outbox_v1',meta,
    Column('id',String(64),primary_key=True),Column('status',String(24),nullable=False),
    Column('created',Float,nullable=False),Column('payload',JSON,nullable=False),
    Column('delivery',JSON,nullable=False))
Index('gap_push_pending',gap_push_outbox.c.status,gap_push_outbox.c.created)
day_board_push_outbox=Table('day_board_push_outbox_v1',meta,
    Column('id',String(64),primary_key=True),Column('status',String(24),nullable=False),
    Column('created',Float,nullable=False),Column('payload',JSON,nullable=False),
    Column('delivery',JSON,nullable=False))
Index('day_board_push_pending',day_board_push_outbox.c.status,day_board_push_outbox.c.created)
daily_spread_push_outbox=Table('daily_spread_push_outbox_v1',meta,
    Column('id',String(64),primary_key=True),Column('status',String(24),nullable=False),
    Column('created',Float,nullable=False),Column('payload',JSON,nullable=False),
    Column('delivery',JSON,nullable=False))
Index('daily_spread_push_pending',daily_spread_push_outbox.c.status,daily_spread_push_outbox.c.created)
# Unified push outbox (code-health bundle 3, 2026-10-30): one table for
# all five push channels, behind Config.push_outbox_unified (default
# off). Producers write here instead of their per-channel table when the
# flag is on; compass/push_outbox.py drains by dispatching to each
# channel's own deliver_one. Row ids keep their per-channel identity()
# prefixes, so the shared primary key cannot collide across channels.
push_outbox=Table('push_outbox_v1',meta,
    Column('id',String(64),primary_key=True),Column('channel',String(40),nullable=False),
    Column('status',String(24),nullable=False),Column('created',Float,nullable=False),
    Column('payload',JSON,nullable=False),Column('delivery',JSON,nullable=False))
Index('push_outbox_pending',push_outbox.c.status,push_outbox.c.created)
Index('push_outbox_channel_pending',push_outbox.c.channel,push_outbox.c.status,push_outbox.c.created)
smoothers_daily=Table('smoothers_daily_comparison_v1',meta,
    Column('id',String(64),primary_key=True),Column('day',String(10),nullable=False),
    Column('family',String(32),nullable=False),Column('symbol',String(16),nullable=False),
    Column('side',String(10),nullable=False),Column('created',Float,nullable=False),
    Column('status',String(24),nullable=False),Column('next_due',Float),Column('payload',JSON,nullable=False))
Index('smoothers_daily_session',smoothers_daily.c.day,smoothers_daily.c.family)
Index('smoothers_daily_pending',smoothers_daily.c.status,smoothers_daily.c.next_due)
flow_records=Table("flow_records",meta,
    Column("day",String(10),primary_key=True),Column("vendor_id",String(200),primary_key=True),
    Column("source_ts",Float,nullable=False),Column("payload",JSON,nullable=False),
    Column("first_seen",Float,nullable=False),Column("last_seen",Float,nullable=False))
Index("flow_records_day_time",flow_records.c.day,flow_records.c.source_ts)

# Independent discovery cohorts never enter the frozen swing study.
discovery_trials=Table('discovery_trials_v1',meta,
    Column('id',String(64),primary_key=True),Column('symbol',String(100),nullable=False),
    Column('created',Float,nullable=False),Column('status',String(24),nullable=False),
    Column('payload',JSON,nullable=False))
Index('discovery_created',discovery_trials.c.created,discovery_trials.c.id)
Index('discovery_pending',discovery_trials.c.status,discovery_trials.c.symbol)
discovery_checks=Table('discovery_checks_v1',meta,
    Column('trial_id',String(64),primary_key=True),Column('horizon',String(24),primary_key=True),
    Column('target_at',Float,nullable=False),Column('status',String(24),nullable=False),
    Column('payload',JSON,nullable=False))
Index('discovery_due',discovery_checks.c.status,discovery_checks.c.target_at)

# Immutable receipt assessments; forward checkpoints have their own lifecycle.
tm_studies=Table('tm_flow_study_v1',meta,
    Column('id',String(64),primary_key=True),Column('day',String(10),nullable=False),
    Column('vendor_id',String(200),nullable=False),Column('version',String(50),nullable=False),
    Column('symbol',String(100),nullable=False),Column('first_seen',Float,nullable=False),
    Column('assessed_at',Float,nullable=False),Column('origin',String(30),nullable=False),
    Column('status',String(20),nullable=False),Column('score_status',String(30),nullable=False),
    Column('direction',String(10),nullable=False),Column('age_bucket',String(30),nullable=False),
    Column('dte_bucket',String(20),nullable=False),Column('tm_score',Float),Column('compass_score',Float),
    Column('payload',JSON,nullable=False))
Index('tm_study_source',tm_studies.c.day,tm_studies.c.vendor_id,tm_studies.c.version,unique=True)
Index('tm_study_receipt_id',tm_studies.c.first_seen,tm_studies.c.id)
Index('tm_study_active_symbols',tm_studies.c.status,tm_studies.c.symbol)
tm_checkpoints=Table('tm_flow_checkpoints_v1',meta,
    Column('study_id',String(64),primary_key=True),Column('horizon',String(20),primary_key=True),
    Column('target_at',Float),Column('due_at',Float),Column('status',String(20),nullable=False),
    Column('reason',String(100)),Column('price',Float),Column('source_ts',Float),Column('received_at',Float),
    Column('raw_return_pct',Float),Column('directional_return_pct',Float),Column('checked_at',Float))
Index('tm_checkpoints_due',tm_checkpoints.c.status,tm_checkpoints.c.due_at)

swing_trials=Table('swing_flow_trials_v1',meta,
    Column('id',String(64),primary_key=True),Column('version',String(50),nullable=False),
    Column('source_id',Integer,nullable=False),Column('symbol',String(100),nullable=False),
    Column('side',String(10),nullable=False),Column('rule',String(50),nullable=False),
    Column('first_seen',Float,nullable=False),Column('assessed_at',Float,nullable=False),
    Column('origin',String(30),nullable=False),Column('flow_group',String(30),nullable=False),
    Column('status',String(20),nullable=False),Column('payload',JSON,nullable=False))
Index('swing_trial_source',swing_trials.c.version,swing_trials.c.source_id,unique=True)
Index('swing_trial_receipt',swing_trials.c.first_seen,swing_trials.c.id)
Index('swing_trial_active',swing_trials.c.status,swing_trials.c.symbol)
swing_checkpoints=Table('swing_flow_checkpoints_v1',meta,
    Column('study_id',String(64),primary_key=True),Column('horizon',String(20),primary_key=True),
    Column('target_at',Float),Column('due_at',Float),Column('status',String(20),nullable=False),
    Column('reason',String(100)),Column('price',Float),Column('source_ts',Float),Column('received_at',Float),
    Column('raw_return_pct',Float),Column('directional_return_pct',Float),Column('checked_at',Float))
Index('swing_trial_checkpoints_due',swing_checkpoints.c.status,swing_checkpoints.c.due_at)

# C2 weekly-momentum forward scorer episodes (compass/swings_c2.py).
# Declared here, not in the owning module: Store init runs create_all
# before app.py lazily imports swings_c2, so a module-local declaration
# never registers in time and the table is missing in production
# (bit 2026-11-03: relation "swing_c2_episodes" does not exist).
swing_c2_episodes=Table('swing_c2_episodes',meta,
    Column('id',String(64),primary_key=True),Column('underlying',String(100),nullable=False),
    Column('status',String(24),nullable=False),Column('created',Float,nullable=False),
    Column('updated',Float,nullable=False),Column('payload',JSON,nullable=False))
Index('swing_c2_active',swing_c2_episodes.c.status,swing_c2_episodes.c.created)

# Connors RSI(2) SSC premium-translation scorer episodes
# (compass/connors_ssc.py). Declared here for the same reason as
# swing_c2_episodes above: boot-time create_all must see the table
# before app.py lazily imports the owning module.
connors_ssc_episodes=Table('connors_ssc_episodes',meta,
    Column('id',String(64),primary_key=True),Column('underlying',String(100),nullable=False),
    Column('status',String(24),nullable=False),Column('created',Float,nullable=False),
    Column('updated',Float,nullable=False),Column('payload',JSON,nullable=False))
Index('connors_ssc_active',connors_ssc_episodes.c.status,connors_ssc_episodes.c.created)

# Overnight Morning-Change (OMC) forward scorer episodes
# (compass/overnight_omc.py). Declared here for the same reason as
# connors_ssc_episodes above: boot-time create_all must see the table
# before app.py lazily imports the owning module.
overnight_omc_episodes=Table('overnight_omc_episodes',meta,
    Column('id',String(64),primary_key=True),Column('underlying',String(100),nullable=False),
    Column('status',String(24),nullable=False),Column('created',Float,nullable=False),
    Column('updated',Float,nullable=False),Column('payload',JSON,nullable=False))
Index('overnight_omc_active',overnight_omc_episodes.c.status,overnight_omc_episodes.c.created)

# Structure Hunter SPY options forward scorer episodes
# (compass/sh_spy_options.py). Declared here for the same reason as
# connors_ssc_episodes above: boot-time create_all must see the table
# before app.py lazily imports the owning module.
sh_spy_options_episodes=Table('sh_spy_options_episodes',meta,
    Column('id',String(64),primary_key=True),Column('underlying',String(100),nullable=False),
    Column('status',String(24),nullable=False),Column('created',Float,nullable=False),
    Column('updated',Float,nullable=False),Column('payload',JSON,nullable=False))
Index('sh_spy_options_active',sh_spy_options_episodes.c.status,sh_spy_options_episodes.c.created)

# MES VWAP-continuation forward shadow scorer episodes
# (compass/vwap_cont_mes.py; new-strategy program item 1 pass,
# forward-scored from 2026-11-07). Declared here for the same reason
# as connors_ssc_episodes above.
vwap_cont_mes_episodes=Table('vwap_cont_mes_episodes',meta,
    Column('id',String(64),primary_key=True),Column('underlying',String(100),nullable=False),
    Column('status',String(24),nullable=False),Column('created',Float,nullable=False),
    Column('updated',Float,nullable=False),Column('payload',JSON,nullable=False))
Index('vwap_cont_mes_active',vwap_cont_mes_episodes.c.status,vwap_cont_mes_episodes.c.created)

# MNQ post-news fade (t60) forward shadow scorer episodes
# (compass/postnews_fade.py; program item 4 PROVISIONAL pass,
# forward-scored from 2026-11-07). Declared here for the same reason
# as connors_ssc_episodes above.
postnews_fade_episodes=Table('postnews_fade_episodes',meta,
    Column('id',String(64),primary_key=True),Column('underlying',String(100),nullable=False),
    Column('status',String(24),nullable=False),Column('created',Float,nullable=False),
    Column('updated',Float,nullable=False),Column('payload',JSON,nullable=False))
Index('postnews_fade_active',postnews_fade_episodes.c.status,postnews_fade_episodes.c.created)

# Post-shock next-session fade forward shadow scorer episodes
# (compass/shock_fade.py; program item 8 pass, forward-scored from
# 2026-11-07). Declared here for the same reason as
# connors_ssc_episodes above.
shock_fade_episodes=Table('shock_fade_episodes',meta,
    Column('id',String(64),primary_key=True),Column('underlying',String(100),nullable=False),
    Column('status',String(24),nullable=False),Column('created',Float,nullable=False),
    Column('updated',Float,nullable=False),Column('payload',JSON,nullable=False))
Index('shock_fade_active',shock_fade_episodes.c.status,shock_fade_episodes.c.created)

# SH-SPY shadow-alert outbox (registration §6, display only): the
# scorer's own narrow queue to the #compass Discord channel
# (research route; the 0DTE channel until the 2026-11-25 routing
# fix), following
# the per-channel outbox precedent (ict_push_outbox_v1 above).
sh_spy_push_outbox=Table('sh_spy_push_outbox_v1',meta,
    Column('id',String(64),primary_key=True),Column('status',String(24),nullable=False),
    Column('created',Float,nullable=False),Column('payload',JSON,nullable=False),
    Column('delivery',JSON,nullable=False))
Index('sh_spy_push_pending',sh_spy_push_outbox.c.status,sh_spy_push_outbox.c.created)

# Connors SSC shadow-alert outbox (2026-11-13 addendum to the
# translation registration, display only): the scorer's own narrow
# queue to the #compass Discord channel (research route; the
# 0DTE channel until the 2026-11-25 routing fix), following the
# sh_spy_push precedent above. Declared here for the same
# create_all reason.
connors_push_outbox=Table('connors_push_outbox_v1',meta,
    Column('id',String(64),primary_key=True),Column('status',String(24),nullable=False),
    Column('created',Float,nullable=False),Column('payload',JSON,nullable=False),
    Column('delivery',JSON,nullable=False))
Index('connors_push_pending',connors_push_outbox.c.status,connors_push_outbox.c.created)

# C2 swings shadow-alert outbox (2026-11-13 addendum to the swings
# registration, display only): same precedent and reason as above.
swing_c2_push_outbox=Table('swing_c2_push_outbox_v1',meta,
    Column('id',String(64),primary_key=True),Column('status',String(24),nullable=False),
    Column('created',Float,nullable=False),Column('payload',JSON,nullable=False),
    Column('delivery',JSON,nullable=False))
Index('swing_c2_push_pending',swing_c2_push_outbox.c.status,swing_c2_push_outbox.c.created)

# Stock Sweeps forward shadow episodes (compass/stock_sweeps.py;
# 2026-11-16, Josh): the frozen 23-symbol book shadow-fired on live
# 15-minute bars, underlying-scored with a nearest-expiry premium
# measurement. Declared here for the same reason as
# connors_ssc_episodes above: boot-time create_all must see the table
# before the engine lazily imports the owning module.
stock_sweeps_episodes=Table('stock_sweeps_episodes',meta,
    Column('id',String(64),primary_key=True),Column('underlying',String(100),nullable=False),
    Column('status',String(24),nullable=False),Column('created',Float,nullable=False),
    Column('updated',Float,nullable=False),Column('payload',JSON,nullable=False))
Index('stock_sweeps_active',stock_sweeps_episodes.c.status,stock_sweeps_episodes.c.created)

# Stock Sweeps shadow-alert outbox (2026-11-16 registration, display
# only): the shadow's own narrow queue to the #compass Discord
# channel (research route; the 0DTE channel until the 2026-11-25
# routing fix),
# following the connors_push precedent above. Declared here for the
# same create_all reason.
stock_sweeps_push_outbox=Table('stock_sweeps_push_outbox_v1',meta,
    Column('id',String(64),primary_key=True),Column('status',String(24),nullable=False),
    Column('created',Float,nullable=False),Column('payload',JSON,nullable=False),
    Column('delivery',JSON,nullable=False))
Index('stock_sweeps_push_pending',stock_sweeps_push_outbox.c.status,stock_sweeps_push_outbox.c.created)

# Futures Sweep (ORB HUD) forward shadow episodes
# (compass/futures_sweep.py; 2026-11-16, Josh): the frozen 8-root
# micro book shadow-fired on live 5-minute bars under the HUD's
# semantics, in two configurations (payload 'config': the as-written
# one-trade-per-day book and the amendment's unlimited-re-entry
# configuration, one ledger). Declared here for the same reason as
# stock_sweeps_episodes above: boot-time create_all must see the
# table before the engine lazily imports the owning module.
futures_sweep_episodes=Table('futures_sweep_episodes',meta,
    Column('id',String(64),primary_key=True),Column('underlying',String(100),nullable=False),
    Column('status',String(24),nullable=False),Column('created',Float,nullable=False),
    Column('updated',Float,nullable=False),Column('payload',JSON,nullable=False))
Index('futures_sweep_active',futures_sweep_episodes.c.status,futures_sweep_episodes.c.created)

# Futures Sweep shadow-alert outbox (2026-11-16 registration,
# display only): the shadow's own narrow queue to the futures
# Discord channel (the as-written book's alerts only), following the
# stock_sweeps_push precedent above. Declared here for the same
# create_all reason.
futures_sweep_push_outbox=Table('futures_sweep_push_outbox_v1',meta,
    Column('id',String(64),primary_key=True),Column('status',String(24),nullable=False),
    Column('created',Float,nullable=False),Column('payload',JSON,nullable=False),
    Column('delivery',JSON,nullable=False))
Index('futures_sweep_push_pending',futures_sweep_push_outbox.c.status,futures_sweep_push_outbox.c.created)

# Predictive Zones C2 live-send kill-switch alert outbox
# (2026-12-22 override): the book's own narrow queue to the futures
# Discord channel for the one operational alert its live-send
# section can raise, following the futures_sweep_push precedent
# above. Declared here for the same create_all reason. The book's
# display-only TRACKING cards keep using the ICT push outbox; this
# table carries kill-switch alerts only.
predictive_zones_push_outbox=Table('predictive_zones_push_outbox_v1',meta,
    Column('id',String(64),primary_key=True),Column('status',String(24),nullable=False),
    Column('created',Float,nullable=False),Column('payload',JSON,nullable=False),
    Column('delivery',JSON,nullable=False))
Index('predictive_zones_push_pending',predictive_zones_push_outbox.c.status,predictive_zones_push_outbox.c.created)

# HH/LL Arm C LIVE card outbox (2026-12-29, Override 3): the
# book's own narrow queue to the futures Discord channel for its
# loud LIVE cards — one per ATTEMPTED dispatch (entry, cancel,
# exit, cleanup; sent or failed) — following the futures_sweep /
# predictive_zones push-outbox precedent above. Declared here for
# the same create_all reason.
hhll_arm_c_push_outbox=Table('hhll_arm_c_push_outbox_v1',meta,
    Column('id',String(64),primary_key=True),Column('status',String(24),nullable=False),
    Column('created',Float,nullable=False),Column('payload',JSON,nullable=False),
    Column('delivery',JSON,nullable=False))
Index('hhll_arm_c_push_pending',hhll_arm_c_push_outbox.c.status,hhll_arm_c_push_outbox.c.created)

# Futures Sweep OVERNIGHT forward shadow episodes
# (compass/futures_sweep_overnight.py; 2026-12-16, Josh): the
# parent book's sweep & reclaim transplanted to a 02:00-02:15 CT
# London-anchor range, MES/MNQ/MYM only, silent, TRACKING only.
# Its own table for the same reason as futures_sweep_episodes
# above — and so the parent book's summary, which recomputes over
# every row of ITS table, never sees an overnight episode.
futures_sweep_overnight_episodes=Table('futures_sweep_overnight_episodes',meta,
    Column('id',String(64),primary_key=True),Column('underlying',String(100),nullable=False),
    Column('status',String(24),nullable=False),Column('created',Float,nullable=False),
    Column('updated',Float,nullable=False),Column('payload',JSON,nullable=False))
Index('futures_sweep_overnight_active',futures_sweep_overnight_episodes.c.status,futures_sweep_overnight_episodes.c.created)

# Structural 0DTE forward shadow episodes (compass/structural_0dte.py;
# 2026-12-17, Josh): forced-flow 0DTE setups (gravity ride / strike
# rejection / unwind benchmark) on QQQ, NDXP, NVDA, PLTR, AMZN, AMD,
# TSLA, MSFT — signal stamps only; fills/exits are tape-scored in
# arrears by the book's own scorer. TRACKING only, silent. Its own
# table so no other book's summary ever sees these rows.
structural_0dte_episodes=Table('structural_0dte_episodes',meta,
    Column('id',String(64),primary_key=True),Column('underlying',String(100),nullable=False),
    Column('status',String(24),nullable=False),Column('created',Float,nullable=False),
    Column('updated',Float,nullable=False),Column('payload',JSON,nullable=False))
Index('structural_0dte_active',structural_0dte_episodes.c.status,structural_0dte_episodes.c.created)

# Flip/Magnet multi-name paper book episodes (compass/flip_magnet.py;
# 2026-12-18, Josh): the Daily Spread recipe ported to the structural
# 0DTE name list — selection + trigger stamps only; fills/exits are
# tape-scored in arrears by the book's own scorer. TRACKING only,
# silent. Its own table for the same reason as the structural book's.
flip_magnet_episodes=Table('flip_magnet_episodes',meta,
    Column('id',String(64),primary_key=True),Column('underlying',String(100),nullable=False),
    Column('status',String(24),nullable=False),Column('created',Float,nullable=False),
    Column('updated',Float,nullable=False),Column('payload',JSON,nullable=False))
Index('flip_magnet_active',flip_magnet_episodes.c.status,flip_magnet_episodes.c.created)

# MYM Turn-of-Month forward shadow episodes (compass/mym_tom.py;
# 2026-11-18, Josh): the 2026-11-10 Session Rules gauntlet's one
# passing cell (MYM TOM) shadow-fired on live 1-minute bars under
# the frozen registration. Declared here for the same reason as
# futures_sweep_episodes above: boot-time create_all must see the
# table before the engine lazily imports the owning module.
mym_tom_episodes=Table('mym_tom_episodes',meta,
    Column('id',String(64),primary_key=True),Column('underlying',String(100),nullable=False),
    Column('status',String(24),nullable=False),Column('created',Float,nullable=False),
    Column('updated',Float,nullable=False),Column('payload',JSON,nullable=False))
Index('mym_tom_active',mym_tom_episodes.c.status,mym_tom_episodes.c.created)

# MYM TOM shadow-alert outbox (2026-11-18 registration, display
# only): the shadow's own narrow queue to the futures Discord
# channel, following the futures_sweep_push precedent above.
mym_tom_push_outbox=Table('mym_tom_push_outbox_v1',meta,
    Column('id',String(64),primary_key=True),Column('status',String(24),nullable=False),
    Column('created',Float,nullable=False),Column('payload',JSON,nullable=False),
    Column('delivery',JSON,nullable=False))
Index('mym_tom_push_pending',mym_tom_push_outbox.c.status,mym_tom_push_outbox.c.created)

spy_checks=Table('spy_plan_checks_v1',meta,
    Column('id',String(64),primary_key=True),Column('version',String(50),nullable=False),
    Column('source_key',String(150),nullable=False),Column('day',String(10),nullable=False),
    Column('phase',String(30),nullable=False),Column('kind',String(24),nullable=False),
    Column('origin',String(30),nullable=False),Column('decision',String(30),nullable=False),
    Column('created',Float,nullable=False),Column('payload',JSON,nullable=False))
Index('spy_plan_check_source',spy_checks.c.version,spy_checks.c.source_key,unique=True)
Index('spy_plan_check_created',spy_checks.c.created,spy_checks.c.id)
spy_options=Table('spy_plan_options_v1',meta,
    Column('id',String(64),primary_key=True),Column('version',String(50),nullable=False),
    Column('day',String(10),nullable=False),Column('status',String(24),nullable=False),
    Column('created',Float,nullable=False),Column('updated',Float,nullable=False),Column('payload',JSON,nullable=False))
Index('spy_plan_one_observation',spy_options.c.version,spy_options.c.day,unique=True)
Index('spy_plan_options_active',spy_options.c.status,spy_options.c.created)
spy_marks=Table('spy_plan_marks_v1',meta,
    Column('id',String(64),primary_key=True),Column('study_id',String(64),nullable=False),
    Column('at',Float,nullable=False),Column('processed_at',Float,nullable=False),
    Column('payload',JSON,nullable=False))
Index('spy_plan_mark_path',spy_marks.c.study_id,spy_marks.c.at,spy_marks.c.id)

# ICE shadow scorecard (2026-10-29): scored evidence rows only — one row
# per detected fire of the ICE base / Max6+RSI variants (their
# frozen-study VIABLE verdicts were WITHDRAWN 2026-10-29 in the
# reconciliation — see compass/ice_shadow.py), horizons resolved in
# place. Dedicated table so retention is managed independently of the
# events store (compass/ice_shadow.py).
ice_shadow_fires=Table('ice_shadow_fires_v1',meta,
    Column('id',String(64),primary_key=True),Column('variant',String(16),nullable=False),
    Column('symbol',String(100),nullable=False),Column('timeframe',String(4),nullable=False),
    Column('side',String(8),nullable=False),Column('fire_ts',Float,nullable=False),
    Column('status',String(16),nullable=False),Column('created',Float,nullable=False),
    Column('r60',Float),Column('payload',JSON,nullable=False))
Index('ice_shadow_open',ice_shadow_fires.c.status,ice_shadow_fires.c.fire_ts)
Index('ice_shadow_variant_ts',ice_shadow_fires.c.variant,ice_shadow_fires.c.fire_ts)

def identity(*args):
    return hashlib.sha256(json.dumps(args,sort_keys=True,default=str).encode()).hexdigest()

class Store:
    def __init__(self,url):
        url=url.replace("postgres://","postgresql+psycopg://",1).replace("postgresql://","postgresql+psycopg://",1)
        if url.startswith("sqlite"):
            options=dict(connect_args={"check_same_thread":False,"timeout":30})
        else:
            # Explicit, bounded pool: every worker shares this engine, and
            # a checkout that waits longer than pool_timeout fails loudly
            # instead of stalling a task behind an exhausted default pool.
            options=dict(pool_size=10,max_overflow=10,pool_timeout=10,
                connect_args={"connect_timeout":10,
                "options":str(make_url(url).query.get("options", ""))+" -c statement_timeout=30000 -c lock_timeout=5000 -c idle_in_transaction_session_timeout=30000",
                "keepalives":1,"keepalives_idle":10,"keepalives_interval":5,
                "keepalives_count":3,"tcp_user_timeout":30000})
        self.engine=create_engine(url,pool_pre_ping=True,**options)
        if url.startswith("sqlite"):
            @event.listens_for(self.engine, "connect")
            def sqlite_wal(connection, record):
                # Readers no longer block behind the writer (local/dev runs
                # and tests share one file across worker threads). The
                # pragma is a no-op on in-memory databases.
                try:
                    connection.execute("PRAGMA journal_mode=WAL")
                except Exception:
                    logging.getLogger('uvicorn.error').warning('SQLite WAL mode unavailable; continuing with the default journal')
        else:
            @event.listens_for(self.engine, "connect")
            def bound_transaction(connection, record):
                # PostgreSQL 17+ can also bound a transaction doing client-side work.
                if connection.info.server_version >= 170000:
                    with connection.cursor() as cursor:
                        cursor.execute("SET SESSION transaction_timeout = '60s'")
                    connection.commit()
        self.insert=sq_insert if url.startswith("sqlite") else pg_insert
        self._closing = False
        self._connections = {}
        self._condition = threading.Condition()
        @event.listens_for(self.engine, "checkout")
        def track(connection, record, proxy):
            with self._condition:
                self._connections[record] = connection
        @event.listens_for(self.engine, "checkin")
        def returned(connection, record):
            with self._condition:
                self._connections.pop(record, None)
                self._condition.notify_all()

    def shutdown(self, timeout=10):
        """Cancel this process's checked-out PostgreSQL queries, then drain them."""
        with self._condition:
            self._closing = True
            connections = list(self._connections.values())
        for connection in connections:
            if self.engine.dialect.name == 'postgresql':
                try:
                    # psycopg binary ships libpq 17+; no unbounded legacy cancel.
                    from psycopg import capabilities
                    if capabilities.has_cancel_safe():
                        connection.cancel_safe(timeout=1)
                except Exception:
                    logging.getLogger('uvicorn.error').warning('Database shutdown cancellation failed')
        with self._condition:
            drained = self._condition.wait_for(lambda: not self._connections, timeout)
        if not drained:
            logging.getLogger('uvicorn.error').warning('Database shutdown drain timed out; server timeouts remain active')
        self.engine.dispose()
        return drained

    def initialize(self):
        with self.engine.begin() as c:
            if self.engine.dialect.name=="postgresql":
                c.execute(text("SELECT pg_advisory_xact_lock(8675309001)"))
            meta.create_all(c)

    @contextmanager
    def tx(self):
        if self._closing:
            raise RuntimeError("Database is shutting down")
        with self.engine.begin() as c:
            if self._closing:
                raise RuntimeError("Database is shutting down")
            yield c

    def append(self,c,kind,source,symbol,ts,payload,key=None):
        q=self.insert(events).values(key=key or identity(kind,source,symbol,ts,payload),
            kind=kind,source=source,symbol=symbol,ts=ts,received=time.time(),payload=payload)
        # INSERT rowcount is not portable (some drivers return -1). The row
        # returned by PostgreSQL/SQLite distinguishes a new insert from dedup.
        return c.execute(q.on_conflict_do_nothing(index_elements=["key"])
            .returning(events.c.id)).first() is not None

    def append_quotes(self,c,source,items):
        """Persist every accepted sample with bounded inserts, not one SQL call each."""
        for start in range(0,len(items),500):
            received=time.time()
            rows=[dict(key=identity('quote',source,symbol,q['ts']),kind='quote',
                source=source,symbol=symbol,ts=q['ts'],received=received,payload=q)
                for symbol,q in items[start:start+500]]
            c.execute(self.insert(events).values(rows)
                .on_conflict_do_nothing(index_elements=['key']))

    def append_bars(self,c,kind,source,items):
        """Bounded multi-row inserts keep history recovery off the live write path."""
        received=time.time()
        for start in range(0,len(items),500):
            rows=[dict(key=identity(kind,source,symbol,stamp,payload),kind=kind,
                source=source,symbol=symbol,ts=stamp,received=received,payload=payload)
                for symbol,stamp,payload in items[start:start+500]]
            c.execute(self.insert(events).values(rows)
                .on_conflict_do_nothing(index_elements=['key']))

    def put(self,c,key,value):
        q=self.insert(state).values(key=key,value=value,updated=time.time())
        c.execute(q.on_conflict_do_update(index_elements=["key"],
            set_={"value":value,"updated":time.time()}))

    def delete(self,c,key):
        c.execute(state.delete().where(state.c.key==key))

    def get(self,c,key,default=None):
        r=c.execute(select(state.c.value).where(state.c.key==key)).first()
        return r[0] if r else default

    def locked_get(self,c,key,default):
        """Serialize read/modify/write windows across live and backfill writers."""
        c.execute(self.insert(state).values(key=key,value=default,updated=time.time())
            .on_conflict_do_nothing(index_elements=['key']))
        return c.execute(select(state.c.value).where(state.c.key==key).with_for_update()).scalar_one()

    def put_quote(self,c,key,value):
        """Atomic source-time comparison: a late snapshot cannot rewind a stream."""
        q=self.insert(state).values(key=key,value=value,updated=time.time())
        result=c.execute(q.on_conflict_do_update(index_elements=['key'],
            set_={'value':value,'updated':time.time()},
            where=state.c.value['ts'].as_float()<=value['ts']).returning(state.c.key))
        return result.first() is not None

    def put_quotes(self,c,items):
        """One ordered upsert for a bounded batch; never rewind source time."""
        latest={}
        for symbol,value in items:
            if symbol not in latest or value['ts']>=latest[symbol]['ts']:
                latest[symbol]=value
        if not latest:return
        now=time.time()
        q=self.insert(state).values([dict(key='quote:'+symbol,value=latest[symbol],updated=now)
            for symbol in sorted(latest)])
        c.execute(q.on_conflict_do_update(index_elements=['key'],
            set_={'value':q.excluded.value,'updated':q.excluded.updated},
            where=state.c.value['ts'].as_float()<=q.excluded.value['ts'].as_float()))

    def put_max(self,c,key,value):
        q=self.insert(state).values(key=key,value=value,updated=time.time())
        c.execute(q.on_conflict_do_update(index_elements=['key'],
            set_={'value':value,'updated':time.time()},
            where=cast(cast(state.c.value,String),Float)<value))

    def _key(self,c):
        """state.key with codepoint ordering where the dialect needs it.

        Prefix membership IS codepoint (str.startswith) semantics. Under
        a glibc/ICU database collation (CI's postgres service, Railway)
        range bounds in database order are NOT startswith: '\uffff'
        collates below ordinary letters there, so key < prefix+'\uffff'
        excludes nearly every real key and prefix() comes back empty
        (proven on a glibc-collated PG 18 cluster, 2026-10-30). Postgres
        therefore compares with COLLATE "C"; SQLite's default BINARY
        collation already is codepoint order.
        """
        return state.c.key.collate("C") if c.dialect.name=="postgresql" else state.c.key

    def prefix(self,c,prefix):
        # Range bounds, not LIKE: a parameterized LIKE 'prefix%' gets a
        # generic plan that ignores the key index (the Oct 2026
        # events-table freeze lesson; app.py get_bars already uses this
        # idiom). With _key()'s codepoint ordering the bounds are exactly
        # startswith semantics for every key not containing '\uffff'.
        key=self._key(c)
        return {r.key:r.value for r in c.execute(select(state).where(
            key>=prefix,key<prefix+"\uffff"))}

    def waiting_pendings(self,c,now):
        """Live selection pendings across both pending prefixes,
        filtered and projected server-side (2026-11-04 lane repair).

        Returns [{'key','symbol','side','signal_price','expires_at'}]
        for rows whose status is 'waiting' and whose selection window
        is still open at `now`.
        Pending rows are never deleted -- they accumulate under
        terminal statuses carrying their full signal + last_selection
        payloads (the prefixes date to 2026-09, so the population is
        ~10^5 rows) -- and a full prefix() haul returns ALL of them to
        whichever transaction asks. The 'pending' chain lane's opening
        transaction was the only lane transaction that read those
        prefixes, and under RTH load its haul no longer fit the
        connection's 30s statement timeout: every lane cycle died
        before target selection while the small-transaction lanes ran
        normally (2026-11-04 behavioral read: 98.4% chain-blocks,
        zero selections; the haul of one prefix alone measured 8.9s
        for 80k rows on an idle local store). The status/expiry
        predicates and the symbol projection therefore run server-side
        over the key range, so only the small live set crosses the
        wire. Writers have always stored expires_at as a numeric
        epoch (engine now+1800 / now+120, scanner item expiry), so
        the float cast cannot fail on legacy rows.
        """
        key=self._key(c)
        expires=cast(state.c.value["expires_at"].as_string(),Float)
        price=cast(state.c.value["signal"]["signal_price"].as_string(),Float)
        out=[]
        for prefix in ('pending_options:','pending_research_options:'):
            rows=c.execute(select(state.c.key,
                state.c.value["signal"]["symbol"].as_string(),
                state.c.value["signal"]["side"].as_string(),
                price,expires).where(
                key>=prefix,key<prefix+"\uffff",
                state.c.value["status"].as_string()=='waiting',
                expires>now))
            out.extend({'key':k,'symbol':symbol,'side':side,
                'signal_price':price_v,'expires_at':exp}
                for k,symbol,side,price_v,exp in rows)
        return out

    def waiting_pending_rows(self,c):
        """Full payloads of every 'waiting' pending row across both
        pending prefixes, in the exact order the old
        {**prefix('pending_options:'), **prefix('pending_research_options:')}
        merge produced (per-prefix key order, options first).

        Scanner.retry_options is the lifecycle writer for these rows:
        it transitions each waiting row (expire / observe / enter /
        pause / route) and re-puts the full payload, so the lane's
        projection (waiting_pendings) cannot serve it -- but it skips
        every non-'waiting' row on sight, so the terminal population
        never needs to cross the wire. The status predicate runs
        server-side over the key range; only waiting rows return.
        Waiting rows whose selection window has already closed are
        included on purpose: expiring them is retry_options' job, so
        unlike waiting_pendings there is no expiry predicate here.
        """
        key=self._key(c)
        out={}
        for prefix in PENDING_PREFIXES:
            rows=c.execute(select(state).where(
                key>=prefix,key<prefix+"\uffff",
                state.c.value["status"].as_string()=='waiting').order_by(key))
            for r in rows: out[r.key]=r.value
        return out

    def pendings_created_between(self,c,prefix,lower,upper):
        """Full payloads under one pending prefix whose created_at
        falls in [lower, upper), filtered server-side.

        daily_results reads the session's research pendings for its
        selection-funnel summary; it previously prefix()-hauled the
        entire accumulated research population and filtered in
        Python. Rows without a numeric created_at are excluded,
        exactly as the old .get('created_at',0) default excluded them
        from any real session window (lower is a session timestamp,
        never 0).
        """
        key=self._key(c)
        created=cast(state.c.value["created_at"].as_string(),Float)
        rows=c.execute(select(state.c.value).where(
            key>=prefix,key<prefix+"\uffff",
            created>=lower,created<upper).order_by(key))
        return list(rows.scalars())

    def _prunable_terminal(self,cutoff):
        """Prunable-terminal predicate: a lifecycle end status, last
        written before the cutoff, and created before the cutoff (a
        missing created_at falls back to the last-write clock).
        'waiting' is never prunable at any age."""
        status=state.c.value["status"].as_string()
        created=cast(state.c.value["created_at"].as_string(),Float)
        return ((status.in_(TERMINAL_PENDING_STATUSES))
            & (state.c.updated<cutoff)
            & (func.coalesce(created,state.c.updated)<cutoff))

    def pending_population(self,c,cutoff):
        """Census of both pending prefixes: per prefix and status,
        the total row count, the count last written before the
        retention cutoff, and the prunable count. Aggregated
        server-side -- the result is a handful of rows however large
        the population grows."""
        key=self._key(c)
        status=state.c.value["status"].as_string()
        out={}
        for prefix in PENDING_PREFIXES:
            rows=c.execute(select(status,func.count(),
                func.sum(case((state.c.updated<cutoff,1),else_=0)),
                func.sum(case((self._prunable_terminal(cutoff),1),else_=0))
                ).where(key>=prefix,key<prefix+"\uffff").group_by(status))
            out[prefix]={s:{'total':t,'older_than_cutoff':int(o or 0),
                'prunable':int(p or 0)} for s,t,o,p in rows}
        return out

    def prune_terminal_pendings_batch(self,c,cutoff,limit):
        """Delete up to `limit` prunable terminal pending rows inside
        the caller's transaction; returns the deleted keys. Batches
        are small and key-ordered so a maintenance pass banks progress
        per batch and never holds an unbounded delete inside one
        transaction (the archive-prune wedge lesson)."""
        key=self._key(c)
        keys=[]
        for prefix in PENDING_PREFIXES:
            if len(keys)>=limit: break
            rows=c.execute(select(state.c.key).where(
                key>=prefix,key<prefix+"\uffff",
                self._prunable_terminal(cutoff)
                ).order_by(key).limit(limit-len(keys)))
            keys.extend(r[0] for r in rows)
        if keys:
            c.execute(delete(state).where(state.c.key.in_(keys)))
        return keys

    def recent_trades(self,c,limit=100):
        """Newest `limit` trade: rows by entered_at, bounded in SQL.

        snapshot_fast polls every 3s and used to prefix-fetch EVERY trade
        since inception to slice [:100] in Python (code-health 2026-10-29).
        The sort/filter now happens server-side over the key range; a
        missing entered_at counts as 0, matching the old .get(...,0).
        """
        entered=func.coalesce(cast(state.c.value["entered_at"].as_string(),Float),0.0)
        key=self._key(c)
        q=(select(state.c.value).where(key>="trade:",
            key<"trade:"+"\uffff").order_by(entered.desc()).limit(limit))
        return [r[0] for r in c.execute(q)]

    def recent(self,c,kind,symbol=None,limit=100,since=None):
        q=select(events).where(events.c.kind==kind)
        if symbol is not None: q=q.where(events.c.symbol==symbol)
        if since is not None: q=q.where(events.c.ts>=since)
        return [dict(r) for r in c.execute(q.order_by(events.c.ts.desc(),events.c.id.desc()).limit(limit)).mappings()]

    def export_events(self,c,kind,symbol=None,since=None,until=None,after_id=0,limit=100):
        """Id-cursor-paged event reads for the admin events-export
        endpoint (2026-10-31): rows of one kind with id > after_id,
        ascending, optionally narrowed by symbol and ts range. Events
        are append-only with monotonic ids, so a caller pages the full
        matching set by feeding back the last id it saw. Serves the
        research reads the HTTP surface previously could not make at
        all (chain_eod payloads, native_premium quote paths)."""
        q=select(events).where(events.c.kind==kind,events.c.id>after_id)
        if symbol is not None: q=q.where(events.c.symbol==symbol)
        if since is not None: q=q.where(events.c.ts>=since)
        if until is not None: q=q.where(events.c.ts<=until)
        return [dict(r) for r in c.execute(q.order_by(events.c.id.asc()).limit(limit)).mappings()]

    def recent_bars_after(self,c,symbol,since,after_id,limit):
        """Bar rows with ts >= since and id > after_id, newest first.

        Companion to recent() for the engine's bar-window cache: events
        are append-only with monotonic ids, so the rows a cached window
        is missing are exactly the in-window rows with a larger id.
        """
        q=(select(events).where(events.c.kind=="bar",events.c.symbol==symbol,
            events.c.ts>=since,events.c.id>after_id)
            .order_by(events.c.ts.desc(),events.c.id.desc()).limit(limit))
        return [dict(r) for r in c.execute(q).mappings()]

    def lease(self,c,name,owner,seconds=30):
        now=time.time()
        c.execute(self.insert(leases).values(key=name,owner=owner,until=now+seconds)
            .on_conflict_do_nothing(index_elements=["key"]))
        r=c.execute(update(leases).where(leases.c.key==name,
            (leases.c.until<now)|(leases.c.owner==owner)).values(owner=owner,until=now+seconds))
        return r.rowcount==1

    def release_lease(self,c,name,owner):
        """Drop a lease held by `owner` (no-op for any other owner), so a
        finished job frees the name immediately instead of at TTL expiry."""
        r=c.execute(delete(leases).where(leases.c.key==name,leases.c.owner==owner))
        return r.rowcount==1

    def health(self,name,status,detail,source_ts=None,monotonic_source=False,**extra):
        with self.tx() as c:
            previous=self.locked_get(c,"health:"+name,{}) if monotonic_source else self.get(c,"health:"+name,{})
            value={**previous,"name":name,"status":status,
                "detail":detail,"checked_at":time.time(),**extra}
            if source_ts is not None:
                value["source_ts"]=max(source_ts,previous.get("source_ts") or source_ts) if monotonic_source else source_ts
            self.put(c,"health:"+name,value)
