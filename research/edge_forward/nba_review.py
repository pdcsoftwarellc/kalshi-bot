"""End-of-pilot intent-to-price dashboard, written once all selected arms settle."""

from collections import Counter, defaultdict
from math import ceil, sqrt
from statistics import NormalDist
import json

if __package__:
    from .nba_store import atomic
else:
    from nba_store import atomic


EXECUTABLE = "displayed one-contract ask"
UNAVAILABLE = {"less than one contract at best ask", "no displayed YES ask"}


def leg(row, name):
    result = row["result"]
    if result["reason"] == "no discount":
        return {"state": "no discount", "net": 0, "cost": 0, "fee": 0, "fill": 0}
    arm = result["arms"].get(name)
    if not arm:
        return {"state": "unmatched", "net": None}
    arrival = arm.get("arrival") or {}
    state = arrival.get("status", "arrival pending")
    if state in UNAVAILABLE:
        return {"state": state, "net": 0, "cost": 0, "fee": 0, "fill": 0}
    payoff = (arm.get("settlement") or {}).get("payout_cents")
    cost = arrival.get("cost_cents")
    if state != EXECUTABLE:
        return {"state": state, "net": None}
    if cost is None or payoff is None:
        return {
            "state": state,
            "net": None,
            "cost": cost,
            "fee": arrival.get("fee_cents"),
            "fill": 1,
        }
    return {
        "state": state,
        "net": payoff - cost,
        "cost": cost,
        "fee": arrival["fee_cents"],
        "fill": 1,
    }


def date_indices(date_count):
    """Stream NumPy default_rng(1207).integers(date_count) using PCG64 and bounded uint32s.

    The initialized state and increment are from numpy.random.PCG64(1207).state.
    This keeps the unattended collector independent of the analysis environment.
    """
    state = 228415837494564802852804117071792204269
    increment = 213016161879566945272750558548253852929
    mask64 = (1 << 64) - 1
    threshold = (1 << 32) % date_count
    while True:
        state = (state * 47026247687942121848144207491837523525 + increment) % (
            1 << 128
        )
        mixed = (state >> 64) ^ (state & mask64)
        rotation = state >> 122
        word = ((mixed >> rotation) | (mixed << (-rotation % 64))) & mask64
        for uint32 in (word & 0xFFFFFFFF, word >> 32):
            product = uint32 * date_count
            if (product & 0xFFFFFFFF) >= threshold:
                yield product >> 32


def interval(sample):
    if not sample:
        return None
    vals = sorted(sample)

    def quantile(q):
        k = (len(vals) - 1) * q
        i = int(k)
        return vals[i] + (vals[min(i + 1, len(vals) - 1)] - vals[i]) * (k - i)

    return [quantile(0.0125), quantile(0.9875)]


