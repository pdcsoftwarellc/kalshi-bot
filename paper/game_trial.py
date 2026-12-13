"""Public exchange reads and durable enrollment for recorder-driven paper studies."""
from datetime import UTC, datetime
import json
import time

import httpx

from paper.ledger import ledger_writer
from paper.trader import Api
from research.api_cost import save
from research.edge_forward.dip_possession_review import pages

RETRY_ERRORS = (httpx.HTTPError, KeyError, ValueError, TypeError, ArithmeticError, RuntimeError, AssertionError)


class PaperApi(Api):
    def pages(self, path, field, **params):
        return pages(self, path, field, **params)

    @property
    def cut(self):
        return self.get("/historical/cutoff")


def fees(api, event, event_overrides):
    series = event.partition("-")[0]
    desc = api.get("/series/"+series)["series"]
    changes = list(api.pages("/series/fee_changes", "series_fee_change_arr",
                             series_ticker=series, show_historical="true"))
    overrides = list(api.pages("/events/fee_changes", "event_fee_changes", event_ticker=event, limit=1000))
    for key, value in event_overrides.items():
        if not any(x["event_ticker"] == event and x.get(key) == value for x in overrides):
            raise ValueError(f"Missing dated {key} for {event}")
    return {series: {"fee_type": desc["fee_type"], "fee_multiplier": desc["fee_multiplier"], "changes": changes},
            "overrides": overrides}


def run_recording(path, raw, step, label, **settings):
    with ledger_writer(path):
        state = json.loads(path.read_bytes()) if path.exists() else {
            "started": time.time(), "games": {}, "cash_unit": "$0.0001", **settings}
        save(path, state)
        api = PaperApi(per_second=3)
        print(f"{label} recording since {datetime.fromtimestamp(state['started'], UTC).isoformat()}", flush=True)
        try:
            while True:
                if step(state, raw, api, time.time()):
                    save(path, state)
                time.sleep(2)
        finally:
            api.client.close()
