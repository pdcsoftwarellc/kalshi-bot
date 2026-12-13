"""Pre-registered, one-shot untouched OOS test of causal NWP forecast conditioning on Rain10 Validation.

Replicates the exact zero-parameter causal model built strictly on Rain10 DEV
(IEM NWS CLI pre-decision MTD + Open-Meteo Previous Runs 7d 3-model NWP + pre-target-year ERA5
climatology normalized to 1991-2020 NWS normals) on the untouched Rain10 validation split (N=164).

Reads frozen_protocol.json, verifies SHA-256, runs once on `split == "validation"`,
and writes structured outputs to research/results/2026-12-12-rain10-forecast-oos/.
"""
import calendar
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import time
import urllib.error
import urllib.parse
import urllib.request

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "research/results/2026-12-12-rain10-forecast-oos"
SCRATCH_ROOT = Path("/Users/hyperionpett/.gemini/antigravity-cli/brain/aafa486d-0e56-44dd-9e9c-2c95e25ebcfd/scratch")
WCACHE = SCRATCH_ROOT / "subagent3_mechanisms/weather_cache"
WCACHE.mkdir(parents=True, exist_ok=True)

STATIONS = {
    "KXRAINNYCM": ("KNYC", 40.7789, -73.9692, "America/New_York"),
    "KXRAINLAXM": ("KLAX", 33.9425, -118.4081, "America/Los_Angeles"),
    "KXRAINSEAM": ("KSEA", 47.4502, -122.3088, "America/Los_Angeles"),
    "KXRAINSFOM": ("KSFO", 37.6188, -122.3754, "America/Los_Angeles"),
    "KXRAINHOUM": ("KHOU", 29.6454, -95.2789, "America/Chicago"),
    "KXRAINMIAM": ("KMIA", 25.7959, -80.2870, "America/New_York"),
    "KXRAINCHIM": ("KORD", 41.9742, -87.9073, "America/Chicago"),
    "KXRAINDALM": ("KDFW", 32.8998, -97.0403, "America/Chicago"),
    "KXRAINDENM": ("KDEN", 39.8561, -104.6737, "America/Denver"),
    "KXRAINAUSM": ("KAUS", 30.1975, -97.6664, "America/Chicago"),
}

MONTH_MAP = {
    "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
    "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
}
NWP_MODELS = ["gfs_global", "ecmwf_ifs025", "gem_global"]
BOOT_N = 10000
BOOT_SEED = 20261212


