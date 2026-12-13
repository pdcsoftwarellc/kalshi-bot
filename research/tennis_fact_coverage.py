"""Count three tennis signals and the selected player's first subsequent match-winner quote."""
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json

from research.additional_fact_coverage import CENTRAL, RAW, grade
from research.edge_discovery.backfill import Public
from research.edge_discovery.inventory import ROOT, dt
from research.live_games import QUOTE, SERIES

CUTOFF = "2026-12-09T19:28:00Z"
OUT = ROOT/"research/results/2026-12-09-tennis-fact-coverage.jsonl"
TOURS = {s for s in SERIES if s.endswith("MATCH")}
DEFS = {
    "ace_lead": "First set, one player's ace count goes from 2 to 3 while the other stays at zero. Select the player with three aces.",
    "second_serve": "First set, the server loses the fourth of their first four second serves that landed in. Select the returner. Count across service games and exclude double faults from those four.",
    "break_chances": "At the start of set two, the first-set loser had more break-point opportunities than the set winner. Select the first-set loser.",
}


def get_stat(stats, name):
    value = stats.get(name)
    if type(value) is int and value >= 0:
        return value


def service_totals(s):
    keys = ("second_serve_successful", "second_serve_points_won", "first_serve_successful",
            "first_serve_points_won", "double_faults", "service_points_lost", "service_points_won")
    d = {k: get_stat(s, k) for k in keys}
    if None in d.values():
        return None
    if (d["second_serve_successful"] + d["first_serve_successful"] + d["double_faults"]
            != d["service_points_lost"] + d["service_points_won"]
            or d["second_serve_points_won"] + d["first_serve_points_won"] != d["service_points_won"]
            or d["first_serve_points_won"] > d["first_serve_successful"]
            or d["second_serve_points_won"] > d["second_serve_successful"]):
        return None
    return d


def frame(s, at, ref):
    ids = [s.get(f"competitor{i}_id") for i in (1, 2)]
    if (s.get("status") != "live" or s.get("live_data_delayed") is True
            or not all(ids) or ids[0] == ids[1]):
        return None
    stats = [s.get(f"competitor{i}_statistics") or {} for i in (1, 2)]
    return dict(ts=at, row=ref, ids=ids, phase=s.get("match_status"), completed=s.get("completed_rounds"),
                aces=[get_stat(z, "aces") for z in stats], service=[service_totals(z) for z in stats],
                chances=[get_stat(z, "total_breakpoints") for z in stats],
                breaks=[get_stat(z, "breakpoints_won") for z in stats], server=s.get("server"))


def signs(old, cur, s, *, all_set_starts=False):
    if (not old or old["ids"] != cur["ids"] or not 0 < cur["ts"]-old["ts"] <= 60
            or (old["phase"], old["completed"]) != ("1st_set", 0)):
        return
    ids = cur["ids"]
    if (cur["phase"], cur["completed"]) == ("1st_set", 0):
        for i, who in enumerate(ids):
            j = 1-i
            if (old["aces"][i], cur["aces"][i], old["aces"][j], cur["aces"][j]) == (2, 3, 0, 0):
                yield "ace_lead", i, dict(before_aces=old["aces"], aces=cur["aces"])
            before, now = old["service"][i], cur["service"][i]
            if not before or not now or old["server"] != who:
                continue
            if (before["second_serve_successful"] == 3 and now["second_serve_successful"] == 4
                    and before["second_serve_points_won"] == now["second_serve_points_won"] == 0
                    and before["service_points_lost"]+1 == now["service_points_lost"]
                    and all(now[k] == before[k] for k in ("double_faults", "first_serve_successful",
                                                           "first_serve_points_won", "service_points_won"))):
                yield "second_serve", j, dict(server=who, server_before=before, server_after=now)
    elif (cur["phase"], cur["completed"]) == ("2nd_set", 1):
        rounds = [s.get(f"competitor{i}_round_scores") or [] for i in (1, 2)]
        if (not all(len(rs) == 2 and rs[1].get("score") == 0 and rs[1].get("outcome") == "ongoing" for rs in rounds)
                or any(s.get(f"competitor{i}_current_round_score") != 0 for i in (1, 2)) or s.get("advantage")
                or any(v is None for v in cur["chances"] + cur["breaks"])
                or any(b > c for b, c in zip(cur["breaks"], cur["chances"]))):
            return
        outcomes = [rs[0].get("outcome") for rs in rounds]
        if set(outcomes) != {"winner", "loser"}:
            return
        i = outcomes.index("loser")
        j = 1-i
        score = [rs[0].get("score") for rs in rounds]
        if s.get("round_winners") == [ids[j]] and all(type(x) is int for x in score) and score[j] > score[i]:
            more_chances = cur["chances"][i] > cur["chances"][j]
            if more_chances or all_set_starts:
                name = "break_chances" if more_chances else "equal_or_fewer"
                yield name, i, dict(first_set_games=score, set_winner=ids[j],
                                    break_point_opportunities=cur["chances"], converted=cur["breaks"])


