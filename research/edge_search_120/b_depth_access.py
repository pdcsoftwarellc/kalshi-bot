"""Test public historical book availability for the exact frozen weather bands."""

from datetime import UTC, datetime

import httpx
import pyarrow.parquet as pq

from research.edge_search_120.b_common import CACHE, OUT, SERIES, dump, load
from research.edge_search_120.b_public import choose
from research.edge_search_120.b_weather import get


def run():
    w = load(OUT / "weather-inputs.json.gz")
    l = load(OUT / "listings.json.gz")["markets"]
    selected = {}
    for e, wx in w.items():
        _, t, _ = choose(e, wx, l[e])
        if t:
            selected[t] = (e, datetime.fromtimestamp(wx["decision"], UTC).date())
    home = "https://api.kacdata.com/v1/kalshi/"
    url = home + "markets.parquet"
    p = CACHE / "depth" / "markets-catalog.parquet"
    ref = get(url, p)
    matches = {}
    cols = ["market_ticker", "record_start", "record_end"]
    table = pq.read_table(p, columns=cols, filters=[("series", "in", list(SERIES))])
    for row in table.to_pylist():
        t = row["market_ticker"]
        if t not in selected:
            continue
        e, d = selected[t]
        a, b = row["record_start"].date(), row["record_end"].date()
        matches[e] = {
            "market": t,
            "target_utc_day": str(d),
            "catalog_start": str(a),
            "catalog_end": str(b),
            "in_catalog_date_range": a <= d <= b,
            "keyed_url": home + f"l2/{d:%Y/%m/%d}/{t}.parquet",
        }
    # Test one older target, where free-account downloads would be possible by date.
    ex = matches["KXHIGHLAX-26OCT22"]["keyed_url"]
    with httpx.stream("GET", ex, timeout=20) as r:
        status = r.status_code
    hf_url = "https://huggingface.co/api/datasets/KalshiEye/kalshi-order-book-sample"
    hf = httpx.get(hf_url, timeout=20).json()
    paths = [p["rfilename"] for p in hf["siblings"] if "/bbo/" in p["rfilename"]]
    data = {
        "kac_catalog_ref": ref,
        "kac_selected_tickers": len(selected),
        "kac_catalog_hits": matches,
        "kac_probe_url": ex,
        "unauthenticated_probe_status": status,
        "hf_commit": hf["sha"],
        "hf_bbo_paths": paths,
        "kac_access_rules": "https://kacdata.com/docs/api-reference",
        "hf_url": "https://huggingface.co/datasets/KalshiEye/kalshi-order-book-sample",
        "kalshi_eye_docs": "https://kalshieye.com/docs/api/",
        "coverage_limit": "Catalog start/end brackets a UTC day and does not guarantee that day is present or gap-free. Only the book file could establish depth at the checkpoint.",
    }
    # Public archive index is recoverable in the Internet Archive, even though
    # its historical file host may no longer grant public object access.
    index = (
        "https://web.archive.org/web/20260606112705id_/https://archive.pmxt.dev/Kalshi"
    )
    index_ref = get(index, CACHE / "depth/pmxt-20260606-index.html")
    base = "https://r2kalshi.pmxt.dev/kalshi_orderbook_"
    assert base + "2026-06-06T10.parquet" in (CACHE / index_ref["file"]).read_text()
    probes = {}
    for hour in ("2026-06-06T10", "2026-10-22T01", "2026-11-22T22", "2026-12-04T12"):
        obj = base + hour + ".parquet"
        with httpx.stream(
            "GET", obj, headers={"Range": "bytes=0-3"}, timeout=10
        ) as response:
            probes[obj] = response.status_code
    data.update(pmxt_index=index_ref, pmxt_file_probes=probes)
    dump(OUT / "depth-access.json", data)
    print(
        len(selected),
        len(matches),
        sum(r["in_catalog_date_range"] for r in matches.values()),
        status,
    )


if __name__ == "__main__":
    run()
