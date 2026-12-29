from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from tests import ports

pytestmark = pytest.mark.quick


def test_another_process_never_gets_a_port_that_is_in_use_here(monkeypatch) -> None:
    monkeypatch.setattr(ports, "PORTS", range(ports.PORTS.start, ports.PORTS.start + 40))
    monkeypatch.setattr(ports, "_held", [])  # let go of at the end of the test
    ours = {ports.free_port() for _ in range(15)}
    code = (
        "import sys; from tests import ports; ports.PORTS = range(int(sys.argv[1]), int(sys.argv[1]) + 40); "
        "print(*(ports.free_port() for _ in range(15)))"
    )
    out = subprocess.check_output(
        [sys.executable, "-c", code, str(ports.PORTS.start)],
        cwd=Path(__file__).resolve().parents[1],
        text=True,
        timeout=60,
    )
    theirs = {int(port) for port in out.split()}
    assert len(ours) == len(theirs) == 15 and not ours & theirs


def test_the_system_never_hands_out_these_ports_itself() -> None:
    """A test server on port 0 must not get one either. 32768 is the lowest port Linux gives, 49152 on Windows."""
    assert ports.PORTS.stop + 3000 <= 32768
