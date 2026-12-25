"""Exercise the stdio proxy against AgentLens's read-only MCP server without a model."""

import argparse
import asyncio
import sys
from pathlib import Path

from mcp import Client, StdioServerParameters


async def demo(data):
    entry = Path(__file__).with_name("agentlens_cli.py").resolve()
    cli = ["-I", str(entry), "--data-dir", str(data.expanduser().resolve())]
    params = StdioServerParameters(command=sys.executable, args=[
        *cli, "proxy", "--label", "local-history", "--", sys.executable, *cli, "mcp",
    ])
    async with Client(params, read_timeout_seconds=15) as client:
        await client.list_tools()
        sessions = await client.call_tool("list_agents", {"active_only": True})
        if sessions.is_error or not sessions.structured_content["items"]:
            raise SystemExit("Run this example through AgentLens in a monitored project.")
        number = sessions.structured_content["items"][0]["id"]
        result = await client.call_tool("get_session_history", {"session_id": number})
        if result.is_error:
            raise SystemExit("Session history query failed.")
        print("Two local MCP calls finished. Open Tool calls to review them.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, default=Path.home() / ".local/share/agentlens")
    asyncio.run(demo(parser.parse_args().data_dir))
