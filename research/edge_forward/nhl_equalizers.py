"""Read the prospective NHL equalizer observations from the existing sports recording."""

import json
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from paper.nhl import ARMS, OPENS, RAW, Recording


def report(raw=RAW, opens=OPENS):
    recording = Recording(opens)
    for path in sorted(raw.glob("*.jsonl")):
        if path.stem >= opens.date().isoformat():
            recording.read_file(path)
    games, through = recording.games, recording.through
    counts = {arm: Counter() for arm in ARMS}
    for game in games.values():
        del game["score_history"]
        for arm, signal in game["signals"].items():
            if signal["status"] == "waiting" and through - signal["signal_ts"] > 30:
                signal["status"] = "no recorded quote within 30s"
            counts[arm][signal["status"]] += 1
    return dict(enrollment_opens=opens.isoformat(), latest_nhl_receipt=through, games_seen=len(games),
                signals_by_status=counts, games=games)


if __name__ == "__main__":
    print(json.dumps(report(), indent=2))
