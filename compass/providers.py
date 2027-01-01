from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
"""Independent data collectors; no broker order endpoints."""
import asyncio
import logging
import json
import time
import uuid
from datetime import datetime,timedelta,timezone
from urllib.parse import urlparse,parse_qsl
import httpx
import websockets
from websockets.exceptions import ConnectionClosed
from .market import ts,number,day
from .store import identity
from .exposure import calculate
from .diagnostics import redacted_detail
from .vendor import matrix_summary
from .greek_diagnostics import diagnose
from .flow_recovery import collect as collect_flow
from .futures import selection,lead_contract,risk_day
from .instruments import future_root,DATED
from .futures_replay import ReplayBars
from .futures_ingress import IngressProbe
from .futures_writer import FuturesWriter
from .feed_loop import FeedLoop
from .universe import focus_symbols, data_symbols
from .research import collect as collect_research
from .vendor_schedule import matrix_target, matrix_health
from .gamma_convert import INDEX_TO_FUTURES
from .vendor_freshness import progress, log_observation
from .stock_stream import consume as consume_stocks, StockStreamError

def sample_retained(collector,source,retained):
    """Storage-audit cut 2: with QUOTE_SAMPLE_1HZ_ENABLED on the
    collector's config, thin the kind='quote' events copy to one row
    per (source, symbol, source-second) — see compass/quote_sampling.py.
    Flag off (the default, and the case for the bare-namespace collector
    stubs in tests) returns the list untouched: the write behavior is
    byte-identical to before the sampler existed. Module-level because
    quote_batch is exercised unbound against stub collectors."""
    if not retained: return retained
    if not bool(getattr(getattr(collector,'cfg',None),'quote_sample_1hz',False)):
        return retained
    sampler=getattr(collector,'_quote_sampler',None)
    if sampler is None:
        from .quote_sampling import QuoteSampler
        sampler=collector._quote_sampler=QuoteSampler()
    return sampler.filter(source,retained)


class FeedError(Exception):
    def __init__(self,message,status_code=None):
        super().__init__(message)
        self.status_code=status_code


def chain_primary_source(cfg):
    """Primary vendor for option chain snapshots (Massive->Alpaca
    migration, 2026-11-14; Massive cancelled 2026-11-16).
    OPTION_CHAIN_SOURCE (cfg.chain_source) wins when that vendor is
    configured; otherwise whichever vendor is configured serves. The
    default is 'alpaca' (Massive's key is gone from production, so its
    leg only serves if a key is ever re-provisioned). Used by
    Collectors.chains and chain_eod.fetch_chain so every chain read
    follows one policy."""
    want=(getattr(cfg,'chain_source','alpaca') or 'alpaca').strip().lower()
    massive_ok=bool(getattr(cfg,'massive',''))
    alpaca_ok=bool(getattr(cfg,'alpaca_key','') and getattr(cfg,'alpaca_secret',''))
    if want=='alpaca' and alpaca_ok: return 'alpaca'
    if want=='massive' and massive_ok: return 'massive'
    return 'massive' if massive_ok else 'alpaca'

# On-demand chain refresh for live selection pendings (2026-11-03; Josh:
# "move the data, not the gate"). Selection enforces a 120s chain-age
# gate (Engine.options), but the background rotation is designed to
# leave non-focus chains 15 minutes to ~2 hours old, so on 2026-11-02
# 97.6% of selection audits died on chain age (median 4,956s at block).
# While a symbol has a live pending (a 'waiting' pending_options: or
# pending_research_options: row inside its selection window), the
# 'pending' chain lane promotes it to focus-equivalent cadence: it
# becomes due at the same 45s chain age as focus names -- never faster
# -- stalest chain first, at most PENDING_CHAIN_PER_CYCLE fetches per
# lane cycle. The chain_inflight guard and the chain_retry: failure
# backoff apply exactly as in the other lanes, focus symbols are
# served by the focus lane instead (so focus cadence cannot be
# starved), and symbols without pendings keep the existing rotation.
PENDING_CHAIN_MIN_AGE_S=45
# 2026-11-14 funnel fix (Defect 1): the cap rises 2 -> 6 and the
# lane's per-cycle fetches run concurrently (asyncio.gather in
# chains(); the fetch is I/O-bound HTTP and chain_inflight already
# guards overlap). At 2 sequential fetches per cycle the lane
# supplied ~116-327 fetches/hour against the ~560/hour needed to
# hold ~140 pending names inside the 900s gate -- a ~53-minute
# rotation, matching Friday 2026-11-13's median blocked chain age of
# 3,189s. Pending targets are also ordered by window imminence
# (earliest pending expiry first, then stalest) instead of pure
# stalest-first, so fetches land where audits can still use them.
PENDING_CHAIN_PER_CYCLE=6

