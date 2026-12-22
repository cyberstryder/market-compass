"""Continuous, paper-only cross-source setup detection.

Trade candidates require an explicit price trigger and invalidation. Exposure,
flow and vendor screeners remain attributed evidence, never probability claims.
"""
import time
from collections import defaultdict
from sqlalchemy import select
from .market import levels, fresh, day, number, session, dedup
from .futures import research_session, future_levels, futures_session, risk_day, prior_rth, active_selection
from .store import identity
from .instruments import future_root
from .alert_format import alert_context
from .research import FEEDS, catalog
from .vendor_freshness import confirmation, context_check
from .flow_recovery import freshness as flow_freshness
from .futures_variants import observe_bar

VERSION='compass-scanner-v2'
# Entry tolerance band, in ATR14 units, shared by both entry gates:
# (a) the pending-option selection retry — a pending proceeds to
# contract selection while the underlying mid is within this band of
# the signal price; (b) the trigger-time geometry block in scan()
# ('Price moved too far from the observed trigger', which also keeps
# its 4-tick floor). Both widened 0.5 -> 0.75 by Josh's decisions on
# 2026-11-14, each after its own counterfactual replay:
# (a) Fri 2026-11-13's 832 tolerance-final pendings: 65% would have
# proceeded at 0.75, median entry drift 0.61 ATR ~ 0.049% of price,
# zero invalidation crossings (files/odte-entry-tolerance-
# counterfactual-2026-11-14.md).
# (b) Week of Nov 9-13: 6,228 trigger-blocked items; at 0.75, 26.3%
# of the blocked would actually have triggered after cooldown and
# invalidation tests (+14.5% on the week's triggers), with a known
# 2.1% of new triggers firing already past invalidation — accepted
# knowingly (files/odte-trigger-tolerance-counterfactual-2026-11-14.md).
ENTRY_TOLERANCE_ATR=0.75


def ema(values, period):
    if not values:
        return []
    result=[values[0]]
    alpha=2/(period+1)
    for value in values[1:]:
        result.append(result[-1]+alpha*(value-result[-1]))
    return result


def bars_from_window(window):
    return [{'id':int(row[0]),'ts':row[0],
             'payload':dict(zip(('o','h','l','c','v'),row[1:6])) |
                       ({'vw':row[6]} if len(row)>6 and row[6] is not None else {})}
            for row in window]


