"""Fetch or replay terminal tape for exactly the ten settled accepted NO terms."""
import argparse
import csv
import hashlib
import json
import math
import time
from datetime import datetime, timezone
from decimal import Decimal as D
from pathlib import Path

from research.edge_forward.mention_accepted_pair import dec, obj, save, sha, table, ts, utc

ROOT = Path(__file__).resolve().parents[2]
PREVIOUS = ROOT / "research/results/edge-forward/mention-accepted-pair"
OUT = ROOT / "research/results/edge-forward/mention-accepted-pair-terminal"
RAW = ROOT / "data/raw/edge-forward-mention-pair-terminal"
PROTOCOL = Path(__file__).with_name("mention_accepted_pair_terminal_protocol.md")
LOCK = "737208879bcdd58aeb6b78298d766aacb664bcbf197f7bef05a7283d5e1a268c"
ROSTER = {
    "KXEARNINGSMENTIONAZO-26DEC08": ("USED", "TAXR", "IEEP", "HEAD", "FX"),
    "KXEARNINGSMENTIONTOL-26DEC08": ("TARI", "LUMB", "LAND", "FLOR", "CUST"),
}
TICKERS = {f"{e}-{term}" for e, terms in ROSTER.items() for term in terms}
ZERO = D(0)
ONE = D(1)


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def acquire():
    import httpx
    from research.edge_search_120.pacing import before_public_get

    if (OUT/"receipt.json.gz").exists():
        raise ValueError("Terminal public receipt already pinned; run the offline replay.")
    RAW.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    b = obj(PREVIOUS/"inputs.json.gz")
    c = obj(PREVIOUS/"followthrough.json.gz")
    assert {t for t, pair in c["records"].items() if pair["no"]["payout"] is not None} == TICKERS
    refs = {}
    base = "https://external-api.kalshi.com/trade-api/v2"
    client = httpx.Client(base_url=base, timeout=25)

    def get(route, **params):
        k = digest(json.dumps([route,params],sort_keys=True).encode())
        path = RAW / (k+".json.gz")
        if not path.exists():
            for n in range(5):
                before_public_get()
                start = now()
                try:
                    resp = client.get(route, params=params)
                    if resp.status_code==429 or 500<=resp.status_code<600:
                        if n<4:
                            time.sleep(2**n)
                            continue
                    resp.raise_for_status()
                    end = now()
                    rec = dict(route=route,params=params,requested=start,received=end,base=base,
                               date=resp.headers.get("Date"),status=resp.status_code,body=resp.json())
                    save(path,rec)
                    break
                except httpx.TransportError:
                    if n==4:
                        raise
                    time.sleep(2**n)
        rec = obj(path)
        assert rec["status"]==200 and rec["route"]==route and rec["params"]==params
        refs[k]=rec
        return k,rec["body"]

    def pages(route,field,**params):
        page_keys=[]; rows=[]; seen=set()
        while True:
            key,page=get(route,**params)
            page_keys.append(key)
            rows.extend(page[field])
            cursor=page.get("cursor")
            if not cursor:
                return page_keys,rows
            if cursor in seen:
                raise ValueError(f"Repeated {route} cursor")
            seen.add(cursor)
            params["cursor"]=cursor

    started=now()
    cutkey,cut=get("/historical/cutoff")
    trade_cut=ts(cut["trades_created_ts"])
    market_cut=ts(cut["market_settled_ts"])
    by_ticker={}; fee_keys={}
    auxiliary,_=pages("/events/fee_changes","event_fee_changes",limit=1000)
    for event in sorted(ROSTER):
        s=event.split("-")[0]
        info,_=get("/series/"+s)
        history,_=pages("/series/fee_changes","series_fee_change_arr",series_ticker=s,show_historical="true")
        fee_keys[event]=dict(current=info,history=history[0],history_pages=history,overrides=auxiliary)
    grade_at={x["ticker"]:ts(x["settlement_observed"]) for x in csv.DictReader((PREVIOUS/"terms.csv").open()) if x["vintage"]=="C" and x["yes_settlement"]}
    for ticker in sorted(TICKERS):
        route="/markets/" if grade_at[ticker]>=market_cut else "/historical/markets/"
        mk,body=get(route+ticker)
        market=body["market"]
        assert market["ticker"]==ticker and market["event_ticker"] in ROSTER
        settled=ts(market["settlement_ts"])
        assert (settled>=market_cut) == (route=="/markets/")
        row=b["records"][ticker]; prior=row["b_tape"]
        start=min(row["b"]["placed"],row["mirror"]["placed"])-3600
        end=max(ts(market["close_time"]),prior["end"])
        keys=[]
        for r,lo,hi in (("/historical/trades",start,min(trade_cut,end)),
                        ("/markets/trades",max(start,trade_cut),end)):
            if lo<hi:
                pg,_=pages(r,"trades",ticker=ticker,min_ts=math.floor(lo)-1,max_ts=math.ceil(hi)+1,limit=1000)
                keys.extend(pg)
        by_ticker[ticker]=dict(market=mk,trades=keys,requested_from=start,requested_through=end)
        print("complete",ticker,len(keys),flush=True)
    client.close()
    previous={p.name:sha(p) for p in sorted(PREVIOUS.iterdir()) if p.is_file()}
    save(OUT/"receipt.json.gz",dict(protocol=LOCK,started=started,completed=now(),
        source_prior_hashes=previous,cutoff=cutkey,markets=by_ticker,fees=fee_keys,responses=refs))


