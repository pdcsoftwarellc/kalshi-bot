"""Follow-up comparison of buying the favorite at otherwise identical set-two starts."""
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from paper.tennis_set_two import favorite_book, grade_favorite
from research.additional_fact_backtest import CACHE
from research.tennis_fact_backtest import OUT, SOURCE, SOURCE_HASH
from research.tennis_fact_coverage import CUTOFF, scan
from research.three_signal_backtest import Public, SPLIT, cash_stats, dt, dump, filled, read, sha


def favorite(api, record, fees):
    chosen, status = favorite_book(record)
    if chosen is None:
        return {"status": status}
    meta = api.get("/events/"+record["event"], with_nested_markets="true")["event"]
    return grade_favorite(api, record, chosen, meta, fees, dt(CUTOFF))


def group_summary(rows):
    closed = [r for r in rows if r["favorite"]["status"] != "pending"]
    result = dict(eligible=len(rows), dates=len({r["date"] for r in rows}),
                  status=dict(Counter(r["favorite"]["status"] for r in rows)))
    for mode, require in (("quote", False), ("tape", True)):
        result[mode] = {}
        for label, group in (("all", closed), ("november", [r for r in closed if r["date"] < SPLIT]),
                             ("december", [r for r in closed if r["date"] >= SPLIT])):
            entries = [r for r in group if filled(r["favorite"], require)]
            values = cash_stats([r["favorite"] for r in entries], len(group))
            result[mode][label] = dict(**values, entry_dates=len({r["date"] for r in entries}))
    return result


def date_comparison(rows):
    daily = defaultdict(lambda: np.zeros(4))
    for r in rows:
        arm = r["favorite"]
        if arm["status"] == "pending":
            continue
        i = 0 if r["fact"] == "break_chances" else 2
        daily[r["date"]][i:i+2] += [1, arm["net"] if filled(arm, True) else 0]
    days = np.array(list(daily.values()))
    rng = np.random.default_rng(1209)
    samples = days[rng.integers(len(days), size=(50000, len(days)))].sum(axis=1)
    samples = samples[(samples[:, 0]>0) & (samples[:, 2]>0)]
    def diff(v):
        return (v[...,1]/v[...,0] - v[...,3]/v[...,2])/100
    return dict(difference_cents_per_eligible_match=diff(days.sum(axis=0)),
                interval_95pct=np.quantile(diff(samples), [.025,.975]).tolist())


def main():
    assert sha(SOURCE) == SOURCE_HASH
    batches, _ = scan(all_set_starts=True)
    rows = [r for group in batches for r in group]
    previous = read(OUT/"events.json")
    expected = {r["event"]: r for r in previous["rows"] if r["kind"] == "break_chances"}
    actual = {r["event"]: r for r in rows if r["fact"] == "break_chances"}
    assert set(actual) == set(expected) and len(rows) == len({r["event"] for r in rows})
    assert all(r["signal_row"] == expected[e]["signal_row"] and r.get("quote_row") == expected[e].get("quote_row")
               for e,r in actual.items())
    print("Matched set starts", dict(Counter(r["fact"] for r in rows)), flush=True)
    api = Public(CACHE)
    try:
        fees = dict(previous["fees"])
        fees["overrides"] = list(api.pages("/events/fee_changes", "event_fee_changes", limit=1000))
        assert all(r["series"] in fees for r in rows)
        with ThreadPoolExecutor(max_workers=4) as pool:
            for r, arm in zip(rows, pool.map(lambda r: favorite(api, r, fees), rows)):
                r["favorite"] = arm
                r.pop("books", None)
        dump(OUT/"set-start-requests.json", api.requests)
    finally:
        api.client.close()
    summary = {k: group_summary([r for r in rows if r["fact"] == k]) for k in ("break_chances", "equal_or_fewer")}
    original = read(OUT/"favorite-comparison.json")["break_chances"]["favorite"]
    for key in ("cost_usd","entries","net_usd"):
        assert original[key] == summary["break_chances"]["tape"]["all"][key]
    dump(OUT/"set-start-comparison.json", dict(summary=summary, comparison=date_comparison(rows), rows=rows))
    for k,v in summary.items():
        print(k, v["eligible"], v["status"], [(p, z["entries"], z["net_usd"], z["roi_pct"]) for p,z in v["tape"].items()])
    print(date_comparison(rows))


if __name__ == "__main__":
    main()
