"""Offline reconstruction of the actual NO / hypothetical YES accepted-order cohort."""
import argparse
import csv
import gzip
import hashlib
import json
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal as D
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "research/results/edge-forward/mention-accepted-pair"
RESULT = ROOT / "research/results"
A = RESULT / "edge-forward/mentions-audit"
B = RESULT / "edge-search-120/mention_live_execution"
EXT = RESULT / "edge-search-120/original_extension"
CLOSE = RESULT / "edge-search-120/original_closeout/closing-receipt.json.gz"
PROTOCOL = Path(__file__).with_name("mention_accepted_pair_protocol.md")
LOCK = "6c4e5ede8781bbbabeff45aee05db0651dd8e3885de34ff2db995daa9714e648"
SSD = "2026-12-07T23:46:17+00:00"
LATER = "2026-12-08T02:08:34.552413+00:00"
OBSERVATIONS = ("A", "B", "C")
ZERO = D(0)
ONE = D(1)


def dec(x):
    return D(str(x))


def ts(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def utc(x):
    if x is None:
        return None
    return datetime.fromtimestamp(x, timezone.utc).isoformat()


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def obj(path):
    raw = gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes()
    return json.loads(raw)


def save(path, value):
    raw = (json.dumps(value, sort_keys=True, indent=2, default=str) + "\n").encode()
    path.write_bytes(gzip.compress(raw, mtime=0) if path.suffix == ".gz" else raw)


def table(path, rows):
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def prep():
    sources = [A/"orders.json.gz", A/"tape.json.gz", A/"fees.json", A/"requests.json.gz",
               B/"orders.json.gz", B/"tape.json.gz", B/"orders.csv", B/"source_reconciliation.json",
               B/"verification.json", B/"requests.json.gz", EXT/"new_mention_placements.json", CLOSE]
    hashes = {str(p.relative_to(ROOT)): sha(p) for p in sources}
    a_rows = obj(A/"orders.json.gz")
    a_no = {x["ticker"]: x for x in a_rows if x["live"]}
    a_yes = {x["ticker"]: x for x in a_rows if x["ticker"] in a_no and x["side"] == "yes"}
    a_tape = obj(A/"tape.json.gz")
    b_no = {x["ticker"]:x for x in obj(B/"orders.json.gz")}
    b_tape = obj(B/"tape.json.gz")
    grading = {x["ticker"]: x for x in csv.DictReader((B/"orders.csv").open())}
    ranks = obj(B/"source_reconciliation.json")["accepted_rank"]
    later = {x["ticker"]: x for rows in obj(EXT/"new_mention_placements.json")["events"].values() for x in rows}
    close = obj(CLOSE)
    assert set(a_no) == {t for t,x in b_no.items() if x["snapshot_group"] == "original"}
    assert set(a_no).isdisjoint(later) and set(a_no)|set(later) == set(b_no)
    assert set(grading) == set(b_tape) == set(b_no) and len(b_no) == 32
    selected = {}
    for t,x in b_no.items():
        initial = a_no.get(t)
        extra = later.get(t)
        if initial:
            assert initial["capped"] and initial["cap_rank"] == ranks[t]
            assert a_yes[t]["polled"] == initial["polled"] and a_tape[t]["status"] == "complete"
            mirror = {"price":a_yes[t]["price"], "placed":a_yes[t]["placed"]}
            at = a_tape[t]
            pts = []
            for p in at["trades"]:
                side = p.get("taker_outcome_side") or p.get("taker_side")
                assert side in ("yes", "no") and p["is_block_trade"] is not None
                assert not (p.get("taker_outcome_side") and p.get("taker_side") and p["taker_side"] != side)
                pts.append(dict(id=p["trade_id"], ts=ts(p["created_time"]), side=side, block=p["is_block_trade"],
                                size=p["count_fp"], no=str(100*dec(p["no_price_dollars"])), yes=str(100*dec(p["yes_price_dollars"]))))
            a_public = dict(start=ts(at["start"]), end=ts(at["end"]), trades=pts)
        else:
            assert extra["rank"] == ranks[t] and extra["placed"] == x["placed"] and extra["no"] == x["price"]
            mirror = {"price":extra["yes"], "placed":extra["mirror_placed"]}
            a_public = None
        assert close["markets"][x["event"]][t]["settlement_ts"] is None
        selected[t] = dict(a=initial, b=x, mirror=mirror, a_tape=a_public, b_tape=b_tape[t], rank=ranks[t],
                           receipt={k:grading[t][k] for k in ("account_read_status","broker_refresh_receipt_utc",
                                          "passed_frozen_filter","strict_full_support","strict_unit_before_last_visible_fill_log")})
    fees = obj(A/"fees.json")
    fee_data = {}
    requests = obj(A/"requests.json.gz")["sources"].values()
    for series in {x["event"].split("-")[0] for x in b_no.values()}:
        if series not in fees:
            continue
        evidence = []
        for rr in requests:
            if (rr["path"] == "/series/"+series or (rr["path"] == "/series/fee_changes" and rr["params"].get("series_ticker") == series)
                    or rr["path"] == "/events/fee_changes"):
                f = ROOT/rr["file"]
                assert sha(f) == rr["file_sha256"]
                evidence.append(dict(source=rr["file"], sha256=sha(f), received_by=utc(f.stat().st_mtime)))
        assert len(evidence) == 3
        fee_data[series] = dict(terms=fees[series], sources=evidence, applicable_event_changes=[r for r in fees["overrides"] if r.get("event_ticker") in {x["event"] for x in b_no.values() if x["event"].startswith(series+"-")}])
    info = dict(protocol_sha256=LOCK, source_sha256=hashes, later_unsettled_receipt=utc(close["completed"]),
                fee_series=fee_data, records=selected)
    save(OUT/"inputs.json.gz",info)


def strict(group, side, bid, start, end):
    seen, proof = {}, []
    opposite = {"no":"yes", "yes":"no"}[side]
    quantity = ZERO
    receipt = None
    for p in sorted(group, key=lambda x:(x["ts"],x["id"])):
        if p["id"] in seen:
            assert p == seen[p["id"]]
            continue
        seen[p["id"]] = p
        if not (start < p["ts"] <= end):
            continue
        assert p["side"] in ("yes","no") and isinstance(p["block"],bool)
        assert dec(p["no"]) + dec(p["yes"]) == 100 and dec(p["size"]) > 0
        if p["block"] or p["side"] != opposite or dec(p[side]) >= bid:
            continue
        quantity += dec(p["size"])
        if receipt is None:
            proof.append(p["id"])
            if quantity >= ONE:
                receipt = p["ts"]
    return quantity, receipt, proof


def fee_class(info, event, at):
    series = event.split("-")[0]
    f = info["fee_series"].get(series)
    if not f or at is None:
        return None
    latest = min(ts(r["received_by"]) for r in f["sources"])
    if (at <= latest and f["terms"]["fee_type"] == "quadratic" and
            not f["terms"]["changes"] and not f["applicable_event_changes"]):
        return ZERO
    return None


def exact_total(rows, key):
    values = [x[key] for x in rows]
    if values and all(x is not None for x in values):
        return sum(values, ZERO)
    return None


def score():
    assert sha(PROTOCOL) == LOCK
    info, c, log = [obj(OUT/f) for f in ("inputs.json.gz","followthrough.json.gz","account-log.json.gz")]
    assert info["protocol_sha256"] == LOCK and set(c["records"]) == set(info["records"])
    assert c["cohort_source_sha256"] == info["source_sha256"][str((B/"orders.json.gz").relative_to(ROOT))]
    by_log = defaultdict(list)
    for l in log["rows"]:
        f = l["text"].split()
        ticker = f[1] if f[0] == "settle" else f[2]
        assert ticker in info["records"] and ts(l["at"]) <= ts(c["read_completed"])
        by_log[ticker].append(l)
    rows = []
    for t, item in sorted(info["records"].items()):
        x, m, latest = item["b"], item["mirror"], c["records"][t]
        event, bid, ybid = x["event"], dec(x["price"]), dec(m["price"])
        assert 1 <= item["rank"] <= 5 and 20 <= x["yes_mid"] <= 80
        assert latest["no"]["acked"] and not latest["yes"]["acked"]
        assert latest["yes"]["price"] == m["price"] and latest["yes"]["placed"] == m["placed"]
        assert latest["no"]["price"] == x["price"] and latest["no"]["placed"] == x["placed"]
        logs = by_log[t]
        acks = [l for l in logs if l["text"].startswith("LIVE order ")]
        assert len(acks) == 1 and ts(acks[0]["at"]) == x["ack_second"] and x["placed"]-1 <= x["ack_second"] < x["placed"]+1
        grades = [l for l in logs if l["text"].startswith("settle ")]
        for vintage in OBSERVATIONS:
            order = {"A":item["a"], "B":x, "C":latest["no"]}[vintage]
            if order is None:
                continue
            tape = item["a_tape"] if vintage=="A" else item["b_tape"]
            end = min(order["polled"],tape["end"]) if vintage != "C" else tape["end"]
            assert tape["start"] <= min(m["placed"],x["placed"])+2
            assert end < ts(info["later_unsettled_receipt"])
            q, cost, actual_fee = (dec(order["live"][k])*scale for k,scale in (("filled",1),("cost",100),("fees",100)))
            actual_cash = cost+actual_fee
            assert order["live"]["count"]==1 and 0 <= q <= 1 and cost == q*bid
            no_lots, no_first, no_ids = strict(tape["trades"], "no", bid, x["placed"]+2, end)
            y_lots, y_first, y_ids = strict(tape["trades"], "yes", ybid, m["placed"]+2, end)
            assert set(no_ids).isdisjoint(y_ids)
            if vintage=="B":
                assert (no_first is not None) == (item["receipt"]["strict_full_support"]=="True")
            no_proxy, y_proxy = int(no_first is not None), int(y_first is not None)
            full = q == 1
            y_fee = fee_class(info,event,y_first) if y_proxy else None
            nc = no_proxy*bid
            ypay = no_net = pair_prefix = low = high = proxy_low = proxy_high = delta_asof_net = b_actual_net = b_proxy_net = None
            if vintage == "C" and order["payout"] is not None:
                assert len(grades)==1
                ypay = 100*dec(latest["yes"]["payout"])
                assert dec(grades[0]["text"].split()[-1])*100 == ypay
                assert ypay + 100*dec(order["payout"]) == 100
                no_net = q*(100-ypay)-actual_cash
                assert abs(no_net-100*dec(order["live"]["pnl"])) < D("0.000001")
                assert no_first is None or no_first < ts(grades[0]["at"])
                assert y_first is None or y_first < ts(grades[0]["at"])
                gain = ypay-ybid
                low,high = no_net+min(ZERO,gain),no_net+max(ZERO,gain)
                fixed = y_proxy*(gain-(y_fee or ZERO))
                assert not y_proxy or y_fee is not None
                proxy_low = no_net+fixed+(min(ZERO,gain) if not y_proxy else 0)
                proxy_high = no_net+fixed+(max(ZERO,gain) if not y_proxy else 0)
                pair_prefix = no_net + fixed
                # This is a clock-bounded diagnostic, intentionally receiving the later outcome only.
                b_q = dec(x["live"]["filled"])
                b_cash = 100*(dec(x["live"]["cost"])+dec(x["live"]["fees"]))
                if not no_proxy or fee_class(info,event,no_first)==ZERO:
                    b_actual_net = b_q*(100-ypay)-b_cash
                    b_proxy_net = no_proxy*(100-ypay)-nc
                    delta_asof_net = b_actual_net-b_proxy_net
            else:
                assert order.get("payout") is None and order["live"]["pnl"] is None
            horizon = ts(SSD if vintage=="A" else LATER if vintage=="B" else c["read_completed"])
            fill_obs = [l for l in logs if l["text"].startswith("LIVE fill ") and ts(l["at"]) <= horizon]
            if vintage=="B":
                assert sorted(ts(l["at"]) for l in fill_obs) == sorted(x["fill_log_seconds"])
            rows.append(dict(vintage=vintage,event=event,rank=item["rank"],ticker=t,spread=x["spread"],mid=x["yes_mid"],
                 no_bid=bid,yes_bid=ybid,bid_sum=bid+ybid,meet_or_cross=bid+ybid>=100,
                 frozen_flow_pass=item["receipt"]["passed_frozen_filter"],placed_no_utc=utc(x["placed"]),
                 placed_yes_utc=utc(m["placed"]),no_ack_second_utc=utc(x["ack_second"]),yes_ack=False,
                 no_arrival_utc=utc(x["placed"]+2),yes_arrival_utc=utc(m["placed"]+2),
                 prefix_end_utc=utc(end),last_order_poll_utc=utc(order["polled"]),last_market_check_utc=utc(order["checked"]),
                 receipt_scope=item["receipt"]["account_read_status"] if vintage=="B" else "stored state; successful private refresh time unrecorded",
                 no_fill_observation_first=fill_obs[0]["at"] if fill_obs else None,
                 no_fill_observation_last=fill_obs[-1]["at"] if fill_obs else None,
                 order_status=order["live"]["exchange_status"],q=q,full=int(full),partial=int(0<q<1),paid=cost,fee=actual_fee,
                 actual_cash=actual_cash,strict_no=no_proxy,strict_no_lots=no_lots,strict_no_cost=nc,
                 actual_minus_no_proxy_cost=cost-nc if vintage!="C" else None,strict_no_first=utc(no_first),no_proof_ids=" ".join(no_ids),
                 strict_no_by_logged_full=int(full and no_first is not None and bool(fill_obs) and no_first<=ts(fill_obs[-1]["at"])),
                 strict_yes=y_proxy,strict_yes_lots=y_lots,strict_yes_cost=y_proxy*ybid,strict_yes_fee=y_fee,
                 strict_yes_first=utc(y_first),yes_proof_ids=" ".join(y_ids),terminal_tape=False,
                 settlement_observed=grades[0]["at"] if ypay is not None else None,yes_settlement=ypay,
                 actual_no_payout=q*(100-ypay) if ypay is not None else None,actual_no_net=no_net,
                 known_yes_plus_actual_no=pair_prefix,proxy_pair_lo=proxy_low,proxy_pair_hi=proxy_high,
                 all_true_yes_lo=low,all_true_yes_hi=high,B_actual_no_net_on_C_grade=b_actual_net,B_strict_no_net_on_C_grade=b_proxy_net,
                 B_actual_minus_strict_no_net_on_C_grade=delta_asof_net))
    rows.sort(key=lambda x:(x["vintage"],x["event"],x["rank"]))
    table(OUT/"terms.csv",rows)
    event_rows = []
    for vintage in OBSERVATIONS:
        grouped = defaultdict(list)
        for r in rows:
            if r["vintage"] == vintage:
                grouped[r["event"]].append(r)
        for e, group in sorted(grouped.items()):
            event_rows.append(dict(vintage=vintage,event=e,accepted=len(group),
                payouts_known=sum(x["yes_settlement"] is not None for x in group),
                **{k:exact_total(group,k) for k in ("q","full","partial","paid","fee","strict_no","strict_no_cost",
                  "actual_minus_no_proxy_cost","strict_yes","strict_yes_cost","actual_no_payout","actual_no_net",
                  "known_yes_plus_actual_no","proxy_pair_lo","proxy_pair_hi","all_true_yes_lo","all_true_yes_hi",
                  "B_actual_no_net_on_C_grade","B_strict_no_net_on_C_grade","B_actual_minus_strict_no_net_on_C_grade")}))
    table(OUT/"events.csv",event_rows)
    summary = {}
    for vintage in OBSERVATIONS:
        group = [x for x in rows if x["vintage"]==vintage]
        closed = [x for x in group if x["yes_settlement"] is not None]
        summary[vintage] = dict(terms=len(group),events=len({x["event"] for x in group}),
            closed_terms=len(closed),closed_events=sum(e["accepted"]==e["payouts_known"] for e in event_rows if e["vintage"]==vintage),
            crossed=[x["ticker"] for x in group if x["meet_or_cross"]],
            gradable_strict_yes=sum(x["strict_yes"] for x in closed), all_zero_actual_yes=all(not x["yes_ack"] for x in group),
            rollup={k:exact_total(group,k) for k in ("q","full","partial","paid","fee","strict_no","strict_no_cost",
                "actual_minus_no_proxy_cost","strict_no_by_logged_full","strict_yes","strict_yes_cost")},
            graded={k:exact_total(closed,k) for k in ("paid","fee","actual_no_payout","actual_no_net","known_yes_plus_actual_no",
                "proxy_pair_lo","proxy_pair_hi","all_true_yes_lo","all_true_yes_hi","B_actual_no_net_on_C_grade","B_strict_no_net_on_C_grade","B_actual_minus_strict_no_net_on_C_grade")},
            original_flow_pass=sum(x["frozen_flow_pass"]=="True" for x in group),
            complete_term_flow_pass=sum(x["frozen_flow_pass"]=="True" for x in closed))
    save(OUT/"summary.json",summary)
    save(OUT/"source-manifest.json",dict(protocol_sha256=LOCK,inputs_sha256=sha(OUT/"inputs.json.gz"),
        followthrough_sha256=sha(OUT/"followthrough.json.gz"),account_log_sha256=sha(OUT/"account-log.json.gz"),
        c_source_sha256=c["source_sha256"], c_source_mtime=c["source_mtime"], c_read_completed=c["read_completed"],
        log_source_sha256=log["source_sha256"], log_source_mtime=log["source_mtime"],source_files=info["source_sha256"],
        dated_fees=info["fee_series"],local_listing_receipt=info["later_unsettled_receipt"]))
    print(json.dumps(summary,indent=1,default=str))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare",action="store_true",help="Rebuild the portable inputs from the older study files")
    opts = parser.parse_args()
    if opts.prepare:
        prep()
    score()
