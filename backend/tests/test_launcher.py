import runpy
import socket
from pathlib import Path

import pytest


def test_busy_port():
    launcher = runpy.run_path(str(Path(__file__).resolve().parents[2] / "launch.py"))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        with pytest.raises(SystemExit, match="Get-NetTCPConnection"):
            launcher["check_port"](port)
    launcher["check_port"](port)