def canonical(trade, ticker):
    assert trade["ticker"] == ticker and trade.get("trade_id")
    side = trade.get("taker_outcome_side") or trade.get("taker_side")
    assert side in {"yes","no"} and trade.get("taker_side") in (None,side)
    assert trade.get("taker_book_side") in (None,{"yes":"bid","no":"ask"}[side])
    assert isinstance(trade["is_block_trade"],bool)
    entry = dict(id=trade["trade_id"], ts=ts(trade["created_time"]),
                 size=dec(trade["count_fp"]),block=trade["is_block_trade"],side=side,
                 yes=100*dec(trade["yes_price_dollars"]),no=100*dec(trade["no_price_dollars"]))
    assert entry["size"].is_finite() and entry["size"]>0
    assert 0<=entry["yes"]<=100 and 0<=entry["no"]<=100 and entry["yes"]+entry["no"]==100
    return entry


def scan(trades, side, bid, placement, close):
    opposite = "yes" if side=="no" else "no"
    volume = ZERO
    full = None
    proof = []
    for p in trades:
        if not placement+2 < p["ts"] < close:
            continue
        if p["block"] or p["side"] != opposite or p[side]>=bid:
            continue
        volume += p["size"]
        if full is None:
            proof.append(p["id"])
            if volume>=ONE:
                full = p
    return volume, full, proof


