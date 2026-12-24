"""One run of the agent, from a request in plain words to a report that is saved only if the person agrees."""
from __future__ import annotations

import asyncio
import datetime as dt
import uuid
from collections.abc import Callable
from pathlib import Path

from mcp import Client
from mcp.server import MCPServer

from app.agent import Findings, look_up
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
    show("Looking up.")
    with (tracing or Tracing()).question(about=AGENT_RUN, run_id=run_id, corpus=Path(corpus).name, entry="agent", **{MODEL: model.model_name}) as trace:
        findings = asyncio.run(_look_up(values, settings, model, server, trace))
        trace.set(status="finished")
    action = SaveFile(report_path(data_dir / "reports", values, settings), build_report(values, settings, findings, started.date()))
    outcome = Gate(ask, AuditTrail(data_dir / "audit", now), show, run_id).request(action, "Save it?")
    if outcome == DONE:
        show(f"Saved {action.path}")
    else:
        show("Not saved.")
    show(f"Who allowed what is in the audit trail: python -m app audit {corpus}"
         + (f"\nThe steps of this run, without what was looked up: python -m app traces {corpus} {run_id[:8]}" if trace.id else ""))
    return 0


async def offered_tools(client: Client) -> list[dict]:
    """The server's tools in the chat API's format."""
    return [{"type": "function", "function": {"name": tool.name, "description": tool.description, "parameters": tool.input_schema}}
            for tool in (await client.list_tools()).tools]


async def _look_up(values: Values, settings: AgentSettings, model: ToolModel, server: MCPServer, trace: Trace) -> Findings:
    async with Client(server) as client:  # in this process: no port is opened
        tools = await offered_tools(client)

        async def call(name: str, inputs: dict) -> dict:
            result = await client.call_tool(name, inputs)
            return result.structured_content or {"status": "failed", "message": "The lookup returned nothing usable."}

        return await look_up(values, settings, model, tools, call, trace=trace)
