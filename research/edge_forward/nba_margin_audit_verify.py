"""Use the pinned original decision functions to verify every historical game and middle."""

import argparse
import ast
import csv
import gzip
import hashlib
import json
import math
from pathlib import Path

from research.edge_forward import nba_margin_audit_reference as ref
from research.edge_forward.nba_margin_audit import OUT, PIN

REF_HASH = "41f76147c545086e0b2c6619a7405b9c2b3e10a2ce1c56f79490602b58d22062"


def main(source=OUT / "decision-inputs.json.gz", output=OUT):
    p = Path(ref.__file__)
    text = p.read_text()
    assert hashlib.sha256(text.encode()).hexdigest() == REF_HASH
    raw = source.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == PIN
    doc = json.loads(gzip.decompress(raw))
    expected = json.loads((OUT / "original-code-provenance.json").read_bytes())
    for n in ast.parse(text).body:
        if isinstance(n, ast.FunctionDef):
            assert (
                hashlib.sha256(ast.get_source_segment(text, n).encode()).hexdigest()
                == expected[n.name]["function_sha256"]
            )
    with (output / "games.csv").open() as f:
        event_rows = {r["event"]: r for r in csv.DictReader(f)}
    with (output / "triples.csv").open() as f:
        triple_rows = [r for r in csv.DictReader(f) if r["eligibility"] == "comparable"]
    fees = {"KXNBAPTS": doc["manifest"]["fee"], "overrides": []}
    for e, g in doc["games"].items():
        at = g["schedule"]["decision"]
        cand, ctrl, a, status = ref.selection(
            e, at, g["markets"].values(), g["bars"], fees
        )
        assert not cand and not ctrl and status == "no discount"
        assert all(
            math.isclose(a[k], v, abs_tol=1e-10) for k, v in g["published"].items()
        )
        rows = [r for r in triple_rows if r["event"] == e]
        assert len(rows) == a["comparable_triples"]
        for r in rows:
            ticks = [r[k] for k in ("lower", "middle", "higher")]
            d = [ref.descriptor(g["markets"][t]) for t in ticks]
            assert len({str(x[0]) for x in d}) == 1 and d[0][2] == d[1][2] == d[2][2]
            prices = [ref.quote(g["bars"][t], at) for t in ticks]
            value = ref.neighbor_estimate(
                [(at, q) for q in prices], [x[1] for x in d], 1, True
            )
            charge = ref.fee(fees, e, at, prices[1][1], False)
            assert abs(value - float(r["logit_bid_est"])) < 1e-10 and charge == float(
                r["decision_taker_fee"]
            )
            assert math.isclose(
                value - prices[1][1] - charge, float(r["discount"]), abs_tol=1e-10
            )
        best = max(float(r["discount"]) for r in rows)
        assert abs(best - float(event_rows[e]["discount"])) < 1e-10
    print(
        f"Verified {len(event_rows)} games and {len(triple_rows)} comparable middles against the original frozen reference functions."
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", type=Path, default=OUT / "decision-inputs.json.gz")
    p.add_argument("--output", type=Path, default=OUT)
    a = p.parse_args()
    main(a.source, a.output)