def close_score():
    # The scorer and raw receipt replay make no network calls.
    from decimal import ROUND_CEILING
    assert sha(PROTOCOL)==LOCK
    d=obj(OUT/"receipt.json.gz")
    assert d["protocol"]==LOCK and set(d["markets"])==TICKERS
    for filename,digest_ref in d["source_prior_hashes"].items():
        assert sha(PREVIOUS/filename)==digest_ref, f"Earlier file changed: {filename}"
    b=obj(PREVIOUS/"inputs.json.gz")["records"]
    c=obj(PREVIOUS/"followthrough.json.gz")["records"]
    prior={r["ticker"]:r for r in csv.DictReader((PREVIOUS/"terms.csv").open()) if r["vintage"]=="C" and r["yes_settlement"]}
    assert set(prior)==TICKERS
    refs=d["responses"]
    bodies={k:r["body"] for k,r in refs.items()}
    cut=bodies[d["cutoff"]]
    records=[]
    fees=[]
    manifest=[]
    for k,ref in refs.items():
        assert k==digest(json.dumps([ref["route"],ref["params"]],sort_keys=True).encode())
        manifest.append(dict(cache_key=k,route=ref["route"],params=ref["params"],received=ref["received"],
            http_date=ref["date"],http_status=ref["status"],body_sha256=digest(json.dumps(ref["body"],sort_keys=True).encode())))
    for event,terms in ROSTER.items():
        f=d["fees"][event]
        current=bodies[f["current"]]["series"]
        history_keys=f.get("history_pages",[f["history"]])
        assert not bodies[history_keys[-1]].get("cursor")
        changes=[r for k in history_keys for r in bodies[k]["series_fee_change_arr"]]
        overrides=[x for k in f["overrides"] for x in bodies[k]["event_fee_changes"] if x["event_ticker"]==event]
        assert not bodies[f["overrides"][-1]].get("cursor")
        assert current["ticker"]==event.split("-")[0]
        fees.append(dict(event=event,fee_type=current["fee_type"],fee_multiplier=current["fee_multiplier"],
                   changes=changes,overrides=overrides,source_keys=f))

        def fee_at(when,bid):
            past=[r for r in changes if ts(r["scheduled_ts"])<=when]
            if changes and not past:
                raise ValueError("No usable dated series fee")
            row=max(past,key=lambda r:ts(r["scheduled_ts"])) if past else current
            kind,mult=row["fee_type"],dec(row["fee_multiplier"])
            eligible=[r for r in overrides if ts(r["scheduled_ts"])<=when]
            if eligible:
                chosen=max(eligible,key=lambda r:ts(r["scheduled_ts"]))
                kind=chosen.get("fee_type_override") or kind
                if chosen.get("fee_multiplier_override") is not None:
                    mult=dec(chosen["fee_multiplier_override"])
            if kind=="quadratic":
                return ZERO
            if kind!="quadratic_with_maker_fees":
                raise ValueError(f"Unknown fee type {kind}")
            p=bid/100
            charge=D(".0175")*mult*p*(1-p)
            return ((p+charge).quantize(D(".0001"),rounding=ROUND_CEILING)-p)*100

        for term in terms:
            ticker=f"{event}-{term}"
            mr=d["markets"][ticker]
            market=bodies[mr["market"]]["market"]
            assert market["market_type"]=="binary" and market["status"] in ("finalized","settled")
            close=ts(market["close_time"])
            settled=ts(market["settlement_ts"])
            assert close<=settled<ts(d["completed"])
            assert (settled>=ts(cut["market_settled_ts"])) == refs[mr["market"]]["route"].startswith("/markets/")
            payout=100*dec(market["settlement_value_dollars"])
            leg=c[ticker]
            assert payout==100*dec(leg["yes"]["payout"])==100-100*dec(leg["no"]["payout"])
            assert leg["no"]["acked"] and not leg["yes"]["acked"]
            observed={}; fetched_count=0; last_route=None; previous_cursor=""
            for k in mr["trades"]:
                rr=refs[k]; body=rr["body"]
                assert rr["params"]["ticker"]==ticker
                if last_route!=rr["route"]:
                    assert not previous_cursor
                    last_route=rr["route"]
                assert rr["params"].get("cursor","")==previous_cursor
                previous_cursor=body.get("cursor") or ""
                for raw in body["trades"]:
                    tr=canonical(raw,ticker)
                    fetched_count+=1
                    if tr["id"] in observed:
                        assert observed[tr["id"]]==tr
                    observed[tr["id"]]=tr
            assert not previous_cursor
            tape=sorted(observed.values(),key=lambda p:(p["ts"],p["id"]))
            before=b[ticker]["b_tape"]
            expected={p["id"]:{**p,"yes":dec(p["yes"]),"no":dec(p["no"]),"size":dec(p["size"])} for p in before["trades"]}
            common={p["id"]:p for p in tape if before["start"]<=p["ts"]<=before["end"]}
            assert common==expected, f"Public correction or mismatch on {ticker}: {set(common)^set(expected)}"
            placed={s:leg[s]["placed"] for s in ("yes","no")}
            bids={s:dec(leg[s]["price"]) for s in ("yes","no")}
            no_size,no_print,no_ids=scan(tape,"no",bids["no"],placed["no"],close)
            yes_size,yes_print,yes_ids=scan(tape,"yes",bids["yes"],placed["yes"],close)
            assert set(no_ids).isdisjoint(yes_ids)
            if prior[ticker]["strict_yes"]=="1":
                assert yes_print and prior[ticker]["strict_yes_first"]==utc(yes_print["ts"])
                assert prior[ticker]["yes_proof_ids"].split()==yes_ids
            if prior[ticker]["strict_no"]=="1":
                assert no_print and prior[ticker]["strict_no_first"]==utc(no_print["ts"])
                assert prior[ticker]["no_proof_ids"].split()==no_ids
            fill=int(bool(yes_print)); q=dec(leg["no"]["live"]["filled"])
            assert q==1 and leg["no"]["live"]["exchange_status"]=="executed"
            actual_cost=100*dec(leg["no"]["live"]["cost"]); actual_fee=100*dec(leg["no"]["live"]["fees"])
            assert actual_cost==bids["no"]*q
            no_net=q*(100-payout)-actual_cost-actual_fee
            assert abs(no_net-100*dec(leg["no"]["live"]["pnl"]))<D(".000001")
            y_fee=fee_at(yes_print["ts"],bids["yes"]) if fill else ZERO
            y_cost=fill*bids["yes"]; ypay=fill*payout
            y_net=ypay-y_cost-y_fee; pair=no_net+y_net
            cuts=[ts(r["scheduled_ts"]) for r in changes+overrides]
            for side in ("yes","no"):
                times=[placed[side]+2, math.nextafter(close,-math.inf)]+[t for t in cuts if placed[side]+2<t<close]
                assert all(fee_at(t,bids[side])==fee_at(t,bids[side]+1)==0 for t in times), \
                    "Nonzero fee regime requires a true-partial and adverse-execution fee audit"
            gain=payout-bids["yes"]
            rowsrc=prior[ticker]
            records.append(dict(event=event,rank=rowsrc["rank"],ticker=ticker,bid_sum=bids["no"]+bids["yes"],
                actual_no_bid=bids["no"],yes_bid=bids["yes"],no_arrival=utc(placed["no"]+2),yes_arrival=utc(placed["yes"]+2),
                close_utc=market["close_time"],settlement_utc=market["settlement_ts"],market_status=market["status"],
                yes_settlement=payout,received_prints=fetched_count,unique_prints=len(tape),repeated_ids=fetched_count-len(tape),
                prefix_ids=len(common),prefix_corrections=0,at_close=sum(p["ts"]==close for p in tape),
                in_window=sum(placed["no"]+2 < p["ts"] < close for p in tape),no_strict_lots=no_size,
                no_strict_id=no_print["id"] if no_print else None,no_strict_fill=int(bool(no_print)),yes_strict_lots=yes_size,
                yes_strict_id=yes_print["id"] if yes_print else None,yes_proof_ids=" ".join(yes_ids),
                yes_strict_when=utc(yes_print["ts"]) if yes_print else None,previous_yes=int(rowsrc["strict_yes"]),yes_fill=fill,
                actual_no_qty=q,actual_no_cost=actual_cost,actual_no_fee=actual_fee,actual_no_payout=q*(100-payout),actual_no_net=no_net,
                yes_cost=y_cost,yes_fee=y_fee,yes_payout=ypay,yes_net=y_net,total_cost=actual_cost+actual_fee+y_cost+y_fee,
                total_payout=q*(100-payout)+ypay,pair_net=pair,pair_1c_worse=pair-q-fill,
                true_yes_low=no_net+min(ZERO,gain),true_yes_high=no_net+max(ZERO,gain)))
    table(OUT/"terms.csv",records)
    keys=("actual_no_qty","actual_no_cost","actual_no_fee","actual_no_payout","actual_no_net",
          "previous_yes","yes_fill","yes_cost","yes_fee","yes_payout","yes_net","total_cost",
          "total_payout","pair_net","pair_1c_worse","true_yes_low","true_yes_high","received_prints",
          "unique_prints","repeated_ids","prefix_ids","prefix_corrections","at_close","in_window","no_strict_fill")
    def subtotal(rows):
        return {k:sum((x[k] for x in rows),ZERO) for k in keys}
    events=[dict(event=e,accepted=len(terms),**subtotal([r for r in records if r["event"]==e])) for e,terms in ROSTER.items()]
    table(OUT/"events.csv",events)
    total=subtotal(records)
    best=max(events,key=lambda e:e["pair_net"])
    n_events=len(events)
    summary=dict(received_from=d["started"],received_through=d["completed"],eligible_events=n_events,
        accepted_terms=len(records),settlement_dates=len({r["settlement_utc"][:10] for r in records}),requests=len(refs),
        terminal_market_receipts=len(records),cutoff=cut,dated_fees=fees,totals=total,
        net_per_event=total["pair_net"]/n_events,net_per_event_1c=total["pair_1c_worse"]/n_events,
        return_pct=100*total["pair_net"]/total["total_cost"],best_event_removed=best["event"],
        after_best_per_event=(total["pair_net"]-best["pair_net"])/(n_events-1),
        adverse_after_best_per_event=(total["pair_1c_worse"]-best["pair_1c_worse"])/(n_events-1))
    save(OUT/"summary.json",summary)
    save(OUT/"source-manifest.json",dict(protocol_sha256=LOCK,receipt_sha256=sha(OUT/"receipt.json.gz"),
        prior_files=d["source_prior_hashes"],requests=manifest))
    print(json.dumps(summary,default=str,indent=2))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--acquire",action="store_true",help="Fetch the scoped cohort once; existing result is immutable")
    args=p.parse_args()
    assert sha(PROTOCOL)==LOCK
    if args.acquire:
        acquire()
    close_score()