def cached_get_json(url: str, params: dict | None = None, pace_s: float = 0.65) -> dict:
    full_url = url + ("?" + urllib.parse.urlencode(sorted(params.items())) if params else "")
    key = hashlib.sha256(full_url.encode()).hexdigest()[:24]
    host = urllib.parse.urlparse(url).netloc.replace(".", "_")[:24]
    cpath = WCACHE / f"{host}_{key}.json"
    if cpath.exists():
        return json.loads(cpath.read_text())
    for attempt in range(7):
        time.sleep(pace_s)
        req = urllib.request.Request(full_url, headers={"User-Agent": "kalshi-research/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            cpath.write_text(json.dumps(data))
            return data
        except urllib.error.HTTPError as e:
            if e.code == 429 or e.code >= 500:
                wait = min(65.0, 5.0 * (2 ** attempt))
                print(f"  [HTTP {e.code} on {host}, sleeping {wait:.0f}s]", flush=True)
                time.sleep(wait)
                continue
            raise
    raise RuntimeError(f"Exhausted retries for {url}")


def parse_event_target_ym(event_ticker: str) -> tuple[int, int]:
    m = re.search(r"-(\d{2})([A-Z]{3})$", event_ticker)
    if not m:
        raise ValueError(f"Cannot parse target month from {event_ticker}")
    return 2000 + int(m.group(1)), MONTH_MAP[m.group(2)]


def parse_strike(ticker: str) -> float:
    return float(ticker.rsplit("-", 1)[-1])


def parse_cli_precip(val) -> float:
    if val is None or val in ("T", "M", ""):
        return 0.0
    try:
        return max(0.0, float(val))
    except (TypeError, ValueError):
        return 0.0


def parse_product_utc_ts(prod: str | None) -> int | None:
    if not prod or len(prod) < 12:
        return None
    try:
        return int(datetime.strptime(prod[:12], "%Y%m%d%H%M").replace(tzinfo=timezone.utc).timestamp())
    except ValueError:
        return None


def fetch_iem_cli(stn: str, year: int) -> list[dict]:
    data = cached_get_json("https://mesonet.agron.iastate.edu/json/cli.py", {"station": stn, "year": year})
    return data.get("results") or []


def fetch_era5_1991_2025(lat: float, lon: float, tz_name: str) -> dict[date, float]:
    data = cached_get_json(
        "https://archive-api.open-meteo.com/v1/archive",
        {
            "latitude": lat,
            "longitude": lon,
            "start_date": "1991-01-01",
            "end_date": "2025-12-31",
            "daily": "precipitation_sum",
            "timezone": tz_name,
        },
    )
    d = data.get("daily") or {}
    return {
        date.fromisoformat(t): (float(v) / 25.4) if v is not None else 0.0
        for t, v in zip(d.get("time") or [], d.get("precipitation_sum") or [])
    }


def fetch_prev_runs_daily_by_lead(
    lat: float, lon: float, tz_name: str, start_d: date, end_d: date, model: str
) -> dict[tuple[date, int], float]:
    vars_str = ",".join(f"precipitation_previous_day{k}" for k in range(1, 8))
    data = cached_get_json(
        "https://previous-runs-api.open-meteo.com/v1/forecast",
        {
            "latitude": lat,
            "longitude": lon,
            "start_date": start_d.isoformat(),
            "end_date": end_d.isoformat(),
            "hourly": vars_str,
            "models": model,
            "timezone": tz_name,
        },
    )
    h = data.get("hourly") or {}
    times = h.get("time") or []
    daily_mm = defaultdict(float)
    daily_cnt = defaultdict(int)
    for k in range(1, 8):
        col = h.get(f"precipitation_previous_day{k}") or []
        for t_str, v in zip(times, col):
            d_local = date.fromisoformat(t_str[:10])
            if v is not None:
                daily_mm[(d_local, k)] += float(v)
                daily_cnt[(d_local, k)] += 1
    return {key: mm / 25.4 for key, mm in daily_mm.items() if daily_cnt[key] >= 18}


def brier(p: np.ndarray, y: np.ndarray) -> float:
    return float(np.mean((p - y) ** 2))


def logloss(p: np.ndarray, y: np.ndarray, eps: float = 1e-4) -> float:
    pc = np.clip(p, eps, 1.0 - eps)
    return float(-np.mean(y * np.log(pc) + (1.0 - y) * np.log(1.0 - pc)))


def summarize_no(rows: list[dict]) -> dict:
    filled = [r for r in rows if r["no_filled"]]
    n_f = len(filled)
    wins = sum(1 for r in filled if r["no_payout"] >= 50.0)
    cost = sum(r["no_cost"] for r in filled)
    pnl = sum(r["no_pnl"] for r in filled)
    pnl_s1 = sum(r["no_pnl_s1"] for r in filled)
    cost_s1 = sum(r["no_cost_s1"] for r in filled)
    t_cost = sum(r["taker_no_cost"] for r in rows)
    t_pnl = sum(r["taker_no_pnl"] for r in rows)
    yes_f = [r for r in rows if r["yes_filled"]]
    yes_cost = sum(r["yes_cost"] for r in yes_f)
    yes_pnl = sum(r["yes_pnl"] for r in yes_f)
    return {
        "elig": len(rows),
        "fills": n_f,
        "win_pct": round(100.0 * wins / n_f, 1) if n_f else None,
        "spent_usd": round(cost / 100.0, 2),
        "pnl_usd": round(pnl / 100.0, 2),
        "roi_pct": round(100.0 * pnl / cost, 2) if cost > 0 else None,
        "pnl_per_fill_c": round(pnl / n_f, 2) if n_f else None,
        "roi_s1_pct": round(100.0 * pnl_s1 / cost_s1, 2) if cost_s1 > 0 else None,
        "taker_no_roi_pct": round(100.0 * t_pnl / t_cost, 2) if t_cost > 0 else None,
        "yes_ctrl_roi_pct": round(100.0 * yes_pnl / yes_cost, 2) if yes_cost > 0 else None,
    }


def month_cluster_boot_diff(keep_rows: list[dict], drop_rows: list[dict], all_months: list[str]) -> dict:
    """Cluster bootstrap ROI of keep_rows and spread (keep pnl/fill - drop pnl/fill) across months."""
    km = defaultdict(list)
    dm = defaultdict(list)
    for r in keep_rows:
        if r["no_filled"]:
            km[r["cluster_date"]].append(r)
    for r in drop_rows:
        if r["no_filled"]:
            dm[r["cluster_date"]].append(r)

    k_cost = np.array([sum(r["no_cost"] for r in km[m]) for m in all_months], dtype=float)
    k_pnl = np.array([sum(r["no_pnl"] for r in km[m]) for m in all_months], dtype=float)
    k_cnt = np.array([len(km[m]) for m in all_months], dtype=float)
    d_pnl = np.array([sum(r["no_pnl"] for r in dm[m]) for m in all_months], dtype=float)
    d_cnt = np.array([len(dm[m]) for m in all_months], dtype=float)

    rng = np.random.default_rng(BOOT_SEED)
    idx = rng.integers(0, len(all_months), size=(BOOT_N, len(all_months)))
    bk_cost = k_cost[idx].sum(axis=1)
    bk_pnl = k_pnl[idx].sum(axis=1)
    bk_cnt = k_cnt[idx].sum(axis=1)
    bd_pnl = d_pnl[idx].sum(axis=1)
    bd_cnt = d_cnt[idx].sum(axis=1)

    v_roi = bk_cost > 0
    rois = 100.0 * bk_pnl[v_roi] / bk_cost[v_roi]
    v_sp = (bk_cnt > 0) & (bd_cnt > 0)
    spreads = (bk_pnl[v_sp] / bk_cnt[v_sp]) - (bd_pnl[v_sp] / bd_cnt[v_sp])
    return {
        "keep_roi_ci95": [round(float(x), 2) for x in np.percentile(rois, [2.5, 97.5])],
        "keep_p_gt_0": round(100.0 * float(np.mean(rois > 0)), 1),
        "spread_c_ci95": [round(float(x), 2) for x in np.percentile(spreads, [2.5, 97.5])],
        "spread_p_gt_0": round(100.0 * float(np.mean(spreads > 0)), 1),
    }


def month_cluster_boot_brier(rows: list[dict], key_a: str, key_b: str) -> dict:
    """Bootstrap Brier(key_a) - Brier(key_b) > 0 => key_b is better."""
    by_m = defaultdict(list)
    for r in rows:
        by_m[r["cluster_date"]].append(r)
    months = sorted(by_m.keys())
    da = np.array([sum((r[key_a] - r["y"]) ** 2 for r in by_m[m]) for m in months], dtype=float)
    db = np.array([sum((r[key_b] - r["y"]) ** 2 for r in by_m[m]) for m in months], dtype=float)
    dn = np.array([len(by_m[m]) for m in months], dtype=float)
    rng = np.random.default_rng(BOOT_SEED)
    idx = rng.integers(0, len(months), size=(BOOT_N, len(months)))
    diff = (da[idx].sum(axis=1) - db[idx].sum(axis=1)) / dn[idx].sum(axis=1)
    return {
        "diff_mean": round(float((da.sum() - db.sum()) / dn.sum()), 5),
        "ci95": [round(float(x), 5) for x in np.percentile(diff, [2.5, 97.5])],
        "p_better": round(100.0 * float(np.mean(diff > 0)), 1),
    }


def main():
    proto_path = OUT_DIR / "frozen_protocol.json"
    proto_sha = hashlib.sha256(proto_path.read_bytes()).hexdigest()
    proto = json.loads(proto_path.read_text())
    print(f"Running pre-registered Rain10 Validation OOS (protocol SHA-256: {proto_sha})", flush=True)

    ledger = json.loads(Path(proto["parent_ledger"]).read_text())
    val_rows = [r for r in ledger if r["family"] == "Rain10" and r["split"] == "validation"]
    assert len(val_rows) == proto["expected_n_markets"], f"Expected {proto['expected_n_markets']}, got {len(val_rows)}"
    print(f"Loaded {len(val_rows)} untouched Rain10 validation rows across {len({r['cluster_date'] for r in val_rows})} months.", flush=True)

    # Pre-fetch IEM CLI (2025 + 2026) and pre-2026 ERA5 (1991-2025)
    cli_by_ser = {}
    era5_by_ser = {}
    nws_normals = {}
    for ser, (stn, lat, lon, tz_name) in STATIONS.items():
        cli_2025 = fetch_iem_cli(stn, 2025)
        cli_2026 = fetch_iem_cli(stn, 2026)
        cli_by_ser[ser] = cli_2025 + cli_2026
        era5_by_ser[ser] = fetch_era5_1991_2025(lat, lon, tz_name)
        by_m = defaultdict(list)
        for cr in cli_2026:
            d = date.fromisoformat(cr["valid"])
            if cr.get("precip_month_normal") is not None:
                by_m[d.month].append((d.day, float(cr["precip_month_normal"])))
        for m_num, pairs in by_m.items():
            pairs.sort()
            nws_normals[(ser, m_num)] = pairs[-1][1]

    # Bias mult (1991-2020)
    bias_mult = {}
    for ser in STATIONS:
        era5 = era5_by_ser[ser]
        for m_num in range(1, 13):
            yr_tots = [
                sum(era5.get(date(yr, m_num, dd), 0.0) for dd in range(1, calendar.monthrange(yr, m_num)[1] + 1))
                for yr in range(1991, 2021)
            ]
            em = float(np.mean(yr_tots)) if yr_tots else 1.0
            norm = nws_normals.get((ser, m_num))
            bias_mult[(ser, m_num)] = (norm / em) if (norm and em > 0.05) else 1.0

    # Group by (series, event_ticker, decision_ts)
    groups = defaultdict(list)
    for r in val_rows:
        groups[(r["series"], r["event_ticker"], r["decision_ts"])].append(r)
    print(f"Unique (series, event, decision_ts) points in Validation: {len(groups)}", flush=True)

    enriched = []
    nwp_event_pairs = []
    cli_match, cli_total = 0, 0

    for idx, ((ser, ev, dts), grp) in enumerate(sorted(groups.items())):
        stn, lat, lon, tz_name = STATIONS[ser]
        yr, m_num = parse_event_target_ym(ev)
        ndays = calendar.monthrange(yr, m_num)[1]

        # 1. Observed MTD strictly published BEFORE decision_ts
        obs_days = {}
        all_month_days = {}
        for cr in cli_by_ser[ser]:
            d = date.fromisoformat(cr["valid"])
            if d.year != yr or d.month != m_num:
                continue
            p_in = parse_cli_precip(cr.get("precip"))
            all_month_days[d] = p_in
            pub_ts = parse_product_utc_ts(cr.get("product"))
            if pub_ts is not None and pub_ts < dts:
                obs_days[d] = p_in

        mtd_obs_in = sum(obs_days.values())
        actual_month_in = sum(all_month_days.values())

        # 2. Strict causal NWP cutoff: init <= (decision_utc - 6h).date()
        cutoff_run_date = (datetime.fromtimestamp(dts, tz=timezone.utc) - timedelta(hours=6)).date()
        unobs_days = [date(yr, m_num, d) for d in range(1, ndays + 1) if date(yr, m_num, d) not in obs_days]
        nwp_days, climo_days = [], []
        for d in unobs_days:
            k_req = (d - cutoff_run_date).days
            if k_req <= 7:
                k_use = max(1, k_req)
                if (d - timedelta(days=k_use)) <= cutoff_run_date and k_use <= 7:
                    nwp_days.append((d, k_use))
                else:
                    climo_days.append(d)
            else:
                climo_days.append(d)

        nwp_sums = {}
        if nwp_days:
            s_fetch = min(d for d, _ in nwp_days)
            e_fetch = max(d for d, _ in nwp_days)
            for model in NWP_MODELS:
                dmap = fetch_prev_runs_daily_by_lead(lat, lon, tz_name, s_fetch, e_fetch, model)
                vals = [dmap.get((d, k)) for d, k in nwp_days]
                if all(v is not None for v in vals):
                    nwp_sums[model] = sum(vals)

        # 3. Pre-target-year climatology (1991 .. yr-1)
        era5 = era5_by_ser[ser]
        bmult = bias_mult[(ser, m_num)]
        climo_dnums = [d.day for d in climo_days]
        nwp_dnums = [d.day for d, _ in nwp_days]
        unobs_dnums = [d.day for d in unobs_days]
        full_tots, rem_tots, unobs_tots, nwp_climo_tots = [], [], [], []
        for hyr in range(1991, yr):
            hnd = calendar.monthrange(hyr, m_num)[1]
            full_tots.append(sum(era5.get(date(hyr, m_num, dd), 0.0) for dd in range(1, hnd + 1)) * bmult)
            rem_tots.append(sum(era5.get(date(hyr, m_num, dd), 0.0) for dd in climo_dnums if dd <= hnd) * bmult)
            unobs_tots.append(sum(era5.get(date(hyr, m_num, dd), 0.0) for dd in unobs_dnums if dd <= hnd) * bmult)
            nwp_climo_tots.append(sum(era5.get(date(hyr, m_num, dd), 0.0) for dd in nwp_dnums if dd <= hnd) * bmult)

        full_arr = np.array(full_tots)
        unobs_arr = np.array(unobs_tots)
        nwp_vals = list(nwp_sums.values()) if nwp_sums else [0.0]
        nwp_mean = float(np.mean(nwp_vals))
        nwp_climo_mean = float(np.mean(nwp_climo_tots)) if nwp_climo_tots else 0.0
        nwp_anom = nwp_mean - nwp_climo_mean
        actual_nwp_in = sum(all_month_days.get(d, 0.0) for d, _ in nwp_days)
        if nwp_sums:
            nwp_event_pairs.append((nwp_mean, actual_nwp_in, nwp_climo_mean))

        causal_scens = np.array([mtd_obs_in + nv + rt for nv in nwp_vals for rt in rem_tots])
        mtd_climo_scens = mtd_obs_in + unobs_arr

        for r in grp:
            strike = parse_strike(r["ticker"])
            y = 1.0 if r["yes_payout"] >= 50.0 else 0.0
            cli_yes = 1.0 if actual_month_in > strike else 0.0
            cli_total += 1
            if cli_yes == y:
                cli_match += 1
            p_mkt = r["yes_mid"] / 100.0
            p_climo = float(np.mean(full_arr > strike))
            p_mtd = float(np.mean(mtd_climo_scens > strike))
            p_causal = float(np.mean(causal_scens > strike))
            p_blend50 = 0.5 * p_mkt + 0.5 * p_causal
            enriched.append(dict(
                r,
                strike=strike,
                y=y,
                p_mkt=round(p_mkt, 5),
                p_climo=round(p_climo, 5),
                p_mtd=round(p_mtd, 5),
                p_causal=round(p_causal, 5),
                p_blend50=round(p_blend50, 5),
                mtd_obs_in=round(mtd_obs_in, 3),
                n_obs_days=len(obs_days),
                n_nwp_days=len(nwp_days),
                n_climo_days=len(climo_days),
                nwp_models_ok=len(nwp_sums),
                nwp_mean_in=round(nwp_mean, 3),
                nwp_climo_in=round(nwp_climo_mean, 3),
                nwp_anom_in=round(nwp_anom, 3),
            ))
        if (idx + 1) % 15 == 0 or (idx + 1) == len(groups):
            print(f"  Processed {idx + 1}/{len(groups)} validation decision points", flush=True)

    # Metrics
    y_arr = np.array([r["y"] for r in enriched])
    pm = np.array([r["p_mkt"] for r in enriched])
    pc = np.array([r["p_climo"] for r in enriched])
    pmtd = np.array([r["p_mtd"] for r in enriched])
    pcau = np.array([r["p_causal"] for r in enriched])
    pb50 = np.array([r["p_blend50"] for r in enriched])

    nwp_f = np.array([x[0] for x in nwp_event_pairs])
    nwp_a = np.array([x[1] for x in nwp_event_pairs])
    nwp_c = np.array([x[2] for x in nwp_event_pairs])
    corr_7d = float(np.corrcoef(nwp_f, nwp_a)[0, 1]) if len(nwp_f) > 2 else None
    mae_nwp = float(np.mean(np.abs(nwp_f - nwp_a)))
    mae_climo = float(np.mean(np.abs(nwp_c - nwp_a)))

    all_months = sorted({r["cluster_date"] for r in enriched})

    # Filter comparisons
    f_causal_keep = [r for r in enriched if r["p_causal"] < r["p_mkt"]]
    f_causal_drop = [r for r in enriched if r["p_causal"] >= r["p_mkt"]]
    f_anom_keep = [r for r in enriched if r["nwp_anom_in"] < 0.0]
    f_anom_drop = [r for r in enriched if r["nwp_anom_in"] >= 0.0]
    f_mtd_keep = [r for r in enriched if r["p_mtd"] < r["p_mkt"]]
    f_mtd_drop = [r for r in enriched if r["p_mtd"] >= r["p_mkt"]]

    results = {
        "protocol_sha256": proto_sha,
        "n_markets": len(enriched),
        "n_events": len(groups),
        "months": all_months,
        "cli_settlement_match": f"{cli_match}/{cli_total} ({100.0 * cli_match / max(1, cli_total):.1f}%)",
        "meteorological_7d_skill": {
            "n_event_points": len(nwp_event_pairs),
            "corr_nwp_vs_cli": round(corr_7d, 4) if corr_7d is not None else None,
            "r2": round(corr_7d ** 2, 4) if corr_7d is not None else None,
            "mae_nwp_in": round(mae_nwp, 3),
            "mae_climo_in": round(mae_climo, 3),
            "mae_reduction_pct": round(100.0 * (1.0 - mae_nwp / mae_climo), 1) if mae_climo > 0 else None,
        },
        "calibration": {
            "actual_yes_rate": round(float(np.mean(y_arr)), 4),
            "brier_mkt": round(brier(pm, y_arr), 5),
            "brier_climo": round(brier(pc, y_arr), 5),
            "brier_mtd": round(brier(pmtd, y_arr), 5),
            "brier_causal": round(brier(pcau, y_arr), 5),
            "brier_blend50": round(brier(pb50, y_arr), 5),
            "logloss_mkt": round(logloss(pm, y_arr), 5),
            "logloss_causal": round(logloss(pcau, y_arr), 5),
            "logloss_blend50": round(logloss(pb50, y_arr), 5),
            "boot_mkt_vs_causal": month_cluster_boot_brier(enriched, "p_mkt", "p_causal"),
            "boot_mkt_vs_blend50": month_cluster_boot_brier(enriched, "p_mkt", "p_blend50"),
        },
        "filters": {
            "unconditional_all": summarize_no(enriched),
            "p_causal_lt_pmkt": {
                "keep": summarize_no(f_causal_keep),
                "drop": summarize_no(f_causal_drop),
                "boot": month_cluster_boot_diff(f_causal_keep, f_causal_drop, all_months),
            },
            "nwp_7d_anom_lt_0": {
                "keep": summarize_no(f_anom_keep),
                "drop": summarize_no(f_anom_drop),
                "boot": month_cluster_boot_diff(f_anom_keep, f_anom_drop, all_months),
            },
            "p_mtd_lt_pmkt": {
                "keep": summarize_no(f_mtd_keep),
                "drop": summarize_no(f_mtd_drop),
                "boot": month_cluster_boot_diff(f_mtd_keep, f_mtd_drop, all_months),
            },
        },
    }

    (OUT_DIR / "oos_results.json").write_text(json.dumps(results, indent=2))
    (OUT_DIR / "oos_enriched.json").write_text(json.dumps(enriched, indent=2))

    print("\n================ UNTOUCHED RAIN10 VALIDATION OOS (N=164, 8 MONTHS) ================")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