class Collectors:
    def __init__(self,db,cfg):
        self.db,self.cfg=db,cfg
        self.option_symbols=set()
        # Selection-priority order for option_symbols (pinned/active
        # first), kept alongside the set: capped consumers (Massive)
        # take their subset from the front instead of an arbitrary
        # set-order slice.
        self.option_symbols_ordered=[]
        self.background_option_symbols=[]
        self.client=httpx.AsyncClient(timeout=20,follow_redirects=False,trust_env=False)
        self.live=None
        self.extra_live={}
        self.matrix_last=0
        self.matrix_next=0
        self.matrix_lock=asyncio.Lock()
        self.matrix_cursor=0
        self.chain_cursor=0
        self.chain_selected={}
        self.history_owner=uuid.uuid4().hex
        self.chain_paging={}
        self.chain_inflight=set()
        # Shadow iceberg detector (2026-10-25): in-memory print
        # clustering over both option streams. The streams attach it as
        # their buffer observer; iceberg_pass persists its alerts.
        from .iceberg import IcebergDetector
        self.iceberg=IcebergDetector(cfg)
        # Quote persistence sampler (storage-audit cut 2): inert unless
        # cfg.quote_sample_1hz — see compass/quote_sampling.py.
        from .quote_sampling import QuoteSampler
        self._quote_sampler=QuoteSampler()

    async def close(self):
        if self.live: self.live.stop()
        for client in list(self.extra_live.values()): client.terminate()
        await self.client.aclose()

    async def get(self,url,headers=None,params=None):
        import time as _time
        from .provider_monitor import provider_from_url, record_call
        from urllib.parse import urlparse as _up
        start = _time.time()
        provider = provider_from_url(url)
        # Extract endpoint path for breakdown (e.g., /v3/snapshot/options)
        try:
            endpoint = _up(url).path[:50]  # Truncate long paths
        except:
            endpoint = 'unknown'
        # 2026-10-23: record_call does ~10 DB statements; it used to fail
        # silently (db.conn) and now that it works it must not run on the
        # event loop. Off-loop, fire-and-forget, errors logged not raised.
        async def _record(ok):
            try:
                await asyncio.to_thread(record_call, self.db, provider, endpoint, ok, (_time.time() - start) * 1000)
            except Exception as e:
                logging.getLogger('uvicorn.error').debug('provider usage record failed: %s', type(e).__name__)
        try:
            result = await self.get_with_client(self.client,url,headers,params)
            asyncio.create_task(_record(True))
            return result
        except Exception:
            asyncio.create_task(_record(False))
            raise

    @staticmethod
    async def get_with_client(client,url,headers=None,params=None):
        r=await client.get(url,headers=headers,params=params)
        if r.status_code!=200:
            raise FeedError(f"HTTP {r.status_code}; check entitlement, quota and credentials",r.status_code)
        return r.json()

    async def supervise(self,name,enabled,fn,interval=0):
        if not enabled:
            self.db.health(name,"not_configured","API credentials required")
            return
        delay=2
        while True:
            try:
                await fn()
                delay=2
                await asyncio.sleep(max(1,interval))
            except asyncio.CancelledError: raise
            except Exception as e:
                from .diagnostics import database_error
                detail=str(e) if isinstance(e,FeedError) else database_error(e)
                if isinstance(e,ConnectionClosed):
                    frame=e.rcvd or e.sent
                    detail='Connection closed '+str(frame.code if frame else 'without status')+': '+redacted_detail(
                        frame.reason if frame else 'No close frame',(self.cfg.alpaca_key,self.cfg.alpaca_secret,self.cfg.massive),160)
                try: self.db.health(name,"error",detail+f"; retry in {delay}s")
                except Exception: logging.getLogger('uvicorn.error').exception('%s health write failed',name)
                await asyncio.sleep(delay)
                delay=min(delay*2,120)

    def tasks(self):
        c=self.cfg
        from .provider_coverage import collect as provider_coverage
        from .obsidian import poll as poll_obsidian
        from .extra_futures import tasks as extra_tasks
        from .spy_daily import collect as collect_spy_daily
        from .index_reference import collect as collect_index_reference
        return [
            self.supervise("spy_daily_readiness",bool(c.spy_morning_brief and c.alpaca_key and c.alpaca_secret),lambda:collect_spy_daily(self),60),
            self.supervise("index_reference",bool(c.spy_morning_brief),lambda:collect_index_reference(self),60),
            self.supervise("obsidian",bool(c.obsidian_url),lambda:poll_obsidian(self),5),
            self.supervise("alpaca_stocks",bool(c.alpaca_key and c.alpaca_secret),self.stocks),
            self.supervise("alpaca_history",bool(c.alpaca_key and c.alpaca_secret),self.stock_history),
            self.supervise("provider_coverage",bool(c.alpaca_key and c.alpaca_secret),lambda:provider_coverage(self),60),
            self.supervise("databento_futures",bool(c.databento),self.futures),
            self.supervise("futures_history",bool(c.databento),self.future_history,3600),
            *[self.supervise("option_chain_"+lane,bool(c.massive or (c.alpaca_key and c.alpaca_secret)),
                lambda lane=lane:self.chains(lane),2) for lane in ('indices','focus','background','pending')],
            self.supervise("option_stream",bool(c.massive),self.options),
            self.supervise("alpaca_option_stream",bool(c.alpaca_key and c.alpaca_secret and c.alpaca_option_stream),self.alpaca_options),
            self.supervise("option_recovery",bool(c.massive or (c.alpaca_key and c.alpaca_secret)),self.option_recovery),
            self.supervise("option_subscriptions",bool(c.massive or (c.alpaca_key and c.alpaca_secret)),self.refresh_option_subscriptions,2),
            self.supervise("pending_prune",True,self.pending_prune,300),
            self.supervise("tradermatrix",bool(c.matrix),self.matrix,2),
            self.supervise("tradermatrix_flow",bool(c.matrix),self.flow,20),
            self.supervise("iceberg_detector",bool(getattr(c,'iceberg_detector',True)),self.iceberg_pass,30),
            self.supervise("research",bool(c.matrix and c.research),lambda:collect_research(self),1)]+extra_tasks(self)

    async def flow(self):
        # Head, optional yesterday page, forward recovery, then a head recheck.
        return await collect_flow(self,time.time(),page_cap=4)

    async def iceberg_pass(self):
        """Shadow iceberg detector maintenance, off the stream loop.

        The detector itself does no DB I/O (it is tapped inline from the
        option stream read loop); this pass drains its fired alerts into
        state rows, refreshes its open-interest cache from chain
        snapshots, runs outcome scoring in its own short transaction,
        and flushes the compact diag snapshot + health row. Every step
        is independently guarded: a scoring failure never costs the
        alert drain, and nothing here can reach the stream.
        """
        await asyncio.to_thread(self._iceberg_pass_sync)

    async def pending_prune(self):
        """Daily terminal-pending retention pass, off the event loop
        (same pattern as iceberg_pass). The pass is watermark-gated:
        a call inside 24h of a completed sweep returns at once, and a
        pass interrupted by its batch/time caps resumes on the next
        call. See compass/pending_prune.py for the retention rule."""
        await asyncio.to_thread(self._pending_prune_sync)

    def _pending_prune_sync(self):
        from . import pending_prune as pending_prune_mod
        report = pending_prune_mod.run_pass(self.db, time.time())
        if 'skipped' not in report:
            self.db.health('pending_prune', 'ok',
                f"deleted {report['deleted']} terminal pendings in "
                f"{report['batches']} batches; {report['prunable_after']} "
                f"prunable remain; sweep complete={report['complete']}")

    def _iceberg_pass_sync(self):
        from . import iceberg as iceberg_mod
        det = self.iceberg
        now = time.time()
        log = logging.getLogger('uvicorn.error')
        try:
            alerts = det.drain_alerts()
            if alerts:
                with self.db.tx() as c:
                    for a in alerts:
                        self.db.put(c, 'iceberg_alert:' + a['id'], a)
        except Exception:
            log.exception('iceberg alert drain failed')
        try:
            unders = det.tracked_underlyings()
            if unders:
                oi = {}
                with self.db.tx() as c:
                    for u in unders[:24]:
                        ch = self.db.get(c, 'chain:' + u, {}) or {}
                        for o in ch.get('contracts', []) or []:
                            sym = o.get('symbol')
                            v = number(o.get('oi'))
                            if sym and v is not None:
                                key = str(sym) if str(sym).startswith('O:') \
                                    else 'O:' + str(sym)
                                oi[key] = v
                det.refresh_oi(oi)
        except Exception:
            log.exception('iceberg OI cache refresh failed')
        try:
            with self.db.tx() as c:
                iceberg_mod.score_pass(self.db, c, self.cfg, now)
        except Exception:
            log.exception('iceberg score pass failed')
        try:
            diag = det.snapshot_diag(now)
            with self.db.tx() as c:
                self.db.put(c, 'iceberg:diag', diag)
            self.db.health(
                'iceberg_detector',
                'receiving' if diag['prints_seen'] else 'waiting',
                'Shadow iceberg detector: prints clustered in memory; '
                'only alerts + compact diag persisted',
                diag.get('last_print_ts'),
                prints_seen=diag['prints_seen'],
                quotes_seen=diag['quotes_seen'],
                alerts_fired=diag['alerts_fired'],
                contracts_tracked=diag['contracts_tracked'],
                dup_prints=diag['dup_prints'], errors=diag['errors'],
                last_alert_at=diag.get('last_alert_at'))
        except Exception:
            log.exception('iceberg diag flush failed')

    @property
    def alpaca_headers(self):
        return {"APCA-API-KEY-ID":self.cfg.alpaca_key,"APCA-API-SECRET-KEY":self.cfg.alpaca_secret}

    def stock_symbols(self):
        with self.db.tx() as c:
            return data_symbols(self.db,c,self.cfg,time.time())

    def quote(self,source,symbol,q,instrument_id=None,record=True):
        if not q.get("ts") or number(q.get("bid")) is None or number(q.get("ask")) is None: return
        q={**q,"source":source,"symbol":symbol,"instrument_id":instrument_id,"received":time.time()}
        with self.db.tx() as c:
            if not self.db.put_quote(c,"quote:"+symbol,q): return
            if record and sample_retained(self,source,[(symbol,q)]):
                self.db.append(c,"quote",source,symbol,q["ts"],q,identity("quote",source,symbol,q["ts"]))

    def quote_batch(self,source,items):
        """One transaction per socket batch for latest state and sampled history."""
        # All concurrent stream/recovery writers must lock latest-quote keys in
        # the same order. Preserve within-symbol source order and every sample.
        items=sorted(items,key=lambda row:row[0])
        if source == 'databento':
            return self.future_quote_batch(items)
        parallel_source=source in ('alpaca','massive','massive_rest','alpaca_opra_recovery','alpaca_stock_recovery')
        receipts=[]
        # Bound lock duration; each latest quote and its archive commit together.
        for start in range(0,len(items),32):
            with self.db.tx() as c:
                retained=[];updates=[]
                for symbol,q,record in items[start:start+32]:
                    if not q.get('ts') or number(q.get('bid')) is None or number(q.get('ask')) is None:
                        continue
                    q={**q,'source':source,'symbol':symbol,'received':time.time()}
                    # Parallel stream/recovery readers may commit out of order. Preserve their
                    # sampled history without regressing the latest cache.
                    if not parallel_source and not self.db.put_quote(c,'quote:'+symbol,q):continue
                    updates.append((symbol,q))
                    if record:
                        retained.append((symbol,q))
                if parallel_source:self.db.put_quotes(c,updates)
                self.db.append_quotes(c,source,sample_retained(self,source,retained))
            # This chunk has committed. Later chunks must not inflate its clock.
            committed_at=time.time()
            receipts.extend((symbol,q,committed_at) for symbol,q in updates)
        return receipts

    def future_quote_batch(self, items):
        """Lock each contract once, retain samples, update its latest quote once."""
        from itertools import groupby
        with self.db.tx() as c:
            retained=[]
            for symbol, group in groupby(items, key=lambda row:row[0]):
                quotes=[(q,record) for _,q,record in group if q.get('ts')
                    and number(q.get('bid')) is not None and number(q.get('ask')) is not None]
                if not quotes:continue
                latest=self.db.locked_get(c,'quote:'+symbol,{'ts':0})
                changed=False
                for q,record in quotes:
                    if q['ts'] < latest.get('ts',0):continue
                    from .quote_collection import VERSION as collection_version
                    latest={**q,'source':'databento','symbol':symbol,'received':time.time(),'collection_version':collection_version}
                    changed=True
                    if record:retained.append((symbol,latest))
                if changed:self.db.put(c,'quote:'+symbol,latest)
            self.db.append_quotes(c,'databento',sample_retained(self,'databento',retained))

    def bars(self,source,items,kind="bar"):
        items=sorted((row for row in items if row[1] is not None and
            all(number(row[2].get(k)) is not None for k in ['o','h','l','c','v'])),
            key=lambda row:(row[0],row[1]))
        if not items: return
        # Bound the transaction, not only each INSERT statement. Overlapping
        # live/recovery writers otherwise wait behind a 10,000-row history page.
        for start in range(0,len(items),250):
            chunk=items[start:start+250]
            for attempt in range(4):
                try:
                    Collectors._bar_chunk(self,source,chunk,kind)
                    break
                except DBAPIError as error:
                    code=getattr(error.orig,'sqlstate',None) or getattr(error.orig,'pgcode',None)
                    if code not in {'55P03','40P01','40001'} or attempt==3:raise
                    time.sleep(.05*2**attempt)

    def _bar_chunk(self,source,items,kind):
        with self.db.tx() as c:
            self.db.append_bars(c,kind,source,items)
            latest={}
            windows={}
            for symbol,t,p in items:
                latest[symbol]=max(latest.get(symbol,0),t)
                if kind=='bar':
                    if symbol not in windows:
                        windows[symbol]={r[0]:r for r in self.db.locked_get(c,'bar_window:'+symbol,[])}
                    windows[symbol][t]=[t,p['o'],p['h'],p['l'],p['c'],p['v'],p.get('vw')]
            if kind=="bar":
                for symbol,t in latest.items():
                    self.db.put_max(c,"latestbar:"+symbol,t)
                for symbol,window in windows.items():
                    self.db.put(c,'bar_window:'+symbol,sorted(window.values(),key=lambda r:r[0])[-1800:])

    async def stocks(self):
        feed=FeedLoop('stocks')
        task=asyncio.run_coroutine_threadsafe(self.stock_connection(),feed.loop)
        try: await asyncio.wrap_future(task)
        finally: await asyncio.to_thread(feed.close)

    async def stock_connection(self):
        await asyncio.to_thread(self.db.health,"alpaca_stocks","connecting",self.cfg.feed.upper()+" stream")
        async with websockets.connect("wss://stream.data.alpaca.markets/v2/"+self.cfg.feed,ping_interval=20,max_queue=4096) as ws:
            await ws.send(json.dumps({"action":"auth","key":self.cfg.alpaca_key,"secret":self.cfg.alpaca_secret}))
            try:
                await consume_stocks(ws,self)
            except StockStreamError as error:
                raise FeedError(str(error)) from None

    async def option_recovery(self):
        feed=FeedLoop('option-recovery')
        task=asyncio.run_coroutine_threadsafe(self.recovery_connection(),feed.loop)
        try: await asyncio.wrap_future(task)
        finally: await asyncio.to_thread(feed.close)

    async def recovery_connection(self):
        # HTTP transports belong to this loop; never share the main-loop client.
        from types import SimpleNamespace
        from .option_recovery import recover, recover_stocks
        async with httpx.AsyncClient(timeout=20,follow_redirects=False,trust_env=False) as client:
            async def get(url,headers=None,params=None):
                return await self.get_with_client(client,url,headers,params)
            worker=SimpleNamespace(db=self.db,cfg=self.cfg,get=get,
                quote_batch=self.quote_batch,alpaca_headers=self.alpaca_headers)
            async def lane(name, operation):
                delay=2
                while True:
                    try:
                        await operation(worker)
                        delay=2
                    except asyncio.CancelledError: raise
                    except Exception as error:
                        await asyncio.to_thread(self.db.health,name,'error',
                            type(error).__name__+f'; retry in {delay}s')
                        await asyncio.sleep(delay)
                        delay=min(delay*2,120)
                        continue
                    await asyncio.sleep(2)
            tasks=[asyncio.create_task(lane(name,operation)) for name,operation in
                   (('option_recovery',recover),('stock_recovery',recover_stocks))]
            try:
                await asyncio.gather(*tasks)
            finally:
                for task in tasks:task.cancel()
                await asyncio.gather(*tasks,return_exceptions=True)

    async def stock_history(self):
        feed=FeedLoop('stock-history')
        task=asyncio.run_coroutine_threadsafe(self.history_connection(),feed.loop)
        try: await asyncio.wrap_future(task)
        finally: await asyncio.to_thread(feed.close)

    async def history_connection(self):
        from types import SimpleNamespace
        from .stock_history import collect
        from .secondary_data import refresh
        import logging
        async with httpx.AsyncClient(timeout=20,follow_redirects=False,trust_env=False) as client:
            async def get(url,headers=None,params=None):
                return await self.get_with_client(client,url,headers,params)
            worker=SimpleNamespace(db=self.db,cfg=self.cfg,get=get,stock_symbols=self.stock_symbols,
                bars=self.bars,quote_batch=self.quote_batch,alpaca_headers=self.alpaca_headers)
            async def lane(name,operation):
                delay=2
                while True:
                    try:
                        await operation(worker)
                        delay=2
                    except asyncio.CancelledError:raise
                    except Exception as error:
                        from .diagnostics import database_error
                        detail=str(error) if isinstance(error,FeedError) else database_error(error)
                        await asyncio.to_thread(self.db.health,name,'error',detail+f'; retry in {delay}s')
                        await asyncio.sleep(delay)
                        delay=min(120,delay*2)
                        continue
                    await asyncio.sleep(2)
            logging.getLogger('uvicorn.error').info('Stock history worker: isolated_loop=true bounded_recovery=true')
            tasks=[asyncio.create_task(lane('alpaca_history',collect))]
            if self.cfg.secondary:tasks.append(asyncio.create_task(lane('secondary_data',refresh)))
            try:await asyncio.gather(*tasks)
            finally:
                for task in tasks:task.cancel()
                await asyncio.gather(*tasks,return_exceptions=True)

    async def history(self,incremental=False):
        if incremental:
            from .stock_history import collect
            return await collect(self)
        newest=None
        failures=[]
        universe=await asyncio.to_thread(self.stock_symbols)
        async def batch_history(batch,frame,days,kind):
            nonlocal newest
            params={"symbols":",".join(batch),"timeframe":frame,
                "start":(datetime.now(timezone.utc)-timedelta(days=days)).isoformat(),
                "limit":10000,"feed":self.cfg.feed,"adjustment":"split","sort":"asc"}
            try:
                for _ in range(20):
                    data=await self.get("https://data.alpaca.markets/v2/stocks/bars",self.alpaca_headers,params)
                    items=[(symbol,ts(b["t"]),{k:b[k] for k in ["o","h","l","c","v","vw"] if k in b})
                        for symbol,bars in data.get("bars",{}).items() for b in bars]
                    await asyncio.to_thread(self.bars,"alpaca",items,kind)
                    if items: newest=max(newest or 0,max(item[1] for item in items))
                    if not data.get("next_page_token"): return
                    params["page_token"]=data["next_page_token"]
                raise FeedError("History pagination cap reached for a watchlist batch; incomplete")
            except FeedError as error:
                if error.status_code in (401,403,429): raise
                if error.status_code in (400,422) and len(batch)>1:
                    for symbol in batch: await batch_history((symbol,),frame,days,kind)
                else:
                    failures.append({"symbols":list(batch),"frame":frame,"reason":str(error)})
        for frame,days,kind in [("1Min",7,"bar"),("1Day",120,"daily")]:
            for offset in range(0,len(universe),8):
                await batch_history(universe[offset:offset+8],frame,days,kind)
        self.db.health("alpaca_history","partial" if failures else "available",
            "Batched full-watchlist history: 7 calendar days minute bars; 120 calendar days daily bars",newest,
            failed_batches=failures,watch_symbols=len(universe))

    async def future_history(self):
        import databento as sdk
        from .future_history import recover
        await asyncio.to_thread(recover,self,sdk.Historical(key=self.cfg.databento),time.time())

    def future_targets(self):
        targets=selection(self.cfg.futures,time.time())
        symbols={t["raw_symbol"] for t in targets}
        now=time.time()
        with self.db.tx() as c:
            for p in self.db.prefix(c,"position:").values():
                if p.get("status")!="open" or p.get("asset")!="future": continue
                root=future_root(p.get("symbol") or "")
                if root not in ("MES","MNQ","ES","NQ"): continue
                raw=(p.get("symbol") or "").split("@")[0]
                if DATED.fullmatch(raw):
                    # Already a dated raw contract (e.g. MESZ6@42001581); keep streaming it.
                    symbols.add(raw)
                    continue
                # Configured aliases (e.g. MES.c.0 from ICT paper positions) are not valid
                # raw_symbol subscriptions; Databento rejects them and the whole stream dies.
                # Resolve to the lead contract as of entry instead.
                entered=p.get("entered_at") or now
                symbols.add(lead_contract(root,risk_day(entered))["raw_symbol"])
        return targets,sorted(symbols)

    async def futures(self):
        import databento as db
        targets,symbols=self.future_targets()
        self.db.health("databento_futures","connecting","GLBX.MDP3 explicit contracts: "+", ".join(symbols))
        def run():
            feed_loop=FeedLoop("CME")
            try:
                client=db.Live(key=self.cfg.databento,heartbeat_interval_s=15,reconnect_policy="none",slow_reader_behavior="warn",loop=feed_loop.loop)
            except BaseException:
                feed_loop.close()
                raise
            self.live=client
            last={}
            writer=FuturesWriter(self,"CME")
            replay=ReplayBars(writer)
            probe=IngressProbe("CME")
            def callback(r):
                replay.flush_due()
                if isinstance(r,db.ErrorMsg):
                    raise FeedError("Databento stream: "+redacted_detail(r.err,(self.cfg.databento,)))
                if isinstance(r,db.SymbolMappingMsg):
                    raw,iid=str(r.stype_in_symbol),r.instrument_id
                    def save_mapping(raw=raw,iid=iid):
                        with self.db.tx() as c:
                            target=next((t for t in targets if t["raw_symbol"]==raw),None)
                            self.db.append(c,"mapping","databento",raw,time.time(),
                                {"instrument_id":iid,"input":target["configured_symbol"] if target else raw,"output":raw})
                            if target:
                                self.db.put(c,"contract:"+target["root"],{**target,"instrument_id":iid,
                                    "resolved_symbol":f"{raw}@{iid}","mapping_source":"databento live mapping","at":time.time()})
                    writer.metadata(save_mapping)
                    return
                iid=getattr(r,"instrument_id",None)
                alias=client.symbology_map.get(iid)
                if alias is None: return
                symbol=f"{alias}@{iid}"
                t=r.ts_event/1e9
                if isinstance(r,db.MBP1Msg):
                    probe.quote(symbol,r)
                if isinstance(r,db.OHLCVMsg):
                    replay.add((symbol,t,{"o":r.open/1e9,"h":r.high/1e9,"l":r.low/1e9,"c":r.close/1e9,"v":r.volume,"instrument_id":iid,"alias":str(alias)}))
                elif isinstance(r,db.MBP1Msg) and time.monotonic()-last.get(symbol,0)>.25:
                    level=r.levels[0]
                    if level.bid_px<9e18 and level.ask_px<9e18:
                        probe.writing(symbol,lambda: writer.quote("databento",symbol,{"ts":t,"bid":level.bid_px/1e9,"ask":level.ask_px/1e9,"bid_size":level.bid_sz,"ask_size":level.ask_sz,"callback_at":time.time()},iid))
                    last[symbol]=time.monotonic()
                if time.monotonic()-last.get("health",0)>5:
                    writer.metadata(lambda stamp=t:self.db.health("databento_futures","receiving","Contract ID retained; BBO sampled up to 4 Hz",stamp,monotonic_source=True))
                    last["health"]=time.monotonic()
            errors=[]
            def on_error(error):
                errors.append(str(error) if isinstance(error,FeedError) else type(error).__name__)
                self.db.health("databento_futures","error","Callback failed; stopping stream for controlled reconnect")
                client.terminate()
            try:
                client.add_callback(probe.wrap(callback),exception_callback=on_error)
                # Weekend/maintenance replay can be shorter than 23 hours.
                # Let the gateway select its earliest retained bar; keep BBO live.
                client.subscribe(dataset="GLBX.MDP3",schema="ohlcv-1m",stype_in="raw_symbol",symbols=symbols,
                    start=0)
                client.subscribe(dataset="GLBX.MDP3",schema="mbp-1",stype_in="raw_symbol",symbols=symbols)
                client.start()
                self.db.health("databento_futures","connected","Waiting for CME market events: "+", ".join(symbols))
                client.block_for_close()
            finally:
                client.stop()
                try: replay.flush()
                finally:
                    try: writer.close()
                    finally: feed_loop.close()
            if errors: raise FeedError("Databento callback failure: "+errors[0])
        try:
            task=asyncio.create_task(asyncio.to_thread(run))
            while not task.done():
                await asyncio.wait({task},timeout=30)
                if self.future_targets()[1]!=symbols and self.live:
                    self.live.stop()
                    break
            await asyncio.shield(task)
        except asyncio.CancelledError:
            # to_thread cancellation cannot stop the SDK/persistence threads.
            # Wait for their accepted writes before the app closes its database.
            if self.live:self.live.terminate()
            await asyncio.shield(task)
            raise
        except db.BentoError as error:
            raise FeedError("Databento: "+redacted_detail(error,(self.cfg.databento,))) from None

    async def chains(self,lane='all'):
        from .swing_ideas import active_underlyings
        source=chain_primary_source(self.cfg)
        now=time.time()
        with self.db.tx() as c:
            focus=focus_symbols(self.db,c,self.cfg,now,self.cfg.option_focus)
            universe=list(self.cfg.watch_symbols)
            rotation=universe[self.chain_cursor:]+universe[:self.chain_cursor]
            retries=self.db.prefix(c,'chain_retry:')
            retry=lambda s: now>=retries.get('chain_retry:'+s,{}).get('retry_at',0)
            indices=[s for s in ('SPY','QQQ','IWM') if s in universe]
            focus=list(dict.fromkeys(indices+focus))
            retry_base=retry
            retry=lambda s: s not in self.chain_inflight and retry_base(s)
            inventory=self.db.prefix(c,'chain_inventory:')
            age=lambda s: inventory.get('chain_inventory:'+s,{}).get('at',0)
            due=sorted((s for s in focus if retry(s) and now-age(s)>=45),key=age)
            # Refresh each carried contract's terms before observing the new session.
            # Rotate all held swing names even when there are more than the focus cap.
            carried=active_underlyings(c)
            background=sorted((s for s in dict.fromkeys(carried+rotation)
                if s not in focus and retry(s) and now-age(s)>=900),key=age)
            # Live selection pendings (2026-11-03): symbols with a
            # 'waiting' pending inside its window, outside focus (the
            # focus lane already serves those at the same cadence).
            pending_due=[]
            requested_due=[]
            if lane=='pending':
                # Live set via Store.waiting_pendings (server-side
                # status/expiry filter + symbol projection). The lane
                # previously prefix()-hauled both pending prefixes in
                # full; pending rows are never deleted, the accumulated
                # population outgrew this opening transaction's
                # statement timeout under RTH load, and the lane died
                # before selecting anything (2026-11-04 repair; see
                # Store.waiting_pendings).
                live=set()
                expiry={}
                for row in self.db.waiting_pendings(c,now):
                    symbol=row.get('symbol')
                    if (symbol and '@' not in symbol
                            and symbol in universe and symbol not in focus):
                        live.add(symbol)
                        exp=row.get('expires_at')
                        if exp is not None:
                            expiry[symbol]=min(exp,expiry.get(symbol,exp))
                # Imminence order (2026-11-14, Defect 1B): earliest
                # pending-window expiry first, stalest chain as the
                # tiebreak -- fetches land where audits can still use
                # them instead of on the globally oldest chain.
                pending_due=sorted((s for s in live
                    if retry(s) and now-age(s)>=PENDING_CHAIN_MIN_AGE_S),
                    key=lambda s:(expiry.get(s,float('inf')),age(s)))
                # Audit-imminence requests (rendezvous, 2026-11-05):
                # a selection audit blocked on chain age writes one
                # chain_refresh_request:<symbol> row (see
                # Engine.options). Outstanding requests are served
                # FIRST, ahead of the stalest-first pending order,
                # within the same per-cycle cap; the chain_inflight
                # guard and failure backoff apply exactly as for
                # pendings. A requested symbol is served even when it
                # sits in focus -- the focus lane only rotates its
                # whole set; the rendezvous is for this audit's name.
                # One row per symbol by key, so the prefix read is
                # bounded by the universe (~162 small rows).
                for key,row in self.db.prefix(c,'chain_refresh_request:').items():
                    row=row or {}
                    symbol=row.get('symbol') or key[len('chain_refresh_request:'):]
                    if (symbol and '@' not in symbol and symbol in universe
                            and row.get('expires_at',row.get('at',0)+120)>now
                            and retry(symbol)
                            and now-age(symbol)>=PENDING_CHAIN_MIN_AGE_S):
                        requested_due.append(symbol)
                requested_due=sorted(set(requested_due),key=age)
            # Independent bounded lanes: carried/background backlogs must never
            # occupy the index or fast research worker. Each lane is oldest-first.
            targets=(list(dict.fromkeys(requested_due+pending_due))[:PENDING_CHAIN_PER_CYCLE] if lane=='pending' else
                [s for s in due if s in indices][:1] if lane=='indices' else
                [s for s in due if s not in indices][:1] if lane=='focus' else
                background[:1] if lane=='background' else due[:1]+background[:1])
            self.chain_inflight.update(targets)
        if lane=='pending':
            # Concurrent fetch (2026-11-14, Defect 1A): the pending
            # lane's per-cycle targets are independent I/O-bound HTTP
            # fetches; gather runs them in parallel instead of
            # serializing ~10-30s per symbol. Each task handles its
            # own vendor fallback, persistence and inflight release.
            await asyncio.gather(*(self._chain_one(symbol,source,focus)
                                   for symbol in targets))
        else:
            for symbol in targets:
                source=await self._chain_one(symbol,source,focus)
        with self.db.tx() as c:
            held=[p["symbol"] for p in self.db.prefix(c,"position:").values() if p.get("status")=="open" and p.get("asset")=="option"]
            contract_count=sum(v['contracts'] for k,v in self.db.prefix(c,'chain_inventory:').items() if k[16:] in self.cfg.watch_symbols)
        with self.db.tx() as c:
            for symbol in focus:
                if symbol not in self.chain_selected:
                    chain=self.db.get(c,'chain:'+symbol,{})
                    self.chain_selected[symbol]=[o['symbol'] for o in select_contracts(chain.get('contracts',[]),
                        chain.get('selection_reference'),max(4,self.cfg.stream_limit//max(1,len(focus))))]
        selected=[]
        choices=[self.chain_selected.get(s,[]) for s in focus]
        for i in range(max((len(rows) for rows in choices),default=0)):
            selected.extend(rows[i] for rows in choices if i<len(rows))
        self.background_option_symbols=selected
        await self.refresh_option_subscriptions()
        self.db.health("option_chain","available",source+"; independent index, focus and background lanes; refresh eligibility 45s / 15m, actual ages shown",
            stream_contracts=len(self.option_symbols),contracts=contract_count,focus_symbols=focus,watch_symbols=len(self.cfg.watch_symbols),poll_ts=time.time(),source_ts=None)
        if lane!='all':
            self.db.health('option_chain_'+lane,'running','Independent '+lane+' chain refresh worker',
                poll_ts=time.time(),selected=targets)

    async def _chain_one(self,symbol,source,focus):
        """Fetch + persist one symbol's chain for a chains() cycle.

        Returns the effective source after any Massive<->Alpaca
        fallback, so the sequential lanes thread it exactly as the
        in-line loop did. The pending lane gathers these concurrently
        and ignores the returns (each task falls back independently).
        Extracted 2026-11-14 for the pending-lane parallelization
        (funnel fix Defect 1A); the body is otherwise the loop's."""
        now=time.time()
        try:
            # 2026-10-14: Massive->Alpaca fallback. If Massive fails,
            # try Alpaca instead of leaving chains empty (breaks OPRA).
            # 2026-11-14: generalized for the migration — the primary
            # comes from OPTION_CHAIN_SOURCE (default massive, so the
            # default path is byte-identical); with Alpaca primary, a
            # failure falls back to Massive when it is configured.
            if source=="massive":
                try:
                    contracts,complete=await self.massive_chain(symbol)
                except Exception:
                    source="alpaca"
                    contracts,complete=await self.alpaca_chain(symbol)
            else:
                try:
                    contracts,complete=await self.alpaca_chain(symbol)
                except Exception:
                    if not self.cfg.massive: raise
                    source="massive"
                    contracts,complete=await self.massive_chain(symbol)
            now=time.time()
            with self.db.tx() as c:
                q=self.db.get(c,"quote:"+symbol)
                spot=(q["bid"]+q["ask"])/2 if q and -1<=now-q["ts"]<120 and 0<q["bid"]<=q["ask"] else None
                reference,reference_ts=spot,q["ts"] if spot else None
                if reference is None:
                    last_bar=self.db.recent(c,"bar",symbol,limit=1)
                    if last_bar:
                        reference=number(last_bar[0]["payload"].get("c"))
                        reference_ts=last_bar[0]["ts"]
                exposure=calculate(contracts,spot,now,source,complete)
                exposure["spot_asof"]=q["ts"] if spot else None
                chain={"contracts":contracts,"complete":complete,"asof":now,"source":source,
                    "selection_reference":reference,"selection_reference_ts":reference_ts,
                    "selection_note":"Historical references seed subscriptions only; execution needs fresh quotes"}
                # Full chains remain in latest state only. The historical
                # chain_archive event copy was write-only (no reader in
                # the codebase; audited 2026-10-21) and is no longer
                # stored — it was the bulkiest unused payload in events.
                self.db.put(c,"chain:"+symbol,chain)
                self.db.put(c,'chain_inventory:'+symbol,{'contracts':len(contracts),'at':now})
                self.db.put(c,'chain_retry:'+symbol,{'retry_at':0})
                # Rendezvous consumption (2026-11-05): this fresh
                # chain satisfies any outstanding audit-imminence
                # request for the symbol, whichever lane asked.
                self.db.delete(c,'chain_refresh_request:'+symbol)
                self.db.put(c,"exposure:"+symbol,exposure)
                self.db.put(c,"greeks:"+symbol,{**diagnose(contracts,reference,reference_ts,now,complete),
                    "pagination":self.chain_paging.get(symbol,{})})
                self.db.append(c,"exposure",source,symbol,now,exposure)
            chosen=select_contracts(contracts,reference,max(4,self.cfg.stream_limit//max(1,len(focus))))
            self.chain_selected[symbol]=[o["symbol"] for o in chosen]
            for o in chosen:
                if o.get("quote"): self.quote(source,o["symbol"],o["quote"])
            self.db.health('chain_'+symbol,'available','Options chain fetched',poll_ts=now,contracts=len(contracts))
        except asyncio.CancelledError: raise
        except Exception as error:
            from .diagnostics import database_error
            detail=str(error) if isinstance(error,FeedError) else database_error(error)
            self.db.health('chain_'+symbol,'error',detail)
            # An unavailable/delisted name must not stop other chains.
            with self.db.tx() as c:
                self.db.put(c,'chain_retry:'+symbol,{'at':now,'retry_at':now+300})
        finally:
            self.chain_inflight.discard(symbol)
        return source

    async def refresh_option_subscriptions(self):
        """Reconcile tracked ideas every two seconds, independently of chain HTTP work."""
        from .option_ideas import stream_requests
        from .swing_ideas import stream_requests as swing_requests
        from .spy_study import stream_requests as spy_requests
        from .spy_timeframes import stream_requests as timeframe_requests
        from .obsidian import contracts as watchlist_contracts
        from .setup_study import option_requests
        from .zero_dte_paper import active_contracts as zdte_active
        def reconcile():
            now=time.time()
            with self.db.tx() as c:
                from .active_observations import inventory, select_contracts
                active=inventory(self.db,c,now)
                # 0DTE pending candidates form the reserved tranche
                # (2026-11-14 funnel fix, Defect 2B): passed to
                # select_contracts separately so they fill the cap
                # right after pinned actives, ahead of general
                # requests and focus background.
                pending_requests=option_requests(self.db,c,now,self.cfg.option_0dte_max_dte)
                requested=(stream_requests(c,now)
                    +swing_requests(c,now)+spy_requests(c,now,'pending')+spy_requests(c,now,'open')
                    +timeframe_requests(c,now,'pending')+timeframe_requests(c,now,'open')
                    +watchlist_contracts(c,now)
                    +zdte_active(self.db,c,now))
                previous=self.db.get(c,'options:subscriptions',{}).get('symbols',[])
                selected,missing=select_contracts(active['options'],previous,requested,
                    self.background_option_symbols,self.cfg.stream_limit,
                    pending=pending_requests)
                self.option_symbols=set(selected)
                self.option_symbols_ordered=list(selected)
                all_requested=pending_requests+requested
                report=dict(at=now,symbols=selected,active_contracts=len(active['options']),active_symbols=active['options'],
                    active_missing=missing,capacity=self.cfg.stream_limit,
                    requested_ideas=len(set(all_requested)),waiting_ideas=len(set(all_requested)-set(selected)))
                self.db.put(c,'options:subscriptions',report)
            self.db.health('option_subscriptions','partial' if missing else 'running',
                'Active observations pinned before pending candidates; acknowledgements and fresh quotes checked separately',**report)

        await asyncio.to_thread(reconcile)

    async def massive_chain(self,symbol,expiry_start=None,expiry_end=None,page_limit=40,full_greeks=False):
        url="https://api.massive.com/v3/snapshot/options/"+symbol
        params={"apiKey":self.cfg.massive,"limit":250,"expiration_date.gte":expiry_start or day(time.time()),"expiration_date.lte":expiry_end or day(time.time()+self.cfg.chain_dte*86400)}
        out={}
        pages_seen=set()
        raw_count=overlaps=conflicts=0
        for _ in range(page_limit):
            if url in pages_seen: raise FeedError("Options pagination repeated a page")
            pages_seen.add(url)
            data=await self.get(url,params=params)
            for x in data.get("results",[]):
                raw_count+=1
                d,g,q=x.get("details") or {},x.get("greeks") or {},x.get("last_quote") or {}
                o={"symbol":d.get("ticker"),"underlying":symbol,"expiry":d.get("expiration_date"),
                    "strike":d.get("strike_price"),"type":d.get("contract_type"),"multiplier":d.get("shares_per_contract"),
                    "oi":x.get("open_interest"),"oi_date":None,"gamma":g.get("gamma"),"delta":g.get("delta"),
                    "gamma_field":"absent" if "gamma" not in g else "null" if g["gamma"] is None else "value",
                    "greek_fields":sorted(k for k in g if k in {"gamma","delta","theta","vega"}),
                    "iv":x.get("implied_volatility"),"volume":x.get("day",{}).get("volume")}
                # The live chain dict drops theta/vega (nothing intraday
                # consumes them). The EOD archive snapshot passes
                # full_greeks=True so the retained chain keeps the full
                # greek set for retrospective options modeling.
                if full_greeks:
                    o["theta"]=g.get("theta")
                    o["vega"]=g.get("vega")
                if o["symbol"] and o["expiry"] and o["strike"]:
                    o["quote"]={"ts":ts(q.get("last_updated")),"bid":q.get("bid"),"ask":q.get("ask"),
                        "bid_size":q.get("bid_size",0),"ask_size":q.get("ask_size",0)}
                    old=out.get(o["symbol"])
                    if old:
                        overlaps+=1
                        conflicts+=any(old.get(k)!=o.get(k) for k in ("gamma","oi","iv","gamma_field"))
                    if not old or (o["quote"]["ts"] or 0)>=(old["quote"]["ts"] or 0): out[o["symbol"]]=o
            self.chain_paging[symbol]={"pages":len(pages_seen),"returned_records":raw_count,
                "unique_contracts":len(out),"overlaps_merged":overlaps,"conflicting_overlaps":conflicts,
                "merge_policy":"One row per contract; newest quote timestamp wins, last occurrence breaks equal timestamps. Pagination is not an atomic snapshot."}
            url=data.get("next_url")
            if not url: return list(out.values()),True
            if urlparse(url).hostname not in {"api.massive.com","api.polygon.io"}:
                raise FeedError("Unexpected pagination host")
            # HTTPX params replace a URL's existing query. Preserve the vendor
            # cursor explicitly, or every request silently re-fetches page 1.
            params=[(k,v) for k,v in parse_qsl(urlparse(url).query,keep_blank_values=True) if k!="apiKey"]+[("apiKey",self.cfg.massive)]
        return list(out.values()),False

    async def alpaca_chain(self,symbol,expiry_start=None,expiry_end=None,page_limit=30):
        metadata={}
        params={"underlying_symbols":symbol,"status":"active","expiration_date_gte":expiry_start or day(time.time()),
            "expiration_date_lte":expiry_end or day(time.time()+self.cfg.chain_dte*86400),"limit":1000}
        complete=False
        for _ in range(page_limit):
            data=await self.get(self.cfg.alpaca_base_url + "/v2/options/contracts",self.alpaca_headers,params)
            for x in data.get("option_contracts",[]): metadata[x["symbol"]]=x
            if not data.get("next_page_token"):
                complete=True
                break
            params["page_token"]=data["next_page_token"]
        params={"feed":"opra","limit":1000,"expiration_date_gte":expiry_start or day(time.time()),"expiration_date_lte":expiry_end or day(time.time()+self.cfg.chain_dte*86400)}
        out=[]
        for _ in range(page_limit):
            data=await self.get("https://data.alpaca.markets/v1beta1/options/snapshots/"+symbol,self.alpaca_headers,params)
            for ticker,x in data.get("snapshots",{}).items():
                d,g,q=metadata.get(ticker,{}),x.get("greeks",{}),x.get("latestQuote",{})
                if not d:
                    out.append({"symbol":ticker,"underlying":symbol,"expiry":"9999-12-31","strike":0,"type":None,"multiplier":None,"oi":None,"gamma":g.get("gamma"),"join_status":"missing_contract_metadata"})
                    continue
                o={"symbol":ticker,"underlying":symbol,"expiry":d["expiration_date"],"strike":float(d["strike_price"]),
                    "type":d["type"],"multiplier":number(d.get("size")),"oi":number(d.get("open_interest")),
                    "oi_date":d.get("open_interest_date"),"gamma":g.get("gamma"),"delta":g.get("delta"),
                    "theta":g.get("theta"),"vega":g.get("vega"),"iv":x.get("impliedVolatility")}
                out.append(o)
                o["quote"]={"ts":ts(q.get("t")),"bid":q.get("bp"),"ask":q.get("ap"),
                    "bid_size":q.get("bs",0),"ask_size":q.get("as",0)}
            if not data.get("next_page_token"):
                seen={o["symbol"] for o in out}
                for ticker,d in metadata.items():
                    if ticker not in seen:
                        out.append({"symbol":ticker,"underlying":symbol,"expiry":d["expiration_date"],"strike":float(d["strike_price"]),
                            "type":d["type"],"multiplier":number(d.get("size")),"oi":number(d.get("open_interest")),
                            "oi_date":d.get("open_interest_date"),"gamma":None,"join_status":"missing_snapshot"})
                return out,complete
            params["page_token"]=data["next_page_token"]
        return out,False

    async def options(self):
        feed = FeedLoop("options")
        task = asyncio.run_coroutine_threadsafe(self.option_connection(), feed.loop)
        try:
            await asyncio.wrap_future(task)
        finally:
            await asyncio.to_thread(feed.close)

    async def alpaca_options(self):
        feed = FeedLoop("alpaca_options")
        task = asyncio.run_coroutine_threadsafe(self.alpaca_option_connection(), feed.loop)
        try:
            await asyncio.wrap_future(task)
        finally:
            await asyncio.to_thread(feed.close)

    async def option_connection(self):
        while not self.option_symbols:
            await asyncio.to_thread(self.db.health,"option_stream","waiting","Waiting for verified chain to select contracts")
            await asyncio.sleep(5)
        await asyncio.to_thread(self.db.health,"option_stream","connecting","Opening Massive options stream")
        async with websockets.connect("wss://socket.massive.com/options",max_queue=8192,ping_interval=20) as ws:
            await ws.send(json.dumps({"action":"auth","params":self.cfg.massive}))
            await asyncio.to_thread(self.db.health,"option_stream","authenticating","Waiting for Massive authentication acknowledgement")
            from .option_stream import consume, OptionStreamError
            try:
                await consume(ws,self)
            except OptionStreamError as error:
                raise FeedError(str(error)) from None

    async def alpaca_option_connection(self):
        """Parallel Alpaca OPRA stream for the Massive-migration parity run.

        Gated by ALPACA_OPTION_STREAM_ENABLED (default off). Feeds the same
        downstream with source-tagged rows; Massive remains the primary until
        the comparison proves parity.
        """
        # Bounded wait (2026-11-22): consume()'s subscriptions() task
        # already copes with an empty selection — after 30s it engages a
        # dynamic SPY/QQQ fallback ladder. Waiting here forever for a
        # non-empty set made that fallback unreachable: when the socket
        # died on 2026-11-18 the reconnect parked in this loop while the
        # selection was empty, and the stream never came back. Wait up
        # to ~30s for the selector, then connect anyway and let the
        # in-stream ladder carry coverage until selection repopulates.
        waited=0
        while not self.option_symbols and waited<30:
            await asyncio.to_thread(self.db.health,"alpaca_option_stream","waiting","Waiting for verified chain to select contracts")
            await asyncio.sleep(5)
            waited+=5
        await asyncio.to_thread(self.db.health,"alpaca_option_stream","connecting","Opening Alpaca OPRA stream")
        from .alpaca_option_stream import consume as alpaca_consume, ALPACA_OPRA_WS
        from .option_stream import OptionStreamError
        async with websockets.connect(ALPACA_OPRA_WS,max_queue=8192,ping_interval=20) as ws:
            try:
                await alpaca_consume(ws,self)
            except OptionStreamError as error:
                raise FeedError(str(error)) from None
            except Exception as error:
                # 2026-10-20: a bare ValueError put this lane into a
                # silent 120s retry loop — supervise() reduces
                # non-FeedError failures via database_error(), which
                # keeps only the type name, so the health row read
                # 'ValueError' with the actual message discarded.
                # Preserve it (redacted) through the FeedError path,
                # like OptionStreamError above.
                from .diagnostics import redacted_detail
                raise FeedError(
                    f'Alpaca OPRA {type(error).__name__}: '
                    f'{redacted_detail(str(error), (self.cfg.alpaca_key, self.cfg.alpaca_secret), 300)}'
                ) from None

    def subscription_batch(self,items):
        with self.db.tx() as c:
            for row in items:
                self.db.append(c,'option_subscription','massive',row['symbol'],row['at'],row,
                    identity('option-subscription-v1',row['connection_id'],row['sequence']))

    def option_trade_batch(self,items):
        with self.db.tx() as c:
            for symbol,t,x in items:
                src=x.get('src','unknown') if isinstance(x,dict) else 'unknown'
                key=identity("option_trade",symbol,t,x.get("i"),x.get("q"),x)
                # Large prints used to be mirrored into 'flow' events here;
                # that log had no production reader (audited 2026-10-21) —
                # live flow features read flow_records/state, not events.
                self.db.append(c,"option_trade",src,symbol,t,x,key)

    async def matrix_request(self,path,label):
        # A shared lock spaces request starts across flow, matrices and research.
        async with self.matrix_lock:
            await asyncio.sleep(max(0,self.matrix_next-time.monotonic()))
            self.matrix_next=time.monotonic()+2.6
        data=await self.get("https://api.tradermatrix.pro/api/v1"+path,{"X-API-Key":self.cfg.matrix})
        now=time.time()
        with self.db.tx() as c:
            self.db.append(c,"matrix_raw","tradermatrix",label,now,{"path":path,"data":data},
                key=identity("matrix_raw",day(now),path,data))
        return data,now

    async def matrix(self):
        now=time.time()
        with self.db.tx() as c:
            symbol=matrix_target(self.db,c,self.cfg,now,self.matrix_cursor)
            if symbol:
                job=self.db.get(c,'matrix_job:'+symbol,{})
                self.db.put(c,'matrix_job:'+symbol,{**job,'attempted_at':now})
        if symbol:
            self.matrix_cursor+=1
            try:
                data,received=await self.matrix_request("/gex/"+symbol+"/matrix",symbol)
                result=matrix_summary(data,received)
                if result['symbol']!=symbol:
                    raise FeedError('TraderMatrix returned a different symbol')
            except asyncio.CancelledError:
                raise
            except Exception as error:
                failures=min(8,job.get('failures',0)+1)
                detail=str(error)[:180] if isinstance(error,(FeedError,ValueError)) else type(error).__name__
                with self.db.tx() as c:
                    self.db.put(c,'matrix_job:'+symbol,{'attempted_at':now,'failures':failures,
                        'error':detail,'retry_at':time.time()+min(900,30*2**(failures-1))})
                self.db.health('tradermatrix','partial',symbol+': '+detail+'; other symbols continue')
                return
            with self.db.tx() as c:
                self.db.put(c,'matrix_job:'+symbol,{'attempted_at':now,'succeeded_at':received,'failures':0})
                result['source_progress'] = progress(self.db.get(c,'matrix:'+symbol,{}),result)
                previous=self.db.get(c,'matrix_levels:'+symbol,{})
                known={(r['kind'],r['price']):r.get('known_at',received) for r in previous.get('levels',[])}
                concentrations=[]
                for field in ('gex','vex'):
                    maximum=max((abs(r.get(field) or 0) for r in result['strikes']),default=0)
                    if not maximum: continue
                    for row in result['strikes']:
                        if abs(row.get(field) or 0)>=maximum*.75:
                            kind=field+'_concentration'
                            concentrations.append({'kind':kind,'price':row['strike'],'value':row[field],
                                'known_at':known.get((kind,row['strike']),received)})
                self.db.put(c,'matrix_levels:'+symbol,{'symbol':symbol,'source':'tradermatrix',
                    'source_ts':result['source_ts'],'received':received,'levels':concentrations,
                    **{k:result.get(k) for k in ('cached','vendor_stale','vendor_refresh_seconds','cache_policy')},
                    'method':'Relative concentration within vendor GEX/VEX totals; not a dealer-inventory or direction claim'})
                self.db.put(c,"matrix:"+symbol,result)
                try:
                    from .gamma_flip import compute_flip
                    flip=compute_flip(result.get("strikes") or [],result.get("spot"))
                except Exception:
                    flip={"status":"error","flip":None,"reason":"flip computation failed"}
                self.db.put(c,"gamma_flip:"+symbol,{"symbol":symbol,"source":"tradermatrix",
                    "source_ts":result["source_ts"],"received":received,**flip,
                    "evidence_only":"regime context; never an entry trigger"})
                try:
                    from .gamma_levels import compute_levels
                    levels=compute_levels(result.get("strikes") or [],result.get("spot"))
                except Exception:
                    levels={"status":"error","levels":None,"reason":"levels computation failed"}
                self.db.put(c,"gamma_levels:"+symbol,{"symbol":symbol,"source":"tradermatrix",
                    "source_ts":result["source_ts"],"received":received,**levels})
                if symbol in INDEX_TO_FUTURES:
                    self._store_futures_gamma(c,symbol,result,flip,levels,received)
            log_observation('matrix:'+symbol,result,received)
        now=time.time()
        with self.db.tx() as c:
            core=matrix_health(self.db,c,self.cfg,now)
        ready=all(r['context']['eligible_for_context'] and r['status']!='error' for r in core) and bool(core)
        self.db.health('tradermatrix','available' if ready else 'partial',
            'Core matrices: '+', '.join(r['symbol']+' cache='+r['context']['cache_status']+' live='+r['status'] for r in core)+
            '; flow refreshes independently. Shared request spacing remains 2.6s.',poll_ts=now,core=core)

    def _store_futures_gamma(self,c,index_symbol,result,flip,levels,received):
        """Derive gamma_flip/gamma_levels rows for the future tracking a
        cash index (SPX->ES, NDX->NQ) by shifting the index levels by the
        live futures-minus-index basis from our own bars. TraderMatrix
        sells no futures GEX (NQ/MNQ/MES error out; its "ES" matrix is an
        unrelated ~$70 equity), so without this derivation the futures
        gamma rows never land and the chart stays dark. Best-effort: any
        failure leaves this cycle's index rows as the only writes."""
        try:
            from .gamma_convert import (convert_flip,convert_levels,
                MAX_BASIS_FRACTION,MAX_BAR_AGE_SECONDS)
            from .ict_common import ict_bars
            fut_symbol,alias=INDEX_TO_FUTURES[index_symbol]
            index_spot=result.get("spot")
            if not index_spot:
                return
            bars=ict_bars(self.db,c,alias,limit=5)
            if not bars:
                return
            last=bars[-1]
            futures_spot,bar_ts=last.get("c"),last.get("ts")
            if not futures_spot or not bar_ts:
                return
            if abs(received-bar_ts)>MAX_BAR_AGE_SECONDS:
                return
            basis=futures_spot-index_spot
            if abs(basis)>MAX_BASIS_FRACTION*index_spot:
                return
            label={"converted_from":index_symbol,"basis":round(basis,4),
                "futures_alias":alias,
                "conversion":"cash-index gamma levels shifted by the live futures-minus-index basis (own Databento bars)"}
            if isinstance(flip,dict) and flip.get("status")=="ok":
                self.db.put(c,"gamma_flip:"+fut_symbol,
                    {"symbol":fut_symbol,"source":"tradermatrix",
                     "source_ts":result["source_ts"],"received":received,
                     **convert_flip(flip,basis,futures_spot),**label,
                     "evidence_only":"regime context; never an entry trigger"})
            if isinstance(levels,dict) and levels.get("status")=="ok":
                self.db.put(c,"gamma_levels:"+fut_symbol,
                    {"symbol":fut_symbol,"source":"tradermatrix",
                     "source_ts":result["source_ts"],"received":received,
                     **convert_levels(levels,basis,futures_spot),**label})
        except Exception:
            pass


def select_contracts(contracts,reference,limit):
    """Balance near-money calls and puts; a historical reference only seeds subscriptions."""
    if limit<1: return []
    # If no reference price (stale quote, no bars), fall back to expiry-sorted
    # selection so the stream still gets contracts. Without this, OPRA never
    # subscribes when data is stale (2026-10-13: option_symbols empty).
    if not reference or reference<=0:
        valid=[o for o in contracts if o.get("symbol") and o.get("expiry") and (number(o.get("strike")) or 0)>0
            and o.get("type") in {"call","put"} and number(o.get("multiplier"))==100]
        # Sort by expiry only, take balanced calls/puts
        calls=sorted((o for o in valid if o["type"]=="call"),key=lambda o:o["expiry"])
        puts=sorted((o for o in valid if o["type"]=="put"),key=lambda o:o["expiry"])
        chosen=[]
        for i in range(max(len(calls),len(puts))):
            for side in (calls,puts):
                if i<len(side): chosen.append(side[i])
                if len(chosen)>=limit: return chosen
        return chosen
    valid=[o for o in contracts if o.get("symbol") and o.get("expiry") and (number(o.get("strike")) or 0)>0
        and o.get("type") in {"call","put"} and number(o.get("multiplier"))==100]
    calls=sorted((o for o in valid if o["type"]=="call"),key=lambda o:(o["expiry"],abs(o["strike"]-reference)))
    puts=sorted((o for o in valid if o["type"]=="put"),key=lambda o:(o["expiry"],abs(o["strike"]-reference)))
    chosen=[]
    for i in range(max(len(calls),len(puts))):
        for side in (calls,puts):
            if i<len(side): chosen.append(side[i])
            if len(chosen)>=limit: return chosen
    return chosen