def review(rows):
    eligible = [r for r in rows if r["result"]["priceable"]]
    selected = [r for r in eligible if r["result"]["arms"]]
    observed = [(r, leg(r, "candidate"), leg(r, "control")) for r in eligible]
    known = [t for t in observed if t[1]["net"] is not None]
    pair = [t for t in known if t[2]["net"] is not None]
    monthly = {r["date"][:7]: 0 for r in rows}
    for r, a, _ in observed:
        if a["state"] == "displayed one-contract ask":
            monthly[r["date"][:7]] += 1
    matched = sum("control" in r["result"]["arms"] for r in selected)
    candidates = Counter(leg(r, "candidate")["state"] for r in selected)
    executable = candidates[EXECUTABLE]
    unavailable = sum(candidates[state] for state in UNAVAILABLE)
    unknown = len(selected) - executable - unavailable
    if executable:
        feasibility = "executable one-lot observed"
        reason = "Collect more data. At least one qualifying candidate had a displayed one-contract arrival ask. Estimate variance on complete pairs and require an independent holdout before a paper test."
    elif unknown:
        feasibility = "unidentifiable"
        reason = "Collect more data. No qualifying candidate had confirmed executable depth and at least one candidate's arrival was unobserved. Collect valid arrival price, size and timestamps to resolve feasibility."
    else:
        feasibility = "no executable one-lot"
        reason = (
            "Retire this screen. No qualifying candidate had an executable one-contract arrival ask. All selected candidate arrivals have known dispositions."
            if selected
            else "Retire this screen. No eligible game produced a qualifying discount."
        )
    out = {
        "decision": "retire" if not executable and not unknown else "collect more data",
        "decision_reason": reason,
        "execution_feasibility": feasibility,
        "executable_candidate_games": executable,
        "observed_unavailable_candidate_games": unavailable,
        "unknown_candidate_arrival_games": unknown,
        "pilot_role": "development feasibility and variance estimation",
        "scheduled_decisions": len(rows),
        "eligible_priceable_games": len(eligible),
        "priceable_fixture_dates": len({r["date"] for r in eligible}),
        "qualification_games": len(selected),
        "matched_games": matched,
        "conditional_match_fraction": matched / len(selected) if selected else None,
        "candidate_known_games": len(known),
        "control_known_games": sum(b["net"] is not None for _, _, b in observed),
        "paired_known_games": len(pair),
        "standalone_candidate_net_per_known_game": sum(a["net"] for _, a, _ in known)
        / len(known)
        if known
        else None,
        "paired_fixture_dates": len({r["date"] for r, _, _ in pair}),
        "all_game_reasons": dict(Counter(r["result"]["reason"] for r in rows)),
        "arm_states": {
            s: dict(Counter(leg(r, s)["state"] for r in eligible))
            for s in ("candidate", "control")
        },
        "candidate_supported_by_fixture_month": monthly,
        "paired_supported_fills": sum(a["fill"] for _, a, _ in pair),
        "power_events_80pct_for_1c": None,
        "frozen_minimums": {
            "independent_paired_games": 30,
            "dates": 10,
            "supported_candidate_fills": 16,
        },
        "ci_method": "97.5% two-sided, two-hypothesis Bonferroni, 5,000 whole-date draws, NumPy PCG64(1207), linear percentiles",
    }
    if not pair:
        return out
    n = len(pair)
    net = sum(a["net"] for _, a, _ in pair)
    ctl = sum(b["net"] for _, _, b in pair)
    cost = sum(a["cost"] for _, a, _ in pair)
    deltas = net - ctl
    fills = sum(a["fill"] for _, a, _ in pair)
    bfill = sum(b["fill"] for _, _, b in pair)
    best, c, b = min(pair, key=lambda x: (-x[1]["net"], x[0]["event"]))
    out.update(
        net_per_paired_game=net / n,
        paired_improvement=deltas / n,
        control_net_per_paired_game=ctl / n,
        return_pct=100 * net / cost if cost else None,
        candidate_fees_cents=sum(a["fee"] for _, a, _ in pair),
        control_fees_cents=sum(b["fee"] for _, _, b in pair),
        total_cost_cents=cost,
        candidate_fees_cents_known=sum(a["fee"] for _, a, _ in known),
        worse_net_per_paired_game=(net - fills) / n,
        worse_improvement=(deltas - fills + bfill) / n,
        without_best_event=best["event"],
        without_best_net_per_paired_game=(net - c["net"]) / (n - 1) if n > 1 else None,
        without_best_improvement=(deltas - c["net"] + b["net"]) / (n - 1)
        if n > 1
        else None,
    )
    days = defaultdict(lambda: [0, 0.0, 0.0, 0.0])
    for r, a, b in pair:
        day = days[r["date"]]
        day[0] += 1
        day[1] += a["net"]
        day[2] += b["net"]
        day[3] += a["cost"]
    cluster = [days[d] for d in sorted(days)]
    if len(cluster) < 2:
        return out
    gen = date_indices(len(cluster))
    nets, improvements, returns = [], [], []
    for _ in range(5000):
        sample = [cluster[next(gen)] for _ in cluster]
        count, cand, ctrl, paid = map(sum, zip(*sample))
        nets.append(cand / count)
        improvements.append((cand - ctrl) / count)
        if paid:
            returns.append(100 * cand / paid)
    resid = sum((c - b - k * deltas / n) ** 2 for k, c, b, _ in cluster)
    sd = sqrt(resid * len(cluster) / ((len(cluster) - 1) * n))
    z = NormalDist().inv_cdf(0.9875) + NormalDist().inv_cdf(0.8)
    out.update(
        net_ci97_5=interval(nets),
        improvement_ci97_5=interval(improvements),
        return_ci97_5=interval(returns),
        effective_sd_cents=sd,
        power_events_80pct_for_1c=ceil((z * sd) ** 2) if sd > 0 else None,
    )
    return out


