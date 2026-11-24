"""Horloge et salutations (js/clock.js) : fuseau Africa/Djibouti et limites horaires, vérifiés avec Node.js."""
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent / "js" / "clock_check.js"


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js absent")
def test_clock_greetings_and_djibouti_timezone():
    r = subprocess.run(["node", str(SCRIPT)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "clock ok" in r.stdout, r.stdout + r.stderr