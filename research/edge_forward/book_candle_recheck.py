"""Repeat identical candle windows at a later receipt time. Verify selected empty bars by ticker."""

import argparse
import json
from collections import Counter, defaultdict
from datetime import UTC, datetime

if __package__:
    from .book_candle_check import (
        DEFAULT,
        archive,
        cents,
        digest,
        encode,
        fetch,
        get_raw,
        replay,
    )
else:
    from book_candle_check import (
        DEFAULT,
        archive,
        cents,
        digest,
        encode,
        fetch,
        get_raw,
        replay,
    )

NOT_BEFORE = datetime(2026, 12, 8, 20, 22, tzinfo=UTC)


def load_bars(root, requests):
    result = {}
    for item in requests:
        obj = json.loads(get_raw(root / "inputs", item["sha256"]))
        for group in obj["markets"]:
            for bar in group["candlesticks"]:
                key = (item["end0"], group["market_ticker"], bar["end_period_ts"])
                if key in result and result[key] != bar:
                    raise ValueError(f"Contradictory candles {key}")
                result[key] = bar
    return result


def selected(rows):
    groups = defaultdict(list)
    for row in rows:
        if not row["previous"]["candle_present"]:
            groups[row["group"]].append(row)
    return {
        group: min(candidates, key=lambda r: (r["ticker"], r["received_utc"]))
        for group, candidates in groups.items()
    }


def capture(out):
    second = out / "second-read"
    path = second / "manifest.json"
    if path.exists():
        return
    if datetime.now(UTC) < NOT_BEFORE:
        raise ValueError(f"Second acquisition begins at {NOT_BEFORE.isoformat()}")
    locked = json.loads((out / "manifest.json").read_bytes())
    cut = fetch(second, "/historical/cutoff", {})
    bound = json.loads(get_raw(second / "inputs", cut["sha256"]))["market_settled_ts"]
    if any(
        datetime.fromtimestamp(r["end0"], UTC) <= datetime.fromisoformat(bound)
        for r in locked["candles"]
    ):
        raise ValueError(
            "Second-read routing differs from dated cohort; use preserved inputs"
        )
    repeat = []
    for req in locked["candles"]:
        fresh = fetch(second, "/markets/candlesticks", req["params"])
        repeat.append({**fresh, "end0": req["end0"]})
    examples = []
    for group, row in sorted(selected(replay(out)).items()):
        ticker = row["ticker"]
        when = datetime.fromisoformat(row["received_utc"]).timestamp()
        prior = int(when) // 60 * 60
        series = ticker.partition("-")[0]
        path_single = f"/series/{series}/markets/{ticker}/candlesticks"
        params = {
            "period_interval": 1,
            "start_ts": prior - 3600,
            "end_ts": prior + 60,
            "include_latest_before_start": "false",
        }
        ref = fetch(second, path_single, params)
        examples.append(
            {
                "group": group,
                "ticker": ticker,
                "book_received": when,
                "prior": prior,
                "request": ref,
            }
        )
    archive(
        path,
        encode(
            {
                "initial_manifest": digest((out / "manifest.json").read_bytes()),
                "protocol": digest((out / "availability-addendum.md").read_bytes()),
                "cutoff": cut,
                "market_settled_ts": bound,
                "candles": repeat,
                "single_markets": examples,
            }
        ),
    )


def review(out):
    second = out / "second-read"
    a = json.loads((out / "manifest.json").read_bytes())
    b = json.loads((second / "manifest.json").read_bytes())
    if (
        digest((out / "manifest.json").read_bytes()) != b["initial_manifest"]
        or digest((out / "availability-addendum.md").read_bytes()) != b["protocol"]
    ):
        raise ValueError("Pinned inputs or recheck protocol changed")
    if any(ref["sent"] < NOT_BEFORE.timestamp() for ref in b["candles"]):
        raise ValueError("Early second-read receipt")
    if [r["params"] for r in a["candles"]] != [r["params"] for r in b["candles"]]:
        raise ValueError("Different window")
    if (
        json.loads(get_raw(second / "inputs", b["cutoff"]["sha256"]))[
            "market_settled_ts"
        ]
        != b["market_settled_ts"]
    ):
        raise ValueError("Unverified routing boundary")
    first, late = load_bars(out, a["candles"]), load_bars(second, b["candles"])
    grouped = defaultdict(Counter)
    for observation in replay(out):
        t = observation["ticker"]
        prior = (
            int(datetime.fromisoformat(observation["received_utc"]).timestamp())
            // 60
            * 60
        )
        for tag, end in [("preceding", prior), ("containing", prior + 60)]:
            key = (prior, t, end)
            if key not in first and key not in late:
                state = "absent both times"
            elif key not in first:
                state = "appeared at second read"
            elif key not in late:
                state = "disappeared at second read"
            elif first[key] != late[key]:
                state = "changed between reads"
            else:
                state = "present and unchanged"
            grouped[observation["group"]][tag + " - " + state] += 1
    descriptors = []
    for item in b["single_markets"]:
        raw = json.loads(get_raw(second / "inputs", item["request"]["sha256"]))
        t = item["ticker"]
        prior = item["prior"]
        if raw.get("ticker") not in (None, t):
            raise ValueError("Ticker mismatch")
        single = {c["end_period_ts"]: c for c in raw["candlesticks"]}
        if len(single) != len(raw["candlesticks"]):
            raise ValueError("Duplicate candle in single-market response")
        actual = [end for end in single if prior - 3600 <= end <= prior]
        last = max(actual, default=None)
        descriptors.append(
            {
                "group": item["group"],
                "ticker": t,
                "single_prior_present": prior in single,
                "single_containing_present": prior + 60 in single,
                "prior_agrees_with_batch": single.get(prior)
                == late.get((prior, t, prior)),
                "containing_agrees_with_batch": single.get(prior + 60)
                == late.get((prior, t, prior + 60)),
                "last_candle_end": last,
                "seconds_before_direct_book": round(item["book_received"] - last, 3)
                if last is not None
                else None,
                "last_bid_cents": cents(single[last], "yes_bid", "close")
                if last is not None
                else None,
                "last_ask_cents": cents(single[last], "yes_ask", "close")
                if last is not None
                else None,
            }
        )
    result = {"availability_by_group": grouped, "single_endpoint_checks": descriptors}
    return json.dumps(result, sort_keys=True, indent=2, default=str) + "\n"


if __name__ == "__main__":
    from pathlib import Path

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=["capture", "replay"])
    p.add_argument("--out", type=Path, default=DEFAULT)
    args = p.parse_args()
    if args.mode == "capture":
        capture(args.out)
    result = review(args.out)
    archive(args.out / "second-read" / "result.json", result.encode())
    print(result)