def features(symbol, rows, now, previous=None,coverage=None):
    rows=dedup(rows,now)
    if len(rows)<30:
        return {'symbol':symbol,'status':'warming_up','asof':rows[-1]['ts']+60 if rows else None,'reason':'At least 30 completed minute bars required'}
    if rows[-1]['ts']-rows[-30]['ts']!=29*60:
        return {'symbol':symbol,'status':'warming_up','asof':rows[-1]['ts']+60,
            'reason':'Thirty consecutive completed minutes required; historical gaps cannot stand in for recent price structure'}
    future='@' in symbol
    context=future_levels(rows,now,coverage,symbol) if future else levels(rows,now)
    if previous and previous.get('day')==context.get('day') and previous.get('prior_complete') and not context.get('prior_complete'):
        context.update({key:previous[key] for key in ('prior_high','prior_low','prior_close','prior_complete') if key in previous})
    latest=rows[-1]
    if not 0<=now-latest['ts']-60<=90 or rows[-2]['ts']+60!=latest['ts']:
        return {'symbol':symbol,'status':'stale','asof':latest['ts']+60,'reason':'No consecutive fresh completed bars'}
    closes=[r['payload']['c'] for r in rows[-120:]]
    e9,e21=ema(closes,9),ema(closes,21)
    lookback=rows[-21:-1]
    average=sum(r['payload']['v'] for r in lookback)/20
    groups=defaultdict(list)
    for row in rows:
        groups[int(row['ts']//900)*900].append(row)
    higher=[]
    for start, group in sorted(groups.items()):
        if start+900<=now and {r['ts'] for r in group}==set(range(start,start+900,60)):
            higher.append(group[-1]['payload']['c'])
    ht=ema(higher[-60:],21)
    bias=(1 if higher[-1]>ht[-1] and ht[-1]>ht[-2] else -1 if higher[-1]<ht[-1] and ht[-1]<ht[-2] else 0) if len(ht)>=21 else None
    volume=latest['payload']['v']
    prior5=rows[-6:-1]
    prior5_high=max(r['payload']['h'] for r in prior5)
    prior5_low=min(r['payload']['l'] for r in prior5)
    return {**context,'symbol':symbol,'status':'ready','asof':latest['ts']+60,
        'bar':latest['payload'],'previous_bar':rows[-2]['payload'],'bar_start':latest['ts'],
        'ema9':e9[-1],'ema21':e21[-1],'ema21_previous':e21[-2],
        'htf15_bias':bias,'htf15_completed_bars':len(ht),
        'prior5_high':prior5_high, 'prior5_low':prior5_low,
        'prior5_range_atr':(prior5_high-prior5_low)/context['atr14'] if context.get('atr14') else None,
        'rvol20':volume/average if average>0 else None,
        'rvol_method':'Current minute volume / preceding 20 observed minute volumes',
        'high20':max(r['payload']['h'] for r in lookback),
        'low20':min(r['payload']['l'] for r in lookback),
        'high5':max(r['payload']['h'] for r in rows[-5:]),
        'low5':min(r['payload']['l'] for r in rows[-5:])}


def session_open(symbol,now):
    if '@' in symbol:
        return futures_session(now,symbol)['entry_open']
    hours=session(day(now))
    return bool(hours and hours[0]<=now<hours[1]-1800)


def evaluation_session_open(symbol,now):
    if '@' in symbol:
        return research_session(now,symbol)['entry_open']
    hours=session(day(now))
    return bool(hours and hours[0]<=now<hours[1]-60)


def make_candidate(symbol,rule,side,price,stop,clock,reason,evidence=None):
    if not all(number(v) is not None and v>0 for v in (price,stop)):
        return None
    distance=price-stop if side=='long' else stop-price
    if distance<=0:
        return None
    return {'id':identity(VERSION,symbol,rule,side,clock),'symbol':symbol,'side':side,
        'strategy':VERSION+':'+rule,'rule':rule,'signal_time':clock,'signal_price':price,
        'invalidation':stop,'stop_distance':distance,'track':'intraday',
        'reason':reason,'evidence':evidence or [],'rule_version':VERSION}


def technical_candidates(f,arms,now,tick, research=False, orb_enabled=True):
    """Only completed-bar patterns; arms are durable and session-specific."""
    result=[]
    arms=dict(arms)
    if f.get('status')!='ready' or not 0<=now-f.get('asof',0)<=90 or not f.get('atr14') or not (evaluation_session_open(f['symbol'],now) if research else session_open(f['symbol'],now)):
        return result,arms
    b,p=f['bar'],f['previous_bar']
    price,clock=b['c'],f['asof']
    atr=f['atr14']
    if arms.get('session')!=f.get('session_open'):
        arms={'session':f.get('session_open')}

    def add(rule,side,stop,reason,evidence=None):
        candidate=make_candidate(f['symbol'],rule,side,price,stop,clock,reason,evidence)
        if candidate:
            result.append(candidate)

    if orb_enabled and f.get('or_complete'):
        for side,level in (('long',f['or_high']),('short',f['or_low'])):
            key='orb_'+side
            armed=arms.get(key)
            outside=price>level if side=='long' else price<level
            if armed and (not outside or clock-armed['at']>1800):
                arms.pop(key,None)
                armed=None
            if armed and clock>armed['at']:
                touched=b['l']<=level+tick if side=='long' else b['h']>=level-tick
                if touched and outside:
                    add('orb_retest',side,min(b['l'],level)-tick if side=='long' else max(b['h'],level)+tick,
                        'Opening-range breakout followed by a later retest and close outside',
                        [{'source':'price','kind':'opening_range','level':level,'source_ts':clock}])
                    arms.pop(key,None)
            crossed=p['c']<=level<price if side=='long' else p['c']>=level>price
            if crossed:
                arms[key]={'at':clock,'level':level}

    references=[]
    if f.get('prior_complete'):
        references.extend((('prior_high',f.get('prior_high'),'short'),('prior_low',f.get('prior_low'),'long')))
    if f.get('range_name','RTH')=='RTH':
        references.extend((('overnight_high',f.get('overnight_high'),'short'),('overnight_low',f.get('overnight_low'),'long')))
    for name,level,side in references:
        if not level:
            continue
        swept=b['l']<level-tick and price>level and price>p['h'] if side=='long' else b['h']>level+tick and price<level and price<p['l']
        if swept:
            add('session_sweep_reclaim',side,b['l']-tick if side=='long' else b['h']+tick,
                name.replace('_',' ')+' swept, reclaimed, and prior-bar structure broken',
                [{'source':'price','kind':name,'level':level,'source_ts':clock}])

    vwap=f.get('vwap')
    if vwap:
        up=price>vwap and f['ema9']>f['ema21']>f['ema21_previous'] and f['htf15_bias']==1
        down=price<vwap and f['ema9']<f['ema21']<f['ema21_previous'] and f['htf15_bias']==-1
        near=abs(p['l']-f['ema21'])<=atr*.35 or p['l']<=vwap<=p['h']
        if up and near and price>p['h'] and price>f['ema9']:
            add('trend_pullback','long',min(p['l'],b['l'])-tick,
                'EMA/VWAP pullback reclaimed with a higher close and aligned completed 15-minute bias')
        near=abs(p['h']-f['ema21'])<=atr*.35 or p['l']<=vwap<=p['h']
        if down and near and price<p['l'] and price<f['ema9']:
            add('trend_pullback','short',max(p['h'],b['h'])+tick,
                'EMA/VWAP pullback rejected with a lower close and aligned completed 15-minute bias')
    if (f.get('rvol20') or 0)>=1.5 and clock>=f.get('session_open',clock)+1800:
        if price>f['high20'] and f['htf15_bias']==1:
            add('volume_breakout','long',max(b['l']-tick,price-1.5*atr),
                '20-minute high broken on at least 1.5x recent minute volume; 15-minute bias agrees')
        elif price<f['low20'] and f['htf15_bias']==-1:
            add('volume_breakout','short',min(b['h']+tick,price+1.5*atr),
                '20-minute low broken on at least 1.5x recent minute volume; 15-minute bias agrees')
    # Breakdown detector (2026-10-14, Arya MU pattern): intraday level break
    # with volume confirmation. Catches breakdowns after a key swing low/high
    # breaks (e.g. MU $938 break on 2026-10-14, -4.1% day). Compass missed it
    # because the scanner only looked for gaps/spikes, not level breaks.
    # Rules:
    # - PUT: price closes below recent swing low, price below VWAP, volume >=1.2x
    # - CALL: price closes above recent swing high, price above VWAP, volume >=1.2x
    # - Stop: above broken low (PUT) / below broken high (CALL)
    # - Target: 2R from entry (scanner paper exits at +50%/-50% anyway)
    if f.get('vwap') and (f.get('rvol20') or 0) >= 1.2:
        # Recent swing low/high from last 20 bars (excluding current bar)
        # Use low20/high20 as proxy for swing levels (they're the 20-bar extremes)
        swing_low = f.get('low20')
        swing_high = f.get('high20')
        vwap = f.get('vwap')
        # PUT: breakdown below swing low, price below VWAP
        if swing_low and price < swing_low and p['c'] >= swing_low and price < vwap:
            # Confirmed break: previous close was above swing low, now below
            # Stop: above the broken level (swing low + buffer)
            stop = swing_low + atr * 0.5
            add('level_breakdown', 'short', stop,
                'Intraday swing low broken on volume; price below VWAP; breakdown confirmed',
                [{'source': 'price', 'kind': 'swing_low_break', 'level': swing_low, 'source_ts': clock},
                 {'source': 'price', 'kind': 'vwap', 'level': vwap, 'source_ts': clock}])
        # CALL: breakout above swing high, price above VWAP
        elif swing_high and price > swing_high and p['c'] <= swing_high and price > vwap:
            stop = swing_high - atr * 0.5
            add('level_breakdown', 'long', stop,
                'Intraday swing high broken on volume; price above VWAP; breakout confirmed',
                [{'source': 'price', 'kind': 'swing_high_break', 'level': swing_high, 'source_ts': clock},
                 {'source': 'price', 'kind': 'vwap', 'level': vwap, 'source_ts': clock}])
    return result,arms


def exposure_candidates(f,apex,now,tick,diag=None):
    # diag (observability only — F4 candidate census, 2026-11-03): when a
    # dict is passed it records the input state — 'absent' (no input row),
    # 'ineligible' (row present but a head gate rejects it: features not
    # usable, vendor-stale flag, or outside its context/freshness window),
    # 'present' (every head gate passed; a candidate then depends only on
    # the level cross). No gate or threshold changes with diag attached.
    if diag is not None:
        diag['state']='ineligible' if apex else 'absent'
    if not apex or f.get('status')!='ready' or not 0<=now-f.get('asof',0)<=90 or not f.get('atr14') or apex.get('vendor_stale'):
        return []
    stamp=apex.get('source_ts')
    if not (context_check(apex,now)['eligible_for_context'] if apex.get('cache_policy') else confirmation(apex,now,600,600)['eligible_for_live_confirmation']):
        return []
    if diag is not None:
        diag['state']='present'
    b,p=f['bar'],f['previous_bar']
    result=[]
    for level in apex.get('levels',[]):
        if level['kind']=='apex' and (level.get('score') or 0)<70:
            continue
        # A newly moving/recomputed level cannot manufacture a historical cross.
        if level.get('known_at',apex['received'])>f['bar_start']:
            continue
        price=level['price']
        long=p['c']<=price<b['c']
        short=p['c']>=price>b['c']
        if not (long or short):
            continue
        side='long' if long else 'short'
        stop=min(price,b['l'])-tick if long else max(price,b['h'])+tick
        item=make_candidate(f['symbol'],'exposure_level_break',side,b['c'],stop,f['asof'],
            'Completed price close crossed a previously observed '+level['kind'].replace('_',' ')+' level',
            [{'source':'tradermatrix','kind':level['kind'],'level':price,'score':level.get('score'),'source_ts':stamp}])
        if item:
            result.append(item)
    return result


def flow_candidate(f,row,q,now,tick):
    stamp=row.get('source_ts')
    if f.get('status')!='ready' or not 0<=now-f.get('asof',0)<=90 or not f.get('atr14') or stamp is None or not 0<=now-stamp<=120:
        return None
    if not fresh(q,now) or q['ts']<stamp or (row.get('premium') or 0)<100000 or (row.get('score') or 0)<85:
        return None
    sentiment=str(row.get('sentiment','')).lower()
    side='long' if sentiment=='bullish' else 'short' if sentiment=='bearish' else None
    if not side or not f.get('vwap'):
        return None
    price=(q['bid']+q['ask'])/2
    if side=='long':
        passed=price>f['high5']+tick and price>f['vwap'] and f['ema9']>f['ema21']
        stop=max(f['bar']['l']-tick,price-f['atr14']*1.5)
    else:
        passed=price<f['low5']-tick and price<f['vwap'] and f['ema9']<f['ema21']
        stop=min(f['bar']['h']+tick,price+f['atr14']*1.5)
    if not passed:
        return None
    item=make_candidate(f['symbol'],'flow_price_breakout',side,price,stop,max(stamp,f['asof']),
        'Fresh high-score vendor flow plus a live price break of the last five completed minutes',
        [{'source':'tradermatrix','kind':'unusual_flow','vendor_id':row.get('vendor_id'),
          'premium':row['premium'],'score':row['score'],'sentiment':row.get('sentiment'),
          'classification':row.get('classification'),'source_ts':stamp}])
    if item:
        item['id']=identity(VERSION,f['symbol'],'flow_price_breakout',row.get('vendor_id'))
        item['confirmation']='Live quote trigger following completed-bar context'
    return item


def freshness_block_evidence(quote,signal_time,now):
    """Recording detail for the trigger-time freshness gate (2026-10-31).

    Returns None when the gate passes; otherwise the quote the gate
    consulted and which sub-condition failed. Recording only: the gate's
    own expression in Scanner.scan is unchanged and remains the decision.
    When a quote both predates the signal bar's close and is stale, the
    predates subreason is recorded (the stamp failure is the more specific
    structural cause); quote_fresh and quote_age_s are always recorded so
    any other split remains derivable from the payload.
    """
    if quote and quote.get('ts') is not None and fresh(quote,now) \
            and quote['ts']>=signal_time:
        return None
    if not quote or quote.get('ts') is None:
        subreason='no_quote'
    elif quote['ts']<signal_time:
        subreason='quote_predates_signal_bar_close'
    else:
        subreason='quote_too_old'
    return {'blocked_subreason':subreason,
        'signal_bar_close_ts':signal_time,
        'quote_ts':quote.get('ts') if quote else None,
        'quote_age_s':now-quote['ts'] if quote and quote.get('ts') is not None else None,
        'quote_fresh':bool(quote) and fresh(quote,now),
        'trigger_quote':({k:quote.get(k) for k in
            ('bid','ask','bid_size','ask_size','ts','source')} if quote else None)}


def trigger_quote_evidence(quote,signal_time,now,max_age):
    """Decision-time stamp for the trigger gate (Stage 1, 2026-11-01):
    the consulted quote's bid/ask/ts/source, its age at the decision,
    and the bound applied — attached to EVERY grouped item, blocked or
    not, so the newly-passing population is measurable too. The old
    gate's verdict (freshness_block_evidence, unchanged) rides along
    as legacy_block wherever computable, so the 2026-10-31 sub-cause
    calibration series stays derivable after the standard changed."""
    return {'bid':quote.get('bid') if quote else None,
        'ask':quote.get('ask') if quote else None,
        'ts':quote.get('ts') if quote else None,
        'source':quote.get('source') if quote else None,
        'age_s':now-quote['ts'] if quote and quote.get('ts') is not None else None,
        'max_age_s':max_age,
        'legacy_block':freshness_block_evidence(quote,signal_time,now)}


def context_evidence(f,flow,apex,quotes,features_by_symbol,now):
    evidence=[{'source':'price','kind':'structure','source_ts':f.get('asof'),
        'vwap':f.get('vwap'),'ema9':f.get('ema9'),'ema21':f.get('ema21'),
        'rvol20':f.get('rvol20'),'htf15_bias':f.get('htf15_bias')}]
    symbol=f['symbol']
    root=future_root(symbol)
    pair={'MGC':('GC','MGC'),'GC':('GC','MGC'),'SIL':('SI','SIL'),'SI':('SI','SIL'),
          'MCL':('CL','MCL'),'CL':('CL','MCL')}.get(root)
    peers=[] if pair else list(('QQQ','SPY') if root not in ('MES','ES','YM','MYM') else ('SPY','QQQ'))
    families=(('NQ','MNQ'),('ES','MES'))+((('YM','MYM'),) if root in ('YM','MYM') else ())
    for roots in ((pair,) if pair else families):
        matches=[key for key in features_by_symbol if '@' in key and future_root(key) in roots]
        if matches:
            ordered=sorted(matches,key=lambda key:(key.startswith('M'),key))
            peers.extend(ordered if pair else ordered[:1])
    for peer in peers:
        other=features_by_symbol.get(peer)
        quote=quotes.get(peer)
        if peer==symbol or not other or other.get('status')!='ready' or not 0<=now-other.get('asof',0)<=90 or not fresh(quote,now):
            continue
        evidence.append({'source':quote.get('source','market_data'),'kind':'cross_market','symbol':peer,
            'source_ts':other.get('asof'),'quote_ts':quote['ts'],
            'htf15_bias':other.get('htf15_bias'),'above_vwap':other.get('price',0)>(other.get('vwap') or float('inf'))})
    recent=[r for r in flow if r.get('symbol')==symbol and r.get('source_ts') is not None and 0<=now-r['source_ts']<=120]
    for row in recent[:3]:
        evidence.append({'source':'tradermatrix','kind':'unusual_flow','source_ts':row['source_ts'],
            'premium':row.get('premium'),'score':row.get('score'),'sentiment':row.get('sentiment'),
            'vendor_id':row.get('vendor_id')})
    if apex and (context_check(apex,now)['eligible_for_context'] if apex.get('cache_policy') else confirmation(apex,now,600,600)['eligible_for_live_confirmation']):
        evidence.append({'source':'tradermatrix','kind':'apex_context','source_ts':apex['source_ts'], 'freshness':context_check(apex,now),
            'levels':apex.get('levels',[])[:8]})
    return evidence


class Scanner:
    def __init__(self,db,cfg):
        self.db,self.cfg=db,cfg

    def scan(self,c,now,engine):
        db,cfg=self.db,self.cfg
        quotes={key[6:]:value for key,value in db.prefix(c,'quote:').items()}
        latest=db.prefix(c,'latestbar:')
        facts={key[17:]:value for key,value in db.prefix(c,'scanner_features:').items()}
        flow_summary=db.get(c,'matrix:unusual_activity',{})
        flow_check=flow_freshness(flow_summary,now) if flow_summary else None
        flow=flow_summary.get('rows',[]) if flow_check and flow_check['eligible_for_live_confirmation'] else []
        apexes={key[5:]:value for key,value in db.prefix(c,'apex:').items()}
        concentrations={key[14:]:value for key,value in db.prefix(c,'matrix_levels:').items()}
        selected={item['raw_symbol'] for item in active_selection(db,c,cfg,now)}
        wanted=set(cfg.watch_symbols)|{symbol for symbol in quotes if '@' in symbol and symbol.split('@')[0] in selected}
        changed=[]
        for symbol in sorted(wanted):
            if not evaluation_session_open(symbol,now):
                continue
            last=latest.get('latestbar:'+symbol)
            if last is None or last==db.get(c,'scanner_cursor:'+symbol):
                continue
            rows=bars_from_window(db.get(c,'bar_window:'+symbol,[]))
            if not rows:
                rows=db.recent(c,'bar',symbol,limit=1800)
            coverage=db.get(c,'historycoverage:'+symbol+':'+prior_rth(risk_day(now))[0]) if '@' in symbol else None
            f=features(symbol,rows,now,facts.get(symbol),coverage)
            facts[symbol]=f
            db.put(c,'scanner_features:'+symbol,f)
            db.put(c,'scanner_cursor:'+symbol,last)
            if cfg.setup_study and engine.specification(symbol)['asset'] == 'future':
                observe_bar(db,c,symbol,f,now)
            changed.append(symbol)
        # Suppression census (2026-10-27): a symbol whose features never
        # reach 'ready' produces no candidates and, before this record,
        # left no trace anywhere — Oct 23 ran zero trials on every asset
        # and the cause was unprovable after the fact. Keep a per-day
        # census of non-ready states so a silent zero day is diagnosable.
        unready={symbol:facts[symbol] for symbol in changed
                 if facts[symbol].get('status')!='ready'}
        if unready:
            census_key='scanner:suppression:'+day(now)
            census=db.get(c,census_key,{'day':day(now),'symbols':{}})
            for symbol,f in unready.items():
                row=census['symbols'].get(symbol)
                if row is None:
                    census['symbols'][symbol]={'status':f.get('status'),
                        'reason':f.get('reason'),'first_at':now,'last_at':now,'scans':1}
                else:
                    row.update(status=f.get('status'),reason=f.get('reason'),
                        last_at=now,scans=row.get('scans',0)+1)
            census['updated_at']=now
            by_status={}
            for row in census['symbols'].values():
                by_status[row['status']]=by_status.get(row['status'],0)+1
            census['by_status']=by_status
            db.put(c,census_key,census)
        candidates=[]
        exposure_obs={}
        for symbol in changed:
            f=facts[symbol]
            tick=engine.specification(symbol)['tick']
            items,arms=technical_candidates(f,db.get(c,'scanner_arms:'+symbol,{}),now,tick,research=True,orb_enabled=cfg.orb_setups)
            db.put(c,'scanner_arms:'+symbol,arms)
            candidates.extend(items)
            if f.get('status')=='ready' and evaluation_session_open(symbol,now):
                obs={'present':False,'ineligible':False,'candidates':0}
                for source_rows in (apexes.get(symbol),concentrations.get(symbol)):
                    diag={}
                    generated=exposure_candidates(f,source_rows,now,tick,diag)
                    candidates.extend(generated)
                    obs['candidates']+=len(generated)
                    obs['present']=obs['present'] or diag.get('state')=='present'
                    obs['ineligible']=obs['ineligible'] or diag.get('state')=='ineligible'
                exposure_obs[symbol]=obs
        flow_candidates=0
        for row in flow:
            symbol=row.get('symbol')
            if symbol not in wanted or not evaluation_session_open(symbol,now) or symbol not in facts:
                continue
            item=flow_candidate(facts[symbol],row,quotes.get(symbol),now,engine.specification(symbol)['tick'])
            if item:
                candidates.append(item)
                flow_candidates+=1
            # Interesting recent flow prioritizes refresh even before a price trigger.
            if row.get('source_ts') is not None and 0<=now-row['source_ts']<=120 and (row.get('score') or 0)>=85:
                db.put(c,'focus:'+symbol,{'symbol':symbol,'priority':80,'at':now,'reason':'Recent unusual flow'})
        # Candidate census (F4, 2026-11-03): a per-session record of
        # candidates generated per family, written every scan — including
        # scans that generate nothing — so a zero day for any family is a
        # recorded zero, not an absence. For the two vendor-input families
        # it also folds the input state: exposure counts symbol-scans by
        # whether the family's input was present (head gates passed) but
        # no candidate completed, vs absent/ineligible; flow counts scans
        # the same way against the summary's freshness eligibility. This
        # census is the unvalidatable-families registration's clock-start
        # evidence; it changes no gate and no candidate.
        census_key='scanner:census:'+day(now)
        census=db.get(c,census_key,{'day':day(now),'scans':0,'candidates':{},
            'exposure_level_break':{'symbol_scans':0,'candidate_symbols':0,
                'input_present_no_candidate':0,'input_absent_or_ineligible':0},
            'flow_price_breakout':{'scans':0,'candidate_scans':0,
                'input_present_no_candidate':0,'input_absent_or_ineligible':0}})
        census['scans']+=1
        census['updated_at']=now
        for item in candidates:
            census['candidates'][item['rule']]=census['candidates'].get(item['rule'],0)+1
        exposure_census=census['exposure_level_break']
        for obs in exposure_obs.values():
            exposure_census['symbol_scans']+=1
            if obs['candidates']:
                exposure_census['candidate_symbols']+=1
            elif obs['present']:
                exposure_census['input_present_no_candidate']+=1
            else:
                exposure_census['input_absent_or_ineligible']+=1
        flow_census=census['flow_price_breakout']
        flow_census['scans']+=1
        if flow_candidates:
            flow_census['candidate_scans']+=1
        elif flow_check and flow_check['eligible_for_live_confirmation'] and flow:
            flow_census['input_present_no_candidate']+=1
        else:
            flow_census['input_absent_or_ineligible']+=1
        db.put(c,census_key,census)
        grouped={}
        for item in candidates:
            group=(item['symbol'],item['side'])
            if group not in grouped:
                grouped[group]=item|{'matched_rules':[item['rule']],'candidate_ids':[item['id']]}
            else:
                grouped[group]['matched_rules'].append(item['rule'])
                grouped[group]['candidate_ids'].append(item['id'])
                grouped[group]['evidence']+=item['evidence']
        candidate_map={item['id']:dict(item) for item in candidates}
        for item in grouped.values():
            symbol=item['symbol']
            if db.get(c,'scanner_seen:'+item['id']):
                continue
            for candidate_id in item['candidate_ids']:
                db.put(c,'scanner_seen:'+candidate_id,{'at':now})
            f=facts[symbol]
            item.update(decided_at=now,expires_at=now+120,
                evidence=item['evidence']+context_evidence(f,flow,apexes.get(symbol),quotes,facts,now),
                context=f,mode='SIMULATED',status='triggered')
            matches=db.get(c,'research_matches:'+symbol,{})
            for match in sorted(matches.values(),key=lambda row:row.get('received',0),reverse=True)[:5]:
                if now-match.get('received',0)>3600:
                    continue
                stamp=match.get('source_ts')
                item['evidence'].append({'source':'tradermatrix','kind':'vendor_research_match',
                    'label':match['label'],'source_ts':stamp,'received':match['received'],
                    'usage':'dated_context' if confirmation(match,now,600,600)['eligible_for_live_confirmation'] else 'context_only_not_current_confirmation'})
            for evidence in item['evidence']:
                if evidence.get('kind')=='cross_market':
                    bias=evidence.get('htf15_bias')
                    evidence['agreement']='unknown' if bias in (None,0) else 'aligned' if bias==(1 if item['side']=='long' else -1) else 'conflicting'
            db.put(c,'focus:'+symbol,{'symbol':symbol,'priority':100,'at':now,'reason':item['rule']})
            cool=db.get(c,'scanner_cooldown:'+symbol+':'+item['side'],0)
            quote=quotes.get(symbol)
            # Decision-time freshness standard (Stage 1, 2026-11-01,
            # Josh's directive): a quote is actionable if its age at
            # the moment of THIS decision is within the configured
            # bound (default 60s — the standard the booking layer
            # already prices this book on; entry_check notes 0DTE
            # quotes routinely go 15-60s without an update). The old
            # trigger-time stamp geometry (fresh within 5s AND stamped
            # at/after the signal bar's close) killed ~95% of all
            # scanner items Oct 26-30, including quotes 1s old, because
            # a quote stamped during the signal bar could never satisfy
            # it. Freshness checking is NOT removed: a quote older than
            # the bound, or structurally invalid (fresh() still demands
            # 0 < bid < ask with nonzero sizes), blocks exactly as
            # before, and the 09ba9da sub-cause fields are still spread
            # onto blocked items so Monday's calibration series does
            # not break.
            trigger_bound=getattr(cfg,'scanner_trigger_quote_max_age',60)
            item['quote_evidence']=trigger_quote_evidence(
                quote,item['signal_time'],now,trigger_bound)
            blocked=not fresh(quote,now,trigger_bound)
            if blocked:
                item.update(status='blocked',blocked_reason='Fresh quote at decision required',
                    **(freshness_block_evidence(quote,item['signal_time'],now) or {}))
            elif abs((quote['bid']+quote['ask'])/2-item['signal_price'])>max(f['atr14']*ENTRY_TOLERANCE_ATR,engine.specification(symbol)['tick']*4):
                item.update(status='blocked',blocked_reason='Price moved too far from the observed trigger')
            elif now-cool<600:
                item.update(status='watch',blocked_reason='Same-direction alert cooldown; evidence recorded')
            # Evaluate every distinct rule before alert cooldown or paper gates.
            # Invalid/missing quote evidence remains an explicit excluded trial.
            for candidate_id in item['candidate_ids']:
                trial_signal={**candidate_map[candidate_id],'context':f}
                trial_id=engine.observe_setup(c,trial_signal,now,
                    alerted=item['status']=='triggered',primary=candidate_id==item['id'])
                if candidate_id==item['id']:
                    item['setup_trial_id']=trial_id
                    from .setup_study import trials
                    item['research_status']=c.execute(select(trials.c.status).where(trials.c.id==trial_id)).scalar_one_or_none() if trial_id else 'unavailable'
            if item['status']=='triggered':
                db.put(c,'scanner_cooldown:'+symbol+':'+item['side'],now)
                # Preserve price invalidation even if the executable quote moved.
                spec=engine.specification(symbol)
                entry=(quote['ask']+spec['tick'] if item['side']=='long' else max(spec['tick'],quote['bid']-spec['tick']))
                item['stop_distance']=abs(entry-item['invalidation'])
                item['entry']=entry
                item['stop']=item['invalidation']
                item['target']=entry+(1 if item['side']=='long' else -1)*item['stop_distance']*2
                if (item['side']=='long' and entry<=item['stop']) or (item['side']=='short' and entry>=item['stop']):
                    item.update(status='blocked',blocked_reason='Trigger already invalidated')
                else:
                    engine.ideas.queue(c,item,now)
                    if cfg.scanner_paper and cfg.paper_trading:
                        signal={k:v for k,v in item.items() if k not in ('entry','stop','target')}
                        if cfg.stock_paper_trades:
                            filled=engine.enter(c,signal,now,quiet=True)
                            item['paper_status']='entered' if filled else 'risk_or_position_blocked'
                        else:
                            item['paper_status']='stock_entries_disabled'
                        if symbol in cfg.watch_symbols:
                            db.put(c,'pending_options:'+item['id'],{'signal':signal,'created_at':now,'expires_at':item['expires_at'],'status':'waiting'})
                    else:
                        item['paper_status']='paper_trading_off'
                    db.append(c,'alert','scanner',symbol,now,{**item,'status':'setup_triggered'},'setup:'+item['id'])
            current=db.get(c,'opportunity:'+symbol+':'+item['side'],{})
            if not (current.get('status')=='triggered' and now<current.get('expires_at',0) and item['status'] in ('watch','blocked')):
                db.put(c,'opportunity:'+symbol+':'+item['side'],item)
            db.append(c,'opportunity','scanner',symbol,now,item,item['id'])
        self.manage_opportunities(c,quotes,now)
        self.retry_options(c,quotes,now,engine)
        db.put(c,'scanner:status',{'at':now,'mode':'SIMULATED','watch_symbols':len(cfg.watch_symbols),
            'paper_enabled':cfg.scanner_paper and cfg.paper_trading,
            'features_ready':sum(f.get('status')=='ready' and 0<=now-f.get('asof',0)<=90 for f in facts.values()),
            'last_updated_symbols':len(changed),'rules_version':VERSION,
            'rules':(['orb_retest'] if cfg.orb_setups else [])+['session_sweep_reclaim','trend_pullback','volume_breakout','exposure_level_break','flow_price_breakout'],
            'prop_account_rules':'Not configured: simulated risk limits do not model a prop-firm drawdown floor',
            # Flow-input observability (F2, 2026-11-03; suppression-census
            # pattern): the scan-time state of the matrix:unusual_activity
            # summary the flow family consumes, so a zero-candidate day is
            # attributable — stale summary, ineligible freshness, empty
            # rows, or a live summary whose conjunction never completed.
            # Event age and retrieval age are separate clocks by design.
            'flow_input':{'summary_present':bool(flow_summary),
                'summary_day':flow_summary.get('day'),
                'summary_status':flow_summary.get('status'),
                'collection_status':flow_summary.get('collection_status'),
                'rows':len(flow_summary.get('rows',[])) if flow_summary else 0,
                'vendor_total':flow_summary.get('total'),
                'latest_event_ts':flow_summary.get('source_ts'),
                'latest_event_age_seconds':(now-flow_summary['source_ts']) if flow_summary.get('source_ts') is not None else None,
                'retrieved_at':flow_summary.get('received'),
                'retrieval_age_seconds':(now-flow_summary['received']) if flow_summary.get('received') is not None else None,
                'freshness_status':flow_check['status'] if flow_check else None,
                'eligible_for_live_confirmation':bool(flow_check and flow_check['eligible_for_live_confirmation']),
                'candidates_this_scan':flow_candidates}})

    def retry_options(self,c,quotes,now,engine):
        scan_started_at=now
        # Selection freshness alignment (2026-11-03): this retry loop
        # judged the underlying quote with fresh()'s 5-second default
        # while the book's decision-time standard is the configured
        # trigger bound (SCANNER_TRIGGER_QUOTE_MAX_AGE, default 60s;
        # fresh() itself carries the -30s skew tolerance). On
        # 2026-11-02, 99.7% of 'Fresh underlying quote required' waits
        # were quotes aged 5-60s -- fresh by the book's own standard.
        # Same constant as the trigger gate, so the label now means
        # the same thing at both layers. (Monday's read attributes
        # zero selection deaths to this alone; it is friction and
        # mislabeling, fixed for honest diagnostics.)
        quote_bound=getattr(self.cfg,'scanner_trigger_quote_max_age',60)
        # Waiting set via Store.waiting_pending_rows (server-side
        # status filter; 2026-11-04 cleanup). This loop previously
        # prefix()-hauled both pending prefixes in full and skipped
        # every non-'waiting' row on sight, so the accumulated
        # terminal population (~10^5 rows, never pruned) crossed the
        # wire on every scan for nothing. Full payloads still return
        # -- this loop is the lifecycle writer and re-puts what it
        # transitions -- but only for rows it can act on.
        pending_rows=self.db.waiting_pending_rows(c)
        for key,pending in pending_rows.items():
            if pending.get('status')!='waiting':
                continue
            if not self.cfg.paper_trading and not pending.get('research_only',False):
                pending.update(status='paused',reason='Paper benchmark paused; independent research selection is separate',updated_at=now)
                self.db.put(c,key,pending)
                continue
            signal=pending['signal']
            research_only=pending.get('research_only',False)
            symbol=signal['symbol']
            if not research_only:
                # Unified booking path (2026-11-01, respec section 7.3):
                # scanner-family signals book ONLY through the research
                # selection -> option_setup_new publication ->
                # zero_dte_paper._open_scanner chain, where the single
                # G1-G4 gate set lives. This path previously booked
                # scanner signals a second time via engine.enter (Oct 26
                # evidence: 11 non-seated trades, -$585.30, while the
                # scorecard showed zero — the split governed only the
                # other consumer; the 2026-10-27 seat gate here narrowed
                # but did not close the double path). The research
                # pending row for the same signal (created by
                # observe_setup) owns it now. Producers with no scanner
                # family book as before.
                from . import scanner_shadow
                family=scanner_shadow.alert_family(signal)
                if family is not None:
                    pending.update(status='routed_to_book_path',
                        reason=f'Scanner cell {family} x {symbol}: bookings run through the unified alert-consumer path (zero_dte_paper), not engine.enter',
                        updated_at=now)
                    self.db.put(c,key,pending)
                    continue
            # Live retries may run seconds after the scan began. Read the current
            # underlying, then sample the same live clock used by entry_check.
            # Explicit-time replay/tests keep their supplied snapshot and clock.
            quote=self.db.get(c,'quote:'+symbol) if engine.clock else quotes.get(symbol)
            now=engine.clock() if engine.clock else scan_started_at
            reason=None
            if now>=pending['expires_at'] or not (evaluation_session_open(symbol,now) if research_only else session_open(symbol,now)):
                reason='Option selection window ended without an eligible same-day contract and fresh quote' if research_only else 'Option selection window ended without an eligible same-day contract, fresh quote and available risk'
            elif fresh(quote,now,quote_bound):
                crossed=quote['bid']<=signal['invalidation'] if signal['side']=='long' else quote['ask']>=signal['invalidation']
                if crossed:
                    reason='Underlying setup invalidated before an option could be selected'
            if reason:
                pending.update(status='expired',reason=reason,updated_at=now)
                self.db.put(c,key,pending)
                self.append_selection_diagnostic(c,key,pending,pending.get('last_selection'),now,
                    final=True,expiry_reason=reason)
                if not research_only: engine.alert(c,symbol,{**alert_context(signal),'status':'options_skipped','reason':reason,'parent_signal':signal['id']},'pending-option-expired:'+signal['id'])
            elif fresh(quote,now,quote_bound) and abs((quote['bid']+quote['ask'])/2-signal['signal_price'])<=signal.get('context',{}).get('atr14',float('inf'))*ENTRY_TOLERANCE_ATR:
                audit={'scan_started_at':scan_started_at,'underlying_checked_at':now}
                selected=engine.options(c,signal,now,quiet=True,diagnostics=audit,pending_expires_at=pending.get('expires_at'),**({'research_only':True} if research_only else {}))
                if selected:
                    pending.update(status='observed' if research_only else 'entered',updated_at=now)
                if research_only:
                    # Success-path recording (2026-12-22, funnel-silence
                    # diagnosis): research audits were the one outcome
                    # never mirrored to events -- a successful selection
                    # lived only in this state row, which no API serves,
                    # so the records could not distinguish 'no eligible
                    # selection occurred' from 'selection occurred but
                    # notify_eligible was false' from 'study.start
                    # excluded it'. Mirror every research audit through
                    # the same save/append path as non-research pendings
                    # (its signature/5s dedupe bounds the volume), and
                    # on selection emit the terminal 'observed' event
                    # unconditionally: the transition must persist even
                    # when the audit signature matches the prior attempt.
                    self.save_option_diagnostic(c,key,pending,audit,now,quote)
                    if selected:
                        pending.update(last_selection=audit,updated_at=now)
                        self.db.put(c,key,pending)
                        self.append_selection_diagnostic(c,key,pending,audit,now,
                            final=True,terminal_status='observed')
                else:
                    self.save_option_diagnostic(c,key,pending,audit,now,quote)
            else:
                reason='Fresh underlying quote required' if not fresh(quote,now,quote_bound) else 'Underlying moved beyond entry tolerance'
                self.save_option_diagnostic(c,key,pending,dict(version='0dte-selection-v2',at=now,
                    scan_started_at=scan_started_at,underlying_checked_at=now,
                    status='waiting',reason=reason,rejections=[],checked_contracts=0),now,quote)

    def save_option_diagnostic(self,c,key,pending,audit,now,quote=None):
        # Freeze the exact quote used by retry_options and the contemporaneous
        # risk context. A later dashboard quote/risk balance cannot explain an
        # earlier rejection, and a future-at-check quote is not a stale quote.
        audit['underlying_evidence']={
            'checked_at':now,
            'quote':{k:quote.get(k) for k in ('ts','bid','ask','bid_size','ask_size','source','collection_version')} if quote else None,
            'age_seconds':now-quote['ts'] if quote and quote.get('ts') is not None else None,
            # Recorded under the same 60s decision-time standard the
            # retry decision used (2026-11-03 alignment), so the
            # funnel record agrees with the decision it describes.
            'fresh':fresh(quote,now,getattr(self.cfg,'scanner_trigger_quote_max_age',60)),
            'basis':'Exact scanner retry quote at saved attempt time; not a later source lookup'}
        if not pending.get('research_only') and self.cfg.paper_trading:
            from .paper_risk import account
            risk=account(self.db,c,now,'option')
            audit['risk_context']={**risk,'day':risk_day(now),
                'basis':'Contemporaneous 0DTE paper account; selection may stop at an earlier gate'}
        previous=pending.get('last_selection',{})
        def signature(row):
            return (row.get('status'),row.get('reason'),[(r['symbol'],r['reason']) for r in row.get('rejections',[])])
        # Preserve changed reasons immediately; bound repeated identical state writes.
        if signature(audit)!=signature(previous) or now-previous.get('at',0)>=5:
            pending.update(last_selection=audit,updated_at=now)
            self.db.put(c,key,pending)
            self.append_selection_diagnostic(c,key,pending,audit,now)

    def append_selection_diagnostic(self,c,key,pending,audit,now,final=False,expiry_reason=None,terminal_status=None):
        # Recording only (2026-10-31): mirror the selection audit into the
        # events table so a selection-window death is attributable through
        # /api/admin/events-export (kind+symbol) instead of living only in
        # pending state rows no API serves. The state-row write in
        # save_option_diagnostic stays exactly as it was; this emission is
        # additional and feeds back into no decision.
        # funnel-recording-v2 (2026-12-22): the payload also carries the
        # eligibility inputs and outcome the success path consults --
        # notify_eligible (read off the pending's signal, exactly what
        # Engine.options reads), the study trial id, whether the
        # option_setup_new publication append happened (recorded in the
        # audit at the append site), and terminal_status ('observed'
        # when a research pending leaves the waiting set via selection).
        signal=pending.get('signal') or {}
        audit=audit or {}
        payload={'version':'funnel-recording-v2','pending_key':key,
            'signal_id':signal.get('id'),'strategy':signal.get('strategy'),
            'research_only':bool(pending.get('research_only')),
            'notify_eligible':bool(signal.get('notify_eligible')),
            'final':final,'expiry_reason':expiry_reason,
            'terminal_status':terminal_status,
            'setup_trial_id':audit.get('setup_trial_id'),
            'published':bool(audit.get('published')),
            'audit_at':audit.get('at'),'audit_status':audit.get('status'),
            'audit_reason':audit.get('reason'),
            'chain_age_seconds':audit.get('chain_age_seconds'),
            'chain_source':audit.get('chain_source'),
            'chain_refresh_requested':audit.get('refresh_requested'),
            'eligible_contracts':audit.get('eligible_contracts'),
            'checked_contracts':audit.get('checked_contracts'),
            'selected_contract':audit.get('selected_contract'),
            # 2026-11-12: the values behind each rejection ride along
            # (premium on every row; quote capture age for pinned
            # freshness judgments; spread / range20 / ask-spot ratio
            # for the book gates) -- all scalars, payload stays
            # compact. Before this the trim dropped exactly the
            # fields the G1-distance question needed.
            'rejections':[{k:r.get(k) for k in
                ('symbol','reason','quote_age_seconds','quote_source','checked_at',
                 'premium','spread','quote_capture_age_seconds','range20',
                 'ask_spot_ratio')}
                for r in audit.get('rejections',[])],
            'underlying_evidence':audit.get('underlying_evidence')}
        self.db.append(c,'option_selection_diagnostic','scanner',signal.get('symbol'),now,payload)

    def manage_opportunities(self,c,quotes,now):
        for key,item in self.db.prefix(c,'opportunity:').items():
            if item.get('status') not in ('triggered','watch','blocked'):
                continue
            q=quotes.get(item['symbol'])
            invalid=False
            if fresh(q,now):
                invalid=q['bid']<=item['invalidation'] if item['side']=='long' else q['ask']>=item['invalidation']
            status='invalidated' if invalid else 'expired' if now>=item['expires_at'] else None
            if status:
                item={**item,'status':status,'updated_at':now}
                self.db.put(c,key,item)
                self.db.append(c,'opportunity_update','scanner',item['symbol'],now,item,identity(item['id'],status))
                if status=='invalidated' and item.get('entry'):
                    self.db.append(c,'alert','scanner',item['symbol'],now,
                        {**alert_context(item),'status':'setup_invalidated',
                         'reason':'Underlying invalidation reached; see the independent setup record for its measured outcome',
                         'setup_id':item['id']},identity('invalidated',item['id']))


def snapshot(db,c,cfg,now):
    opportunities=sorted(db.prefix(c,'opportunity:').values(),key=lambda r:r['decided_at'],reverse=True)
    active=[]
    for row in opportunities:
        item={k:v for k,v in row.items() if k!='context'}
        if now>=item['expires_at'] and item['status'] in ('watch','blocked','triggered'):
            item['status']='expired'
        item['age']=now-item['decided_at']
        active.append(item)
    return {'status':db.get(c,'scanner:status',{'mode':'SIMULATED','watch_symbols':len(cfg.watch_symbols),'at':None}),
        'census':db.get(c,'scanner:census:'+day(now),{'day':day(now),'scans':0,'candidates':{},
            'exposure_level_break':{'symbol_scans':0,'candidate_symbols':0,
                'input_present_no_candidate':0,'input_absent_or_ineligible':0},
            'flow_price_breakout':{'scans':0,'candidate_scans':0,
                'input_present_no_candidate':0,'input_absent_or_ineligible':0}}),
        'watchlist':list(cfg.watch_symbols),'opportunities':active[:100],
        'feeds':catalog(db,c,cfg,now),
        'focus':focus_for_display(db,c,now),
        'limits':{'price_quote_max_age_seconds':getattr(cfg,'scanner_trigger_quote_max_age',60),'completed_bar_max_age_seconds':90,
            'unusual_flow_max_age_seconds':120,'apex_max_age_seconds':600,
            'entry_window_seconds':120,'same_direction_cooldown_seconds':600},
        'coverage_note':'Live price scanning covers the configured watchlist. Vendor analytics refresh on independent schedules; missing or undated inputs cannot trigger exposure/flow trades.'}


def focus_for_display(db,c,now):
    return sorted((value for value in db.prefix(c,'focus:').values() if now-value.get('at',0)<=600),
        key=lambda row:(row.get('priority',0),row.get('at',0)),reverse=True)[:30]


def research_candidates(f,arms,now,tick,orb_enabled=True):
    return technical_candidates(f,arms,now,tick,research=True,orb_enabled=orb_enabled)
