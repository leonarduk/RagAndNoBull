"""The commands that need the optional packages say so when those are missing or too old. Runs with or without them."""
import sys

import pytest

import app
from app.cli import main


@pytest.mark.parametrize("command", [["mcp", "travel"], ["agent", "travel", "Madrid to Seville"]])
def test_missing_packages_are_named(monkeypatch, capsys, command):
    for name in [name for name in sys.modules if name.split(".")[0] == "mcp" or name in ("app.mcp_server", "app.agent_run")]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.delattr(app, "agent_run", raising=False)
    monkeypatch.setitem(sys.modules, "mcp", None)  # makes every import of it fail

    assert main(command) == 1
    assert "pip install -e '.[mcp]'" in capsys.readouterr().err
