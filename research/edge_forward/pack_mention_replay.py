"""Package the published whole-contract audit and simulator replay for offline use."""

import gzip
import hashlib
import io
import os
import sys
import tarfile
from pathlib import Path

from research.edge_forward import (
    mentions_audit,
    mentions_audit_verify,
    verify_mention_simulator,
)

ROOT = verify_mention_simulator.ROOT
OUT = verify_mention_simulator.OUT


def pack():
    sources = {
        Path(m.__file__).resolve()
        for m in sys.modules.values()
        if getattr(m, "__file__", None)
    }
    files = {
        p.relative_to(ROOT)
        for p in sources
        if p.is_relative_to(ROOT) and p.suffix == ".py"
    }
    files.update(
        p.relative_to(ROOT)
        for p in OUT.iterdir()
        if p.is_file() and not p.name.startswith(".")
    )
    for path in (
        "requirements.lock",
        "pyproject.toml",
        "research/results/edge-discovery-2026-12-07/events.csv",
        "research/results/edge-discovery-2026-12-07/mention-terms.csv",
        "research/results/edge-search-120/mention_spread_audit/quantity-flags.csv",
        "research/results/edge-search-120/mention_live_execution/report.md",
    ):
        files.add(Path(path))
    # These two modules import dependencies lazily inside their replay commands.
    assert Path(mentions_audit.__file__).relative_to(ROOT) in files
    assert Path(mentions_audit_verify.__file__).relative_to(ROOT) in files
    contents = {str(p): (ROOT / p).read_bytes() for p in sorted(files)}
    contents["README.txt"] = (
        b"From this directory in the repository Python 3.12 environment, run:\n"
        b"python -m research.edge_forward.mentions_audit\n"
        b"python -m research.edge_forward.verify_mention_simulator\n"
        b"shasum -a 256 -c SHA256SUMS\n"
        b"The full raw response audit (--verify-raw) additionally requires the original local request caches.\n"
    )
    contents["SHA256SUMS"] = "".join(
        f"{hashlib.sha256(data).hexdigest()}  {name}\n"
        for name, data in sorted(contents.items())
    ).encode()
    destination = OUT.parent / "mentions-accounting-169e1c8d.tar.gz"
    temp = destination.with_name("." + destination.name + ".tmp")
    with (
        temp.open("wb") as raw,
        gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz,
        tarfile.open(mode="w|", fileobj=gz) as archive,
    ):
        for name, data in sorted(contents.items()):
            info = tarfile.TarInfo("mentions-accounting/" + name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    os.replace(temp, destination)
    print(
        destination, len(contents), hashlib.sha256(destination.read_bytes()).hexdigest()
    )


if __name__ == "__main__":
    pack()
