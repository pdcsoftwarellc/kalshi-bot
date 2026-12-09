"""Observe the tape throughout each frozen execution window, even where the quote was missing.

This controls the upper bound on the number of archive-confirmable fills under the already
registered same-side print requirement, without treating a missing quotation as an actual IOC miss.
"""

from research.edge_search_120.b_common import OUT, dump, load
from research.edge_search_120.b_public import Reader, choose


def acquire():
    wx = load(OUT / "weather-inputs.json.gz")
    markets = load(OUT / "listings.json.gz")["markets"]
    api = Reader()
    tape = {}
    try:
        for e in sorted(wx):
            w = wx[e]
            _, t, status = choose(e, w, markets[e])
            if t and status == "eligible":
                at = w["decision"]
                tape[e] = api.trades(t, at + 60, at + 120)
    finally:
        api.client.close()
    dump(OUT / "candidate-window-tape.json.gz", tape)
    dump(OUT / "tape-requests.json.gz", api.requests)
    print("queried", len(tape), "city-events", sum(map(len, tape.values())), "trades")


if __name__ == "__main__":
    acquire()
