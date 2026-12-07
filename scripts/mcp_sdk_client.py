"""Drive `enginecheck mcp` with the official MCP Python SDK client: uv run --no-project --with mcp python scripts/mcp_sdk_client.py"""

import asyncio
import json
import time
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SERVER = StdioServerParameters(
    command="uv",
    args=[
        "--directory",
        str(Path(__file__).resolve().parent.parent),
        "run",
        "enginecheck",
        "mcp",
    ],
)


async def main() -> None:
    async with stdio_client(SERVER) as (r, w), ClientSession(r, w) as s:
        init = await s.initialize()
        print("negotiated", init.protocol_version, init.server_info.name)
        print("tools", [t.name for t in (await s.list_tools()).tools])
        plan = await s.call_tool("engine_plan", {"models": "qwen3-0.6b"})
        print(
            "plan pairs", len(json.loads(plan.content[0].text)["pairs"]), "isError", plan.is_error
        )
        t0 = time.perf_counter()
        res = await s.call_tool("engine_check", {"models": "qwen3-0.6b-hrx"})
        v = json.loads(res.content[0].text)
        print(f"engine_check {time.perf_counter() - t0:.1f}s isError {res.is_error}")
        for t in v["targets"]:
            failed = [c for c, st in t["checks"].items() if "PASS" not in st]
            print("  ", t["model"], t["engine"], "failed:", failed)
        print("use", v["use"])


asyncio.run(main())
