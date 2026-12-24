"""One run of the agent, from a request in plain words to a report that is saved only if the person agrees."""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import uuid
from pathlib import Path
from typing import Callable

from mcp import Client
from mcp.server import MCPServer

from app.agent import Findings, Log, look_up
from app.agent_settings import AgentSettings, Values, load_agent_settings
from app.approval import DONE, Ask, Gate, SaveFile
from app.audit import AuditTrail
from app.form import agree_form
from app.providers import ToolModel
from app.report import build_report, report_path
from app.trace import AGENT_RUN, MODEL, Trace, Tracing


def run(request: str, corpus: Path, data_dir: Path, model: ToolModel, server: MCPServer, ask: Ask,
        show: Callable[[str], None] = print, now: Callable[[], dt.datetime] = dt.datetime.now, tracing: Tracing | None = None,
        run_id: str = "") -> int:
    """run_id links this run's records to each other; it is made up here when not given."""
    run_id = run_id or uuid.uuid4().hex
    settings = load_agent_settings(corpus)
    started = now()
    values = agree_form(request, settings, model, ask, show, started.date())
    if values is None:
        show("Stopped. Nothing was looked up.")
        return 0
    log_path = data_dir / "runs" / f"{started:%Y%m%d-%H%M%S-%f}.jsonl"
    log = run_log(log_path, now)
    log("confirmed", run_id=run_id, form=values, model=model.model_name)
    show(f"Looking up. The steps are logged on this computer in {log_path}")
    with (tracing or Tracing()).question(about=AGENT_RUN, run_id=run_id, corpus=Path(corpus).name, entry="agent", **{MODEL: model.model_name}) as trace:
        findings = asyncio.run(_look_up(values, settings, model, server, log, trace))
        trace.set(status="finished")
    action = SaveFile(report_path(data_dir / "reports", values, settings), build_report(values, settings, findings, started.date()))
    outcome = Gate(ask, AuditTrail(data_dir / "audit", now), show, run_id).request(action, "Save it?")
    log("approval", action=action.kind, file=action.path.name, outcome=outcome)
    if outcome == DONE:
        show(f"Saved {action.path}")
    else:
        show("Not saved.")
    return 0


def run_log(path: Path, now: Callable[[], dt.datetime]) -> Log:
    """Adds one JSON line per step, so an interrupted run still leaves its record."""
    path.parent.mkdir(parents=True, exist_ok=True)

    def log(event: str, **details) -> None:
        entry = {"time": now().isoformat(timespec="seconds"), "event": event, **details}
        with path.open("a", encoding="utf-8", newline="\n") as file:
            file.write(json.dumps(entry, ensure_ascii=False) + "\n")

    return log


async def offered_tools(client: Client) -> list[dict]:
    """The server's tools in the chat API's format."""
    return [{"type": "function", "function": {"name": tool.name, "description": tool.description, "parameters": tool.input_schema}}
            for tool in (await client.list_tools()).tools]


async def _look_up(values: Values, settings: AgentSettings, model: ToolModel, server: MCPServer, log: Log, trace: Trace) -> Findings:
    async with Client(server) as client:  # in this process: no port is opened
        tools = await offered_tools(client)

        async def call(name: str, inputs: dict) -> dict:
            result = await client.call_tool(name, inputs)
            return result.structured_content or {"status": "failed", "message": "The lookup returned nothing usable."}

        return await look_up(values, settings, model, tools, call, log, trace)
