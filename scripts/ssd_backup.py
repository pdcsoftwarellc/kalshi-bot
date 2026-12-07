"""Back up Kalshi to the paired removable SSD or read an archived snapshot."""
import argparse
from contextlib import closing
import fcntl
import json
import os
from pathlib import Path
import plistlib
import shutil
import sqlite3
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
STATE = Path.home() / "Library/Application Support/KalshiBackup"
CONFIG = STATE / "volume.json"
LABEL = "com.kalshibot.ssd-backup"
SOURCES = ("research", "paper", "scripts", "integration", "tennis", "web", "tests",
           "config.py", "bot.py", "README.md", "pyproject.toml", "requirements.txt",
           "requirements.lock", ".python-version")
EXCLUDES = ("__pycache__", "*.pyc", ".DS_Store", "._*", "*.tmp", "*.writer.lock",
            "*.pem", "*.key", ".env*", "secrets", "node_modules", ".pytest_cache")
DB_EXTENSIONS = (".db", ".sqlite", ".sqlite3")


def external_uuid(mount):
    if not mount.is_mount():
        return None
    info = subprocess.run(["/usr/sbin/diskutil", "info", "-plist", str(mount)],
                          capture_output=True)
    if info.returncode:
        return None
    disk = plistlib.loads(info.stdout)
    if disk.get("Internal") is False and disk.get("MountPoint") == str(mount):
        return disk.get("VolumeUUID")
    return None


def install(mount):
    mount = mount.resolve(strict=True)
    uuid = external_uuid(mount)
    if not uuid:
        raise SystemExit("Choose a mounted external volume.")
    restic = shutil.which("restic")
    if not restic:
        raise SystemExit("Install restic with brew install restic.")
    config = dict(mount=str(mount), uuid=uuid, restic=restic)
    if CONFIG.exists() and json.loads(CONFIG.read_text())["uuid"] != uuid:
        raise SystemExit("Another volume is already paired.")
    repo = mount / "KalshiBackup"
    command = restic_command(config)
    if (repo / "config").exists():
        subprocess.run([*command, "snapshots", "--quiet"], check=True)
    else:
        subprocess.run([*command, "init", "--repository-version", "2"], check=True)
    CONFIG.write_text(json.dumps(config, indent=2) + "\n")
    logs = Path.home() / "Library/Logs/KalshiBackup"
    logs.mkdir(parents=True, exist_ok=True)
    plist = Path.home() / f"Library/LaunchAgents/{LABEL}.plist"
    plist.parent.mkdir(exist_ok=True)
    job = dict(Label=LABEL, ProgramArguments=[sys.executable, str(Path(__file__).resolve()),
               "scheduled"], StartCalendarInterval=dict(Hour=3, Minute=15),
               StartOnMount=True, RunAtLoad=True, ProcessType="Background",
               StandardOutPath=str(logs / "backup.log"), StandardErrorPath=str(logs / "error.log"))
    plist.write_bytes(plistlib.dumps(job))
    domain = f"gui/{os.getuid()}"
    if subprocess.run(["launchctl", "print", f"{domain}/{LABEL}"],
                      capture_output=True).returncode == 0:
        subprocess.run(["launchctl", "bootout", f"{domain}/{LABEL}"], check=True)
    subprocess.run(["launchctl", "enable", f"{domain}/{LABEL}"], check=True)
    subprocess.run(["launchctl", "bootstrap", domain, str(plist)], check=True)


def restic_command(config):
    return [config["restic"], "--repo", str(Path(config["mount"]) / "KalshiBackup"),
            "--insecure-no-password", "--retry-lock", "1m"]


def backup(command):
    data = ROOT / "data"
    databases = sorted(p for p in data.iterdir() if p.suffix in DB_EXTENSIONS and p.is_file())
    # Keep SQLite's own consistent reads separate from writer-owned DB, WAL and journal files.
    inputs = [str(p.relative_to(ROOT)) for p in sorted(data.iterdir())
              if p not in databases and not p.name.startswith(".")
              and not any(p.name.endswith(ext + tail) for ext in DB_EXTENSIONS
                          for tail in ("-wal", "-shm", "-journal"))]
    # A fixed snapshot path gives every historical database a predictable name.
    # The outer staging directory is empty between runs. Only its contents enter the archive.
    stage = data / ".backup-sqlite"
    stage.mkdir(exist_ok=True)
    if stage.is_symlink():
        raise SystemExit("Unexpected database staging symlink.")
    try:
        for db in databases:
            copy = stage / db.name
            if copy.is_symlink():
                raise SystemExit(f"Unexpected staging symlink at {copy}.")
            with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as src:
                with closing(sqlite3.connect(copy)) as dst:
                    src.backup(dst)
            inputs.append(str(copy.relative_to(ROOT)))
        args = [*command, "backup", "--skip-if-unchanged", "--tag", "kalshi"]
        for pattern in EXCLUDES:
            args.extend(["--exclude", pattern])
        result = subprocess.run([*args, *SOURCES, *inputs], cwd=ROOT)
        if result.returncode == 3:
            # An atomic replacement during scanning can make a live file disappear.
            result = subprocess.run([*args, *SOURCES, *inputs], cwd=ROOT)
        result.check_returncode()
    finally:
        for db in databases:
            (stage / db.name).unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["install", "backup", "scheduled", "snapshots",
                        "dump", "ls", "restore", "stats", "check"])
    parser.add_argument("args", nargs=argparse.REMAINDER)
    options = parser.parse_args()
    os.umask(0o077)
    STATE.mkdir(parents=True, exist_ok=True)
    if options.action == "install":
        if len(options.args) != 1:
            parser.error("install requires the volume's mount path")
        return install(Path(options.args[0]))
    config = json.loads(CONFIG.read_text())
    if external_uuid(Path(config["mount"])) != config["uuid"]:
        if options.action == "scheduled":
            print("Paired SSD unavailable, skipping backup.")
            return
        raise SystemExit("Paired SSD unavailable.")
    command = restic_command(config)
    if options.action in ("backup", "scheduled"):
        with (STATE / "backup.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                if options.action == "scheduled":
                    return
                raise SystemExit("A Kalshi backup is already running.")
            backup(command)
    else:
        subprocess.run([*command, options.action, *options.args], check=True)


if __name__ == "__main__":
    main()
