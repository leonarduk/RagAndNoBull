"""The commands that need the optional packages say so when those are missing or too old. Runs with or without them."""
import sys
from types import ModuleType

import pytest

import app
from app.cli import main


# Version 1 can be imported but lacks the names this project uses. An empty package stands in for it.
OLD = {"mcp": ModuleType("mcp"), "mcp.server": ModuleType("mcp.server")}
MISSING = {"mcp": None}  # makes every import of it fail


@pytest.mark.parametrize("installed", [MISSING, OLD], ids=["missing", "too old"])
@pytest.mark.parametrize("command", [["mcp", "travel"], ["agent", "travel", "Madrid to Seville"]])
def test_missing_or_old_packages_are_named(monkeypatch, capsys, command, installed):
    for name in [name for name in sys.modules if name.split(".")[0] == "mcp" or name in ("app.mcp_server", "app.agent_run")]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.delattr(app, "agent_run", raising=False)
    for name, module in installed.items():
        monkeypatch.setitem(sys.modules, name, module)

    assert main(command) == 1
    error = capsys.readouterr().err
    assert "pip install -e '.[mcp]'" in error and "virtual environment" in error
