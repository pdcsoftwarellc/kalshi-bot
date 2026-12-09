"""Build the offline inventory-economics package beside the existing accounting archive."""

import gzip
import hashlib
import io
import os
import tarfile
from pathlib import Path

from research.edge_forward.mention_inventory_economics import (
    BUNDLE,
    BUNDLE_SHA256,
    OUT,
    ROOT,
)

ARTIFACTS = (
    "terms.csv",
    "events.csv",
    "dates.csv",
    "spreads.csv",
    "leave-date-out.csv",
    "break-even.csv",
    "summary.json",
)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def main():
    if digest(BUNDLE.read_bytes()) != BUNDLE_SHA256:
        raise ValueError("Original accounting archive does not match its fixed digest")
    sums = "".join(
        f"{digest((OUT / name).read_bytes())}  {name}\n" for name in sorted(ARTIFACTS)
    )
    with (OUT / "replay.sha256").open("w") as f:
        f.write(sums)
    files = [
        Path(__file__),
        Path(__file__).with_name("mention_inventory_economics.py"),
        Path(__file__).with_name("mention_inventory_economics_protocol.md"),
        BUNDLE,
        *(OUT / name for name in (*ARTIFACTS, "report.md", "replay.sha256")),
    ]
    items = {str(p.relative_to(ROOT)): p.read_bytes() for p in files}
    items["README.md"] = b"""# Mention inventory economics, SSD 169e1c8d

Open [the published study](research/results/edge-forward/mention-inventory-economics/report.md) for the results, definitions and clean-output verification command.

Use the project Python environment with NumPy (verified on Python 3.12.13 and NumPy 2.5.5). All inputs and outputs in this archive are local and the replay makes no requests. From the uncompressed package root, `shasum -a 256 -c SHA256SUMS` verifies all packaged files. The pre-existing historical accounting archive has been included verbatim.
"""
    items["SHA256SUMS"] = "".join(
        f"{digest(b)}  {p}\n" for p, b in sorted(items.items())
    ).encode()
    dest = OUT.parent / "mention-inventory-economics-169e1c8d.tar.gz"
    tmp = dest.with_name(f".{dest.name}.{os.getpid()}.tmp")
    try:
        with (
            tmp.open("wb") as out,
            gzip.GzipFile(filename="", fileobj=out, mode="wb", mtime=0) as gz,
            tarfile.open(fileobj=gz, mode="w|") as pack,
        ):
            for p, b in sorted(items.items()):
                info = tarfile.TarInfo(f"mention-inventory-economics/{p}")
                info.size = len(b)
                pack.addfile(info, io.BytesIO(b))
        if dest.is_file() and dest.read_bytes() != tmp.read_bytes():
            raise ValueError(
                "A different archive already exists at the immutable destination"
            )
        if not dest.is_file():
            tmp.replace(dest)
    finally:
        tmp.unlink(missing_ok=True)
    print(f"{digest(dest.read_bytes())}  {dest.name}")


if __name__ == "__main__":
    main()