def write_review(root, rows):
    out = review(rows)

    def fmt(v):
        if v is None:
            return "unavailable"
        if isinstance(v, list):
            return " to ".join(fmt(x) for x in v)
        if isinstance(v, float):
            return f"{v:+.3f}"
        return str(v)

    lines = [
        "# Prospective NBA player-points checkpoint",
        "",
        out["decision_reason"],
        "",
        f"{out['eligible_priceable_games']} priceable games across {out['priceable_fixture_dates']} fixture dates; {out['qualification_games']} qualifying discounts, {out['matched_games']} matched controls. The net estimate uses {out['paired_known_games']} complete pairs across {out['paired_fixture_dates']} dates. Standalone candidate P&L is known in {out['candidate_known_games']} eligible games.",
        "",
        "| Measure | Result |",
        "|---|---:|",
    ]
    for label, key in [
        ("Executable qualifying candidates", "executable_candidate_games"),
        (
            "Observed unavailable candidate arrivals",
            "observed_unavailable_candidate_games",
        ),
        (
            "Candidate arrivals with unknown executability",
            "unknown_candidate_arrival_games",
        ),
        ("Candidate net per complete paired game, ¢", "net_per_paired_game"),
        (
            "Candidate improvement over control per complete pair, ¢",
            "paired_improvement",
        ),
        (
            "Standalone candidate net per known eligible game, ¢",
            "standalone_candidate_net_per_known_game",
        ),
        ("Conditional match fraction", "conditional_match_fraction"),
        ("Supported candidate one-lots in pairs", "paired_supported_fills"),
        ("Return on deployed one-contract cost, %", "return_pct"),
        ("Candidate and control dated fees, ¢", None),
        ("Candidate net adjusted interval, ¢", "net_ci97_5"),
        ("Paired improvement adjusted interval, ¢", "improvement_ci97_5"),
        ("Net at 1¢ worse all-in per fill, ¢", "worse_net_per_paired_game"),
        ("Improvement at 1¢ worse on both arms, ¢", "worse_improvement"),
        ("Net excluding best candidate game, ¢", "without_best_net_per_paired_game"),
        ("Improvement excluding same game, ¢", "without_best_improvement"),
        ("Development power estimate in games", "power_events_80pct_for_1c"),
    ]:
        value = (
            fmt(out.get(key))
            if key
            else " / ".join(
                fmt(out.get(k)) for k in ("candidate_fees_cents", "control_fees_cents")
            )
        )
        lines.append(f"| {label} | {value} |")
    lines.extend(
        [
            "",
            "Displayed depth supports a hypothetical one-lot purchase. Actual fills were never submitted. An observed empty ask side or sub-one-lot best ask earns zero. Missing arrival books, unpaired candidates, unsupported fees and missing payouts are excluded from their respective known-performance denominators. Fully observed games without a qualifying discount contribute zero to both arms.",
            "",
            "The frozen independent minimum is the larger of 30 paired events and the development power estimate, ten dates and 16 supported candidate fills. Both 97.5% adjusted lower bounds and the candidate results under both stresses must exceed zero. Whole dates are resampled 5,000 times, seed 1207. Power targets a 1¢ paired improvement at 80%. Constant development differences do not identify a positive variance requirement.",
            "",
            f"Supported candidate one-lots by fixture month: {json.dumps(out['candidate_supported_by_fixture_month'], sort_keys=True)}.",
            f"Eligible candidate / control dispositions: {json.dumps(out['arm_states'], sort_keys=True)}.",
            f"Coverage across all decision windows: {json.dumps(out['all_game_reasons'], sort_keys=True)}.",
            "",
            "Per-arm timestamps, asks, displayed size, dated fees and actual fractional settlement values are in [event_ledger.csv](event_ledger.csv). Counts and full precision are in [review.json](review.json).",
        ]
    )
    atomic(root / "review.md", ("\n".join(lines) + "\n").encode())
    atomic(
        root / "review.json",
        (json.dumps(out, sort_keys=True, indent=2) + "\n").encode(),
    )
    return out
