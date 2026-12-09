"""Seal a finished extract and verify its repository sources and earlier study inputs."""

import ast
import gzip
import hashlib
import importlib.metadata
import io
import platform
import subprocess
import sys
import tarfile
from importlib.util import resolve_name

from research.edge_search_120.c_public import ROOT, dump, load

OUT = ROOT / "research/results/edge-search-120"


def sum_file(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def inputs():
    sources = [
        file
        for sub in ("edge_search_120", "edge_discovery", "next_edges")
        for file in (ROOT / "research" / sub).iterdir()
        if file.is_file() and file.suffix in (".py", ".md")
    ]
    for name in (
        "research/current_rule_audit.py",
        "research/fuel_offer_discovery.py",
        "requirements.lock",
        "pyproject.toml",
        "paper/rules.py",
        "paper/mentions.py",
        "paper/broker.py",
        "paper/trader.py",
    ):
        sources.append(ROOT / name)
    # Collect local imports without importing any of the acquisition clients.
    todo = [p for p in sources if p.suffix == ".py"]
    found = set(todo)
    while todo:
        file = todo.pop()
        package = ".".join(file.relative_to(ROOT).parts[:-1])
        for node in ast.walk(ast.parse(file.read_text())):
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                name = (
                    resolve_name("." * node.level + (node.module or ""), package)
                    if node.level
                    else node.module
                )
                if not name:
                    continue
                names = [name] + [name + "." + a.name for a in node.names]
            else:
                continue
            for name in names:
                path = ROOT.joinpath(*name.split("."))
                for dependency in (path.with_suffix(".py"), path / "__init__.py"):
                    if dependency.is_file() and dependency not in found:
                        found.add(dependency)
                        todo.append(dependency)
    sources.extend(found)
    for filename in (
        "public-inputs.json.gz",
        "inventory.json",
        "SHA256SUMS",
        "report.md",
    ):
        sources.append(ROOT / "research/results/edge-discovery-2026-12-07" / filename)
    sources.extend(
        ROOT / "research/results" / filename
        for filename in (
            "2026-12-06-live-sizing-review.txt",
            "2026-12-02-web-sources.json",
        )
    )
    for filename in ("events.csv", "public-inputs.json.gz", "stdout-order-lines.txt"):
        sources.append(ROOT / "research/results/next-edges-college" / filename)
    return dict(sorted((str(p.relative_to(ROOT)), sum_file(p)) for p in sources))


def bundle():
    relatives = set(load(OUT / "sources.json")["files"])
    for sub in (OUT, ROOT / "research/results/edge-discovery-2026-12-07"):
        relatives.update(
            str(p.relative_to(ROOT))
            for p in sub.rglob("*")
            if p.is_file() and p.name != ".DS_Store"
        )
    dest = OUT.parent / "kalshi-edge-study-2026-12-08.tar.gz"
    with (
        dest.open("wb") as out,
        gzip.GzipFile(fileobj=out, filename="", mode="wb", mtime=0) as compressed,
        tarfile.open(fileobj=compressed, mode="w|") as archive,
    ):
        intro = (
            "Kalshi edge-discovery study, December 7–8, 2026\n\n"
            "Read research/results/edge-search-120/report.md. From this extracted directory "
            "with the repository Python environment, run python -m research.edge_search_120.replay --verify. "
            "Versions and hashed source files are in research/results/edge-search-120/sources.json.\n"
        ).encode()
        info = tarfile.TarInfo("kalshi-edge-study/README.txt")
        info.size = len(intro)
        archive.addfile(info, io.BytesIO(intro))
        for rel in sorted(relatives):
            file = ROOT / rel
            member = tarfile.TarInfo("kalshi-edge-study/" + rel)
            member.size = file.stat().st_size
            with file.open("rb") as source:
                archive.addfile(member, source)
    return dest


def verify_sources():
    expected = load(OUT / "sources.json")["files"]
    for rel, digest in expected.items():
        path = ROOT / rel
        if not path.is_file() or sum_file(path) != digest:
            raise ValueError("Changed or missing source: " + rel)


def main():
    observed = [
        OUT / name
        for name in (
            "f_live_points/observations.json.gz",
            "f_live_points/settlements.json",
            "depth_calibration/observations.json.gz",
            "live_depth/annotations.json.gz",
            "a_calibration/read_only_calibration.json",
            "original_closeout/receipt.json.gz",
            "original_closeout/closing-receipt.json.gz",
        )
    ]
    prior = {p: sum_file(p) for p in observed}
    subprocess.run(
        [sys.executable, "-m", "research.edge_search_120.replay"], cwd=ROOT, check=True
    )
    if any(sum_file(p) != digest for p, digest in prior.items()):
        raise RuntimeError(
            "A live source changed during replay. Seal again once its scheduled observations finish."
        )
    if (ROOT / ".git").exists():
        sha = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip()
    else:
        sha = load(OUT / "sources.json")["base_git_commit"]
    versions = {
        name: importlib.metadata.version(name)
        for name in ("numpy", "httpx", "pandas", "scipy")
    }
    dump(
        OUT / "sources.json",
        {
            "base_git_commit": sha,
            "python": platform.python_version(),
            "dependency_versions": versions,
            "files": inputs(),
            "scope": "Base checkout plus the individually hashed research code and pinned parent inputs. Replay requires Python and dependency versions compatible with this environment.",
        },
    )
    files = sorted(
        p
        for p in OUT.rglob("*")
        if p.is_file() and p != OUT / "SHA256SUMS" and p.name != ".DS_Store"
    )
    (OUT / "SHA256SUMS").write_text(
        "".join(sum_file(p) + "  " + str(p.relative_to(OUT)) + "\n" for p in files)
    )
    print("Sealed", len(files), "extract files")
    print("Offline study bundle", bundle().name)


if __name__ == "__main__":
    main()
