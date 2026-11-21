import subprocess
import sys

import pytest

from paper.ledger import ledger_writer


@pytest.mark.parametrize(("module", "ledger"), [("trader", "state.json"), ("mentions", "mentions.json")])
def test_duplicate_runner_exits_before_startup_and_report_remains_available(tmp_path, module, ledger):
    path = tmp_path / ledger
    with ledger_writer(path):
        def invoke(command):
            return subprocess.run([sys.executable, "-m", "paper."+module, command, "--dir", str(tmp_path)],
                                  capture_output=True, text=True, timeout=5)
        duplicate = invoke("run")
        assert duplicate.returncode and f"Another runner is writing {path}" in duplicate.stderr
        assert invoke("report").returncode == 0
        other = tmp_path / ("state.json" if ledger == "mentions.json" else "mentions.json")
        with ledger_writer(other):
            assert not path.exists()
    with ledger_writer(path):
        pass
