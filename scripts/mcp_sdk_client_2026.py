"""Drive `enginecheck mcp` (dead Lemonade address) with mcp 2.3.0 Client in legacy, auto and 2026-07-28 modes,
then send raw 2026-07-28 JSON-RPC by hand to capture the exact bytes.
Run: uv run --no-project --with mcp==2.3.0 python scripts/mcp_sdk_client_2026.py"""

import asyncio
import json
import subprocess
import traceback

from mcp import StdioServerParameters
from mcp.client.client import Client

ROOT = str(__import__("pathlib").Path(__file__).resolve().parents[1])

P = StdioServerParameters(
    command="uv",
    args=[
        "--directory",
        ROOT,
        "run",
        "enginecheck",
        "mcp",
        "--server",
        "http://127.0.0.1:9",
        "--out-dir",
        "/tmp/enginecheck-nonexistent-dir",
    ],
)
print("mcp", __import__("importlib.metadata").metadata.version("mcp"))


async def one(mode):
    print(f"\n=== mode={mode}")
    try:
        async with Client(P, mode=mode) as c:
            print("protocol_version", c.protocol_version)
            print("tools", [t.name for t in (await c.list_tools()).tools])
            r = await c.call_tool("engine_verdicts", {})
            print("call isError", r.is_error, "text", r.content[0].text)
    except BaseException:
        traceback.print_exc()


def raw():
    print("\n=== raw 2026-07-28")
    meta = {
        "io.modelcontextprotocol/protocolVersion": "2026-07-28",
        "io.modelcontextprotocol/clientCapabilities": {},
    }
    reqs = [
        {"jsonrpc": "2.0", "id": 1, "method": "server/discover", "params": {"_meta": meta}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {"_meta": meta}},
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"_meta": meta, "name": "engine_verdicts", "arguments": {}},
        },
    ]
    out = subprocess.run(
        [
            "uv",
            "--directory",
            ROOT,
            "run",
            "enginecheck",
            "mcp",
            "--server",
            "http://127.0.0.1:9",
            "--out-dir",
            "/tmp/enginecheck-nonexistent-dir",
        ],
        input="\n".join(map(json.dumps, reqs)) + "\n",
        capture_output=True,
        text=True,
        timeout=60,
    )
    print(out.stdout)
    print("stderr:", out.stderr[:500])


async def main():
    for m in ("legacy", "auto", "2026-07-28"):
        await one(m)
    raw()


asyncio.run(main())
