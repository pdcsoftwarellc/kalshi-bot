import hashlib
import json
import pathlib
import subprocess
import sys
from datetime import datetime, timezone

def main():
    cohort, sent = map(pathlib.Path, sys.argv[1:3])
    thread, prompt = sys.argv[3:5]
    marker = cohort / "terminal.json"
    if sent.exists() or not marker.is_file():
        return
    record = json.loads(marker.read_text())
    for name, field in (("report.md", "report_sha256"), ("terms.csv", "terms_sha256")):
        if hashlib.sha256((cohort / name).read_bytes()).hexdigest() != record[field]:
            raise ValueError(f"Terminal receipt does not match {name}")
    subprocess.run(["/opt/homebrew/bin/codex", "queue", "--thread", thread,
                    "--message", prompt, "--resume"], check=True, timeout=120)
    sent.write_text(datetime.now(timezone.utc).isoformat() + "\n")

if __name__ == "__main__":
    main()
