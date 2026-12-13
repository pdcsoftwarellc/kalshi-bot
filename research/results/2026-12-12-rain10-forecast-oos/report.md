# Pre-Registered Untouched OOS Test: Causal NWP Forecast Conditioning on Monthly Rain (`Rain10`)

- **Protocol:** [frozen_protocol.json](frozen_protocol.json) (SHA-256 `2a1d262349374b11e43a11a5b75760ba7ab9d30c94e4353d50ed1d0941e0e55d`), frozen prior to inspecting any `split == "validation"` outcomes.
- **Script:** [research/rain10_forecast_oos.py](../../rain10_forecast_oos.py) · **Raw Results:** [oos_results.json](oos_results.json)
- **Cohort:** All `164` untouched `Rain10` validation markets across `65` city-months in `8` calendar months (`2025-12`, `2026-03`, `04`, `05`, `07`, `09`, `10`, `11`). IEM NWS CLI matched official Kalshi settlement on **162/164 (98.8%)**.

## Summary Verdict

**Do NOT gate `paper/rain_monthly.py` on the 7-day NWP + climatology probability model (`p_causal < p_mkt`).** Keep monthly rain entries unconditional and log 7-day NWP + MTD precipitation passively as telemetry.

| Hypothesis | DEV Pilot (`N=80`, 4 mos) | Untouched Validation OOS (`N=164`, 8 mos) | Verdict |
|---|---|---|---|
| **H1: Brier calibration** (`p_causal` vs `p_mkt`) | `0.2100` vs `0.2132` (+1.5% better) | **`0.2542` vs `0.2119`** (`diff = -0.0423`, 95% CI `[-0.0801, -0.0097]`, `P(better)=0.3%`) | **FAIL** (market beats 7d+climo) |
| **H1b: 50/50 Blend Brier** (`p_blend50` vs `p_mkt`) | `0.2084` vs `0.2132` (+2.3% better) | **`0.2267` vs `0.2119`** (`diff = -0.0148`, 95% CI `[-0.0323, +0.0010]`, `P(better)=3.4%`) | **FAIL** |
| **H2: Filter `p_causal < p_mkt`** (Resting NO) | `+17.63¢/f` vs `−3.95¢/f` (`+21.59¢` spread) | **`−2.37%` (`−1.29¢/f`, 62f)** vs rejected **`+20.06%` (`+10.03¢/f`, 80f)** (`P(spread>0)=20.5%`) | **FAIL** (sign flipped OOS) |
| **H3: Pure 7d dry anomaly (`nwp_7d_anom < 0`)** | `+16.11¢/f` vs `−12.76¢/f` (`+28.87¢` spread) | **`+13.07%` (`+7.07¢/f`, 85f, Taker `+15.13%`)** vs wet **`+4.35%` (`+2.12¢/f`, 57f, Taker `−1.40%`)** (`P(spread>0)=67.2%`) | **Directional replication, not significant** (keep unconditional, log passively) |
| **Unconditional Baseline (Resting NO)** | `+9.48%` (`+$3.55`, 74f) | **`+9.79%` (`+$7.22`, 142f, +1¢ `+7.71%`, Taker `+9.26%`, YES ctrl `−20.10%`)** | **Confirmed baseline** |

## Interpretation

1. **7-day NWP has genuine meteorological skill** (`Corr = +0.531` vs actual 7d NWS CLI rain, `MAE = 0.557"` vs climo `0.725"`, **23.2% MAE reduction**), confirming the pipeline is bug-free and causal.
2. **Why `p_causal` lost to the market on Brier:** With ~66% of the month beyond Day 7 filled by static 1991–2025 climatology, `p_causal` misses live Days 8–16 ensemble guidance (GFS/ECMWF/CPC 8–14d) already priced into Kalshi's orderbook, so `p_causal < p_mkt` disproportionately selects strikes where the market already knows a week-2 storm is coming.
3. **Implication for `paper/rain_monthly.py` & `paper/rain.py`:** Keep `paper/rain_monthly.py` strictly unconditional (full-month GTC) while logging 7-day NWP + IEM MTD passively; reserve active forecast-conditioned gating for **short-horizon 100%-overlap markets** (like daily `KXRAIN`, where `paper/rain.py` is already logging live 5-model HRRR/NBM/ECMWF/GEM/ICON forecasts).