def scan(*, all_set_starts=False):
    last, entered, cohorts = {}, defaultdict(dict), {}
    cutoff = dt(CUTOFF)
    for path in sorted(RAW.glob("*.jsonl")):
        if path.stem > CUTOFF[:10]:
            break
        with path.open("rb") as f:
            for index, line in enumerate(f, 1):
                if b"MATCH-" not in line or not line.endswith(b"\n"):
                    continue
                r = json.loads(line)
                at, event = r["ts"], r["event"]
                series = event.partition("-")[0]
                if at >= cutoff or series not in TOURS:
                    continue
                ref = f"{path.name}:{index}"
                listings = [m for m in (r, r.get("other")) if m]
                legs = entered[event]
                qt = r.get("quote_ts")
                for leg in legs.values():
                    if "quote_ts" not in leg and qt is not None and leg["signal_ts"] < qt <= at:
                        leg.update(quote_ts=qt, quote_record_ts=at, quote_row=ref, books={
                            m["ticker"]: {k: m["quote"].get(k) for k in QUOTE[:-1]} for m in listings})
                if len(legs) == (1 if all_set_starts else len(DEFS)):
                    continue
                s = r["state"]
                if s.get("status") == "live" and s.get("live_data_delayed") is not True:
                    cohorts[event] = series
                old = last.get(event)
                cur = last[event] = frame(s, at, ref)
                if cur is None:
                    continue
                for name, i, evidence in signs(old, cur, s, all_set_starts=all_set_starts):
                    if name in legs or (all_set_starts and name not in ("break_chances", "equal_or_fewer")):
                        continue
                    ids = cur["ids"]
                    legs[name] = dict(kind="tennis", fact=name, event=event, series=series,
                        signal_row=ref, signal_ts=at, date=datetime.fromtimestamp(at, CENTRAL).date().isoformat(),
                        state=dict(target=ids[i], other_id=ids[1-i], competitor_ids=ids,
                                   prior_row=old["row"], prior_ts=old["ts"], **evidence),
                        listed={m["ticker"]: m.get("yes") for m in listings})
    return [list(legs.values()) for legs in entered.values() if legs], cohorts


def main():
    batches, cohorts = scan()
    rows = [r for group in batches for r in group]
    print("Signals", dict(Counter(r["fact"] for r in rows)), flush=True)
    api = Public(ROOT/"data/raw/additional-fact-coverage-20261209")
    def grade_match(group):
        # A single thread owns all reads of a given match's cached identity response.
        for r in group:
            r["disposition"] = grade(api, r)
    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(grade_match, batches))
    finally:
        api.client.close()
    result = [dict(record="method", source="data/raw/live-games", cutoff_exclusive_utc=CUTOFF,
        dates="America/Chicago at signal receipt", definitions=DEFS,
        match_roster=dict(Counter(cohorts.values())), dedup="First qualifying observation per fact per match, selected before pricing. Different facts can share matches.",
        signal="Adjacent, non-explicitly-delayed live snapshots with identical competitor IDs and receipt gap of at most 60 seconds. The first two triggers start and end in set one. The third requires the transition from set one to set two with the game score and point score both 0–0.",
        identity="Recorded competitor IDs matched to the event markets' structured strike IDs using static public metadata. The chosen contract must be listed and created by signal receipt.",
        quote="First subsequent same-match listing with signal_ts < quote_ts <= receipt, within 30 seconds and market hours, positive YES bid below ask below $1, positive bid size and ask size >= 1. No retry.",
        rule_check=["README.md", "paper/trader.py", "paper/rules.py", "integration/edge.py", "tennis/features.py",
                    "tennis/engine.py", "research/break_hold.py", "research/fifteen_forty.py",
                    "research/results/edge-forward/README.md", "research/additional_fact_coverage.py"])]
    for name in DEFS:
        group = [r for r in rows if r["fact"] == name]
        priced = [r for r in group if r["disposition"] == "usable"]
        assert len(group) == len({r["event"] for r in group})
        summary = dict(record="summary", fact=name, distinct_matches=len(group),
            signal_dates=len({r["date"] for r in group}), usable_quotes=len(priced),
            quoted_dates=len({r["date"] for r in priced}), series=dict(Counter(r["series"] for r in group)),
            priced_series=dict(Counter(r["series"] for r in priced)),
            dispositions=dict(Counter(r["disposition"] for r in group)))
        print(summary)
        result.append(summary)
    result += [dict(record="event", **r) for r in sorted(rows, key=lambda r: (r["fact"], r["signal_ts"], r["event"]))]
    OUT.write_text("".join(json.dumps(row, allow_nan=False)+"\n" for row in result))


if __name__ == "__main__":
    main()
